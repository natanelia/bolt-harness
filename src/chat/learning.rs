//! One session-local, reversible built-in skill. It can propose exactly one
//! fresh inspect. Its hooks cannot add tools, rights, model requests or
//! checks, run a shell, substitute an answer, or publish a result.
use crate::{
    edit::LineRange,
    problem::{Problem, Result, Status, hash_json},
    store::Receipt,
};

const LIFETIME_MS: u64 = 30 * 60 * 1000;
const MAX_TURNS: u8 = 12;
const CHALLENGE: u8 = 3;
const MAX_RANGES: usize = 3;
const MAX_EVIDENCE: u64 = 4096;

pub(crate) enum Opening {
    GuidedMention(String),
    Ranges(Vec<LineRange>),
    Search(String),
}

// Only an explicit, single identifier from the current user message can
// request the learned project lookup. Never parse the answer as a query.
fn identifier(goal: &str) -> Option<&str> {
    let (before, tail) = goal.split_once('`')?;
    let (word, after) = tail.split_once('`')?;
    let first = *word.as_bytes().first()?;
    (!before.ends_with('\\')
        && !after.contains('`')
        && word.len() <= 64
        && (first.is_ascii_alphabetic() || first == b'_')
        && word.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_'))
    .then_some(word)
}

#[derive(PartialEq, Eq)]
struct Cited {
    targets: Vec<LineRange>,
    search: bool,
}

struct Example {
    // Project, principal, model, policy, schema and permission generation
    // are already pinned by the enclosing conversation. Reset on any change.
    goal: String,
    revision: String,
    created_ms: u64,
    turns: u8,
    next: u8,
    cited: Cited,
    decisions: u32,
    answer: String,
    token_cost: u64,
    uncached: u64,
    prompt_bytes: u64,
    retired: bool,
}

#[derive(Clone, Copy, Default, PartialEq, Eq)]
enum Trial {
    #[default]
    Skip,
    Observe,
    Read,
    Control,
}

#[derive(Default)]
pub(crate) struct Learner {
    off: bool,
    difficulty: [Option<u64>; 3],
    skill: Option<Box<Example>>,
    pending: Trial,
    last: Option<&'static str>,
    reductions: u32,
    token_reduction: u64,
    controls: u32,
}

fn shape(r: &Receipt) -> String {
    hash_json("bolt.read.skill/1", &(&r.goal_digest, &r.intent))
}

fn token_cost(r: &Receipt) -> u64 {
    r.usage.input_tokens.saturating_add(r.usage.output_tokens)
}

fn uncached(r: &Receipt) -> u64 {
    token_cost(r).saturating_sub(r.usage.cached_input_tokens)
}

fn output(r: &Receipt) -> String {
    hash_json("bolt.read.response/1", &(&r.answer, &r.refs))
}

fn prompt_bytes(r: &Receipt) -> u64 {
    r.trace
        .spans
        .iter()
        .filter(|s| s.operation == "context")
        .map(|s| s.metrics.bytes_out)
        .sum()
}

// A unique literal lookup records the full search and one line citation.
// Preserve both obligations. A narrower read cannot reproduce the search.
fn cited_reads(r: &Receipt, goal: &str) -> Option<Cited> {
    let n = r.refs.len();
    if !(1..=MAX_RANGES).contains(&n)
        || !r.scope.inventory.project
        || r.status != Status::Answered
        || r.answer.is_empty()
        || !r.problems.is_empty()
        || r.outstanding()
        || r.usage.invalid_actions != 0
        || r.usage.edits != 0
        || r.usage.repeated_reads != 0
        || !r.usage.help.is_empty()
        || r.usage.reported_turns != r.usage.decisions
        || r.usage.attempts() != u64::from(r.usage.decisions)
        // A missing cache report is not a cold input. Require an
        // observation for every charged decision on both arms.
        || r.trace
            .spans
            .iter()
            .filter(|s| s.metrics.tokens.is_some_and(|t| t.cached_input.is_some()))
            .count() != r.usage.decisions as usize
        || r.usage.input_tokens == 0
        || r.usage.output_tokens == 0
        || r.usage.coaching.is_some()
    {
        return None;
    }
    let (search, spans) = match r.lookups.as_slice() {
        spans if spans.len() == n => (false, spans),
        [first, spans @ ..]
            if n == 1
                && spans.len() == 1
                && first.fresh_literal(&r.revision, identifier(goal)?) =>
        {
            (true, spans)
        }
        _ => return None,
    };
    let mut bytes = 0u64;
    let mut targets = Vec::with_capacity(n);
    for lookup in spans {
        let target = lookup.fresh_range(&r.revision)?;
        let reference = r
            .refs
            .iter()
            .find(|item| item["path"] == target.path && item["line"] == target.start)?;
        let size = reference["to"]
            .as_u64()?
            .checked_sub(reference["from"].as_u64()?)?;
        bytes = bytes.checked_add(size)?;
        if size == 0 || bytes > MAX_EVIDENCE || (search && target.start != target.end) {
            return None;
        }
        targets.push(target);
    }
    crate::edit::validate_ranges(&targets).ok()?;
    Some(Cited { targets, search })
}

impl Learner {
    pub(crate) fn can_recover(&self) -> bool {
        !self.off && !matches!(self.pending, Trial::Control | Trial::Read)
    }

    pub(super) fn forget(&mut self) {
        *self = Self {
            off: self.off,
            ..Self::default()
        }
    }

    pub(super) fn command(&mut self, arg: &str) -> Result<String> {
        match arg {
            "off" => {
                self.off = true;
                self.forget();
            }
            "auto" => self.off = false,
            "reset" => self.forget(),
            "" => (),
            _ => {
                return Err(Problem::blocked(
                    "Use /learning, /learning auto, /learning off or /learning reset.",
                ));
            }
        }
        if self.off {
            return Ok("Learning off · session routines cleared".into());
        }
        Ok(format!(
            "Learning auto · this chat only · {} fewer decisions observed · {} controls\n  {} fewer reported tokens on successful repeats · billing unknown\n  {}",
            self.reductions,
            self.controls,
            self.token_reduction,
            self.last.unwrap_or(
                "An identical question can start with a fresh read or search. No background requests."
            )
        ))
    }

    // Session-local, keyed by the enclosing grant and type of work. Do not
    // assume model capability from its name or release date. Offer one trial,
    // then challenge by omission. A model cannot change its own setting.
    fn family(r: &Receipt) -> Option<usize> {
        if (r.host_commands.is_some() || r.sandbox.is_some()) || !r.limits.help_level.auto() {
            return None;
        }
        match r.intent.as_str() {
            "ask" => Some(0),
            "chat" => Some(1),
            "fix" => Some(2),
            _ => None,
        }
    }

    pub(crate) fn consume_difficulty(&mut self, r: &Receipt) -> bool {
        let Some(family) = Self::family(r) else {
            return false;
        };
        !self.off
            && self.difficulty[family].take().is_some_and(|then| {
                r.started_ms
                    .checked_sub(then)
                    .is_some_and(|age| age < LIFETIME_MS)
            })
    }

    /// Before a task. Hardware, source and grants are rechecked normally.
    /// Even a matching question never bypasses a read or a provider decision.
    pub(crate) fn prepare(&mut self, r: &Receipt, goal: &str, contextual: bool) -> Option<Opening> {
        if self.pending == Trial::Read || self.pending == Trial::Control {
            self.retire("Routine retired after an interrupted trial.");
        }
        self.pending = Trial::Skip;
        if self.off {
            return None;
        }
        if self.skill.as_ref().is_some_and(|old| {
            old.revision != r.revision
                || r.started_ms < old.created_ms
                || r.started_ms - old.created_ms >= LIFETIME_MS
                || old.turns >= MAX_TURNS
        }) {
            self.skill = None;
            self.last = Some("Routine expired or the source changed.");
        }
        if let Some(old) = self.skill.as_mut() {
            old.turns += 1;
        }
        if contextual
            || !r.scope.inventory.project
            || !r.limits.help_level.auto()
            || r.intent != "ask"
            || r.frozen.is_some()
            || (r.host_commands.is_some() || r.sandbox.is_some())
            || r.parent.is_some()
            || r.addons.is_some()
            || r.session.is_some()
            || r.follow.is_some()
            || !r.pins.is_empty()
            || r.recipe.is_some()
        {
            return None;
        }
        let Some(old) = self.skill.as_mut().filter(|entry| entry.goal == shape(r)) else {
            self.pending = Trial::Observe;
            return None;
        };
        if old.retired
            || old
                .cited
                .targets
                .iter()
                .any(|target| !r.scope.entries.contains_key(&target.path))
        {
            return None;
        }
        if old.next >= CHALLENGE {
            self.pending = Trial::Control;
            self.controls = self.controls.saturating_add(1);
            return None;
        }
        let opening = if old.cited.search {
            Opening::Search(identifier(goal)?.to_owned())
        } else {
            Opening::Ranges(old.cited.targets.clone())
        };
        self.pending = Trial::Read;
        Some(opening)
    }

    fn retire(&mut self, reason: &'static str) {
        if let Some(old) = self.skill.as_mut() {
            old.retired = true;
        }
        self.last = Some(reason);
    }

    /// After a settled task. An equal answer is a regression guard only.
    /// It never changes the verdict or establishes that the answer is right.
    pub(crate) fn settle(&mut self, r: &Receipt, goal: &str) {
        if !self.off
            && let Some(index) = Self::family(r)
            && crate::guidance::recovered_operation(r)
        {
            self.difficulty[index] = Some(r.started_ms);
            self.last =
                Some("An operation failed. Try a focused example on the next matching task.");
        }
        let trial = std::mem::take(&mut self.pending);
        if trial == Trial::Skip {
            return;
        }
        let observed = cited_reads(r, goal);
        if trial == Trial::Observe {
            if let Some(cited) = observed
                && (2..=1 + cited.targets.len() as u32).contains(&r.usage.decisions)
            {
                let search = cited.search;
                self.skill = Some(Box::new(Example {
                    goal: shape(r),
                    revision: r.revision.clone(),
                    created_ms: r.started_ms,
                    turns: 0,
                    next: 0,
                    cited,
                    decisions: r.usage.decisions,
                    answer: output(r),
                    token_cost: token_cost(r),
                    uncached: uncached(r),
                    prompt_bytes: prompt_bytes(r),
                    retired: false,
                }));
                self.last = Some(if search {
                    "One named search matched. On a repeat, try searching again first."
                } else if r.refs.len() == 1 {
                    "One cited read matched. On a repeat, try reading that range first."
                } else {
                    "Cited ranges matched. On a repeat, try opening them together."
                });
            }
            return;
        }
        let Some(old) = self.skill.as_mut() else {
            return;
        };
        if observed.as_ref() != Some(&old.cited)
            || r.revision != old.revision
            || output(r) != old.answer
        {
            self.retire("Routine retired after a different answer, citation or outcome.");
        } else if trial == Trial::Control {
            if !(2..=1 + old.cited.targets.len() as u32).contains(&r.usage.decisions) {
                self.retire("Routine retired because the control path changed.");
                return;
            }
            old.decisions = r.usage.decisions;
            old.token_cost = token_cost(r);
            old.uncached = uncached(r);
            old.prompt_bytes = prompt_bytes(r);
            old.next = 0;
            self.last = Some("Control completed with the same citation. No shortcut used.");
        } else if r.usage.decisions != 1
            || token_cost(r) >= old.token_cost
            || uncached(r) > old.uncached
            || prompt_bytes(r) >= old.prompt_bytes
        {
            self.retire("Routine retired because a repeat saved no work.");
        } else {
            old.next += 1;
            self.reductions = self.reductions.saturating_add(old.decisions - 1);
            self.token_reduction = self
                .token_reduction
                .saturating_add(old.token_cost - token_cost(r));
            self.last = Some(if old.cited.search {
                "A fresh search saved one decision with the same answer and citation."
            } else if old.cited.targets.len() == 1 {
                "A fresh read saved one decision with the same answer and citation."
            } else {
                "One fresh range group took fewer decisions with the same answer and citations."
            });
        }
    }
}

#[cfg(test)]
mod tests {
    use super::identifier;

    #[test]
    fn match_only_a_single_explicit_identifier() {
        assert_eq!(identifier("Locate `_Total42`."), Some("_Total42"));
        for s in [
            "price",
            "``",
            "`price",
            "`price` `fee`",
            "`cart.price`",
            "`5tax`",
            "```value```",
            "`táx`",
            "`a b`",
            r"\`hidden`",
        ] {
            assert!(identifier(s).is_none(), "{s}");
        }
        assert!(identifier(&format!("`{}`", "p".repeat(65))).is_none());
    }
}
