//! Ephemeral state for one conversation. The saved grant identifies the
//! project object, principal, model, endpoint and policy as well as a fresh
//! generation. The controller revalidates actual rights on every dispatch.
use crate::{problem::Status, source, store::Receipt};
use serde_json::{Value, json};
use std::collections::VecDeque;

// Compact working context, never an authorization or an observation. Keep
// whole messages. Do not store excerpts, tool results, live paths, command
// output, span handles or prior evidence in the journal.
const TURNS: usize = 2;
const REPLY: usize = 768;
const HINTS: usize = 3;

// A cited or saved line is a suggestion for a fresh read. Use the exact image of the
// individual file because changing permissions changes the project digest.
// Nothing here authorizes the new task to see a path, or counts as evidence.
struct Location {
    path: String,
    revision: source::FileHash,
    line: usize,
}

fn first_changed(before: &str, after: &str) -> usize {
    let mut old = before.split_inclusive('\n');
    let mut line = 0;
    for row in after.split_inclusive('\n') {
        line += 1;
        if old.next() != Some(row) {
            break;
        }
    }
    // A deletion at EOF anchors to the last line still present.
    line
}

fn saved_lines(ws: &crate::edit::Workspace) -> Vec<Location> {
    ws.original
        .iter()
        .zip(&ws.files)
        .filter_map(|((name, before), (path, after))| {
            if name != path
                || path.len() > 256
                || after.is_empty()
                || std::sync::Arc::ptr_eq(before, after)
                || before == after
            {
                return None;
            }
            let entry = ws.scope.entries.get(path)?;
            Some(Location {
                path: path.clone(),
                revision: entry.image(after).revision,
                line: first_changed(before, after),
            })
        })
        .take(HINTS)
        .collect()
}

enum Hints {
    Cited(Vec<Location>),
    Installed(Vec<Location>),
}

struct Turn {
    goal: String,
    revision: Option<String>,
    reply: Option<String>,
    outcome: &'static str,
    hints: Hints,
    live: bool,
}

#[derive(Default)]
pub(crate) struct Memory {
    pub(crate) learning: super::learning::Learner,
    grant: Option<Vec<u8>>,
    pub(crate) draft: Option<crate::sandbox::Draft>,
    pub(crate) cache: Option<String>,
    pub(crate) prefix_cache: bool,
    turns: VecDeque<Turn>,
}

impl Memory {
    pub(super) fn grant(&self) -> Option<&[u8]> {
        self.grant.as_deref()
    }

    /// Only a change requested in this chat may carry a prefix forward.
    /// Never bridge a revocation, regrant from another client or route change.
    pub(super) fn observe(&mut self, observed: Option<&[u8]>, approved: Option<&[u8]>) {
        if self.grant() != observed || observed.is_none() || approved.is_none() {
            self.clear();
        }
        if self.grant() != approved {
            self.learning.forget();
            // Never transfer a live turn across permission boundaries.
            // The signed-in account and compatible prefix namespace survive.
            self.leave_live();
            self.grant = approved.map(<[u8]>::to_vec);
        }
    }

    /// Never carry a tool capability, raw output, or the old grant into a
    /// follow-up. Reopen every reference through the new task's reader. A
    /// changed view also removes any model prose derived from the old view.
    pub(crate) fn view(&self, task: &Receipt, goal: &str) -> Option<Value> {
        // A repeated follow-up such as "fix it" can still need the older turn.
        let repeat = self
            .turns
            .back()
            .is_some_and(|last| last.goal == goal && last.outcome == "answered");
        let keep = self.turns.len() - usize::from(repeat);
        if keep == 0 {
            return None;
        }
        let mut older = Vec::with_capacity(keep);
        for turn in self.turns.iter().take(keep) {
            let mut item = json!({"request":turn.goal,"outcome":turn.outcome});
            if turn.revision.as_ref() == Some(&task.scope.revision)
                && let Some(answer) = &turn.reply
            {
                item["reply"] = json!(answer);
            }
            let (key, hints) = match &turn.hints {
                Hints::Cited(lines) => ("previous_locations", lines),
                Hints::Installed(lines) => ("saved_locations", lines),
            };
            let current: Vec<_> = hints
                .iter()
                .filter(|hint| {
                    task.scope.entries.get(&hint.path).is_some_and(|entry| {
                        entry.manifest.present && entry.manifest.revision == hint.revision
                    })
                })
                .map(|hint| json!({"path":hint.path,"line":hint.line}))
                .collect();
            if !current.is_empty() {
                item[key] = json!(current);
            }
            older.push(item);
        }
        Some(json!({
            "use":"Prior conversation for reference only. The current goal controls. Inspect again before relying on older answers or locations.",
            "previous":older,
        }))
    }

