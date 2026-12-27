//! One session-local, reversible built-in skill. It can propose exactly one
//! fresh, bounded inspect. Its hooks cannot add tools, rights, model requests
//! or checks, run a shell, substitute an answer, or publish a result.
use crate::{
    edit::LineRange,
    problem::{Problem, Result, Status, hash_json},
    store::Receipt,
};

const LIFETIME_MS: u64 = 30 * 60 * 1000;
const MAX_TURNS: u8 = 12;
const CHALLENGE: u8 = 3;

struct Example {
    // Project, principal, model, policy, schema and permission generation
    // are already pinned by the enclosing conversation. Reset on any change.
    goal: String,
    revision: String,
    created_ms: u64,
    turns: u8,
    next: u8,
    target: LineRange,
    answer: String,
    token_cost: u64,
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
    controls: u32,
}

fn shape(r: &Receipt) -> String {
    hash_json("bolt.read.skill/1", &(&r.goal_digest, &r.intent))
}

fn token_cost(r: &Receipt) -> u64 {
    r.usage.input_tokens.saturating_add(r.usage.output_tokens)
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

fn cited_read(r: &Receipt) -> Option<LineRange> {
    let [reference] = r.refs.as_slice() else {
        return None;
    };
    let [lookup] = r.lookups.as_slice() else {
        return None;
    };
    if r.status != Status::Answered
        || r.answer.is_empty()
        || !r.problems.is_empty()
        || r.outstanding()
        || r.usage.invalid_actions != 0
        || r.usage.edits != 0
        || r.usage.repeated_reads != 0
        || !r.usage.help.is_empty()
        || r.usage.reported_turns != r.usage.decisions
        || r.usage.attempts() != u64::from(r.usage.decisions)
        || r.usage.input_tokens == 0
        || r.usage.output_tokens == 0
        || reference["to"]
            .as_u64()?
            .checked_sub(reference["from"].as_u64()?)?
            > 4096
    {
        return None;
    }
    let target = lookup.fresh_range(&r.revision)?;
    if reference["path"] != target.path || reference["line"] != target.start {
        return None;
    }
    Some(target)
}

impl Learner {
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
            "Learning auto · this chat only · {} fewer decisions observed · {} controls\n  {}",
            self.reductions,
            self.controls,
            self.last.unwrap_or(
                "An identical question can start with a fresh read. No background requests."
            )
        ))
    }

    // Session-local, keyed by the enclosing grant and type of work. Do not
    // assume model capability from its name or release date. Offer one trial,
    // then challenge by omission. A model cannot change its own setting.
    fn family(r: &Receipt) -> Option<usize> {
        if r.host_commands.is_some() || !r.limits.help_level.auto() {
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
    pub(crate) fn prepare(&mut self, r: &Receipt, contextual: bool) -> Option<LineRange> {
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
                || r.started_ms - old.created_ms > LIFETIME_MS
                || old.turns >= MAX_TURNS
        }) {
            self.skill = None;
            self.last = Some("Routine expired or the source changed.");
        }
        if let Some(old) = self.skill.as_mut() {
            old.turns += 1;
        }
        if contextual
            || !r.limits.help_level.auto()
            || r.intent != "ask"
            || r.frozen.is_some()
            || r.host_commands.is_some()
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
        if old.retired || !r.scope.entries.contains_key(&old.target.path) {
            return None;
        }
        if old.next >= CHALLENGE {
            self.pending = Trial::Control;
            self.controls = self.controls.saturating_add(1);
            return None;
        }
        self.pending = Trial::Read;
        Some(LineRange {
            path: old.target.path.clone(),
            start: old.target.start,
            end: old.target.end,
        })
    }

    fn retire(&mut self, reason: &'static str) {
        if let Some(old) = self.skill.as_mut() {
            old.retired = true;
        }
        self.last = Some(reason);
    }

    /// After a settled task. An equal answer is a regression guard only.
    /// It never changes the verdict or establishes that the answer is right.
    pub(crate) fn settle(&mut self, r: &Receipt) {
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
        let target = cited_read(r);
        if trial == Trial::Observe {
            if r.usage.decisions == 2
                && let Some(target) = target
            {
                self.skill = Some(Box::new(Example {
                    goal: shape(r),
                    revision: r.revision.clone(),
                    created_ms: r.started_ms,
                    turns: 0,
                    next: 0,
                    target,
                    answer: output(r),
                    token_cost: token_cost(r),
                    prompt_bytes: prompt_bytes(r),
                    retired: false,
                }));
                self.last =
                    Some("One cited read matched. On a repeat, try reading that range first.");
            }
            return;
        }
        let Some(old) = self.skill.as_mut() else {
            return;
        };
        if target.is_none() || r.revision != old.revision || output(r) != old.answer {
            self.retire("Routine retired after a different answer, citation or outcome.");
        } else if trial == Trial::Control {
            if r.usage.decisions != 2 {
                self.retire("Routine retired because a control no longer took two decisions.");
                return;
            }
            old.token_cost = token_cost(r);
            old.prompt_bytes = prompt_bytes(r);
            old.next = 0;
            self.last = Some("Control completed with the same citation. No shortcut used.");
        } else if r.usage.decisions != 1
            || token_cost(r) >= old.token_cost
            || prompt_bytes(r) >= old.prompt_bytes
        {
            self.retire("Routine retired because a repeat saved no work.");
        } else {
            old.next += 1;
            self.reductions = self.reductions.saturating_add(1);
            self.last = Some("A fresh read saved one decision with the same answer and citation.");
        }
    }
}