    /// Called only after settling the task, including any host publication.
    pub(crate) fn finish(&mut self, goal: String, task: &Receipt, ws: &crate::edit::Workspace) {
        if let Some(draft) = crate::sandbox::Draft::finished(task) {
            self.draft = Some(draft);
        }
        if task.outstanding() || goal.len() > 4096 || source::safe_text(&goal).is_err() {
            return;
        }
        let outcome = match task.status {
            Status::Answered => "answered",
            Status::Verified if task.host == Some(true) => "checked and saved",
            Status::Verified => "checked private patch",
            Status::Partial if task.host == Some(true) => "saved without checks",
            Status::Partial if task.sandbox.is_some() => "private sandbox result, unverified",
            Status::Partial if task.host_commands.is_some_and(|n| n > 0) => {
                "command ran, effects unverified"
            }
            _ => return,
        };
        let live = task.host_commands.is_some() || task.sandbox.is_some();
        let mut targets = Vec::new();
        let mut reply = None;
        if !live && task.status == Status::Answered && task.revision == task.scope.revision {
            for reference in task.refs.iter().take(HINTS) {
                if let (Some(path), Some(line)) =
                    (reference["path"].as_str(), reference["line"].as_u64())
                    && path.len() <= 256
                    && let Some(entry) = task.scope.entries.get(path)
                    && entry.manifest.present
                    && line > 0
                    && let Ok(line) = usize::try_from(line)
                {
                    targets.push(Location {
                        path: path.into(),
                        line,
                        revision: entry.manifest.revision,
                    });
                }
            }
            if !targets.is_empty()
                && !task.answer.is_empty()
                && task.answer.len() <= REPLY
                && source::safe_text(&task.answer).is_ok()
            {
                reply = Some(task.answer.clone());
            }
        }
        if self.turns.back().is_some_and(|t| t.goal == goal) {
            self.turns.pop_back();
        }
        if self.turns.len() == TURNS {
            self.turns.pop_front();
        }
        self.turns.push_back(Turn {
            goal,
            outcome,
            live,
            reply,
            hints: if !live && task.host == Some(true) && task.revision == ws.revision {
                Hints::Installed(saved_lines(ws))
            } else {
                Hints::Cited(targets)
            },
            revision: (!live).then(|| task.scope.revision.clone()),
        });
    }

    pub(super) fn leave_live(&mut self) {
        self.draft = None;
        self.turns.retain(|turn| !turn.live);
    }

    pub(super) fn forget(&mut self) {
        self.draft = None;
        self.cache = None;
        self.prefix_cache = false;
        self.turns.clear();
        self.learning.forget();
    }

    pub(super) fn clear(&mut self) {
        self.grant = None;
        self.forget();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn changed_line_is_in_the_installed_file() {
        assert_eq!(first_changed("a\nb\nc\n", "a\n"), 1);
        assert_eq!(first_changed("a\n", "a\nb\n"), 2);
        assert_eq!(first_changed("a\nb\n", "a\nc\n"), 2);
        assert_eq!(first_changed("ä\r\nb\r\n", "ä\r\nb\n"), 2);
        assert_eq!(first_changed("ä\n", "ä"), 1);
        assert_eq!(first_changed("", "new"), 1);
        assert_eq!(first_changed("a\n", ""), 0);
    }

    #[test]
    fn intentional_switch_preserves_namespace_but_lost_authority_rotates_it() {
        let mut m = Memory::default();
        m.observe(None, Some(b"first"));
        m.cache = Some("one".into());
        m.prefix_cache = true;
        m.observe(Some(b"first"), Some(b"second"));
        m.observe(Some(b"second"), Some(b"second"));
        assert_eq!(m.cache.as_deref(), Some("one"));
        assert!(m.prefix_cache);
        m.observe(Some(b"other"), Some(b"other"));
        assert!(!m.prefix_cache);
        assert_eq!(m.cache, None);
        m.cache = Some("two".into());
        m.observe(None, Some(b"fresh"));
        assert_eq!(m.cache, None);
        m.cache = Some("three".into());
        m.prefix_cache = true;
        m.forget();
        assert!(!m.prefix_cache);
        assert_eq!(m.grant(), Some(b"fresh".as_slice()));
        assert_eq!(m.cache, None);
    }
}
