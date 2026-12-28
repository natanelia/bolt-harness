//! Optional next-turn guidance. No inference, authority, check selection or
//! retry can originate here. The input is a fixed reason code, never prose.
pub(crate) mod mention;
use crate::{problem::valid_hex, store::Receipt};
use clap::ValueEnum;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

#[derive(Debug, Default, Clone, Copy, PartialEq, Eq, Serialize, Deserialize, ValueEnum)]
#[serde(rename_all = "snake_case")]
pub enum Level {
    #[default]
    Auto,
    Minimal,
    Guided,
}

impl Level {
    pub fn auto(&self) -> bool {
        *self == Self::Auto
    }
    pub fn label(self) -> &'static str {
        match self {
            Self::Auto => "auto",
            Self::Minimal => "minimal",
            Self::Guided => "guided",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Reason {
    InvalidRequest,
    EditConflict,
    RepeatedLookup,
    UnchangedCheck,
    RepeatedFailure,
}

impl Reason {
    fn trigger(self) -> &'static str {
        match self {
            Self::InvalidRequest => "The requested action was rejected.",
            Self::EditConflict => "An edit did not match the current private revision.",
            Self::RepeatedLookup => "A lookup repeated existing evidence.",
            Self::UnchangedCheck => "The same check was requested again on unchanged inputs.",
            Self::RepeatedFailure => "Different edits produced the same failing witness.",
        }
    }
    fn hint(self) -> &'static str {
        match self {
            Self::InvalidRequest => {
                "Use discover tools for supported operations. Copy one valid shape and supply its required fields only."
            }
            Self::EditConflict => {
                "Use the current revision, inspect the smallest enclosing span and include enough exact context to identify one site."
            }
            Self::RepeatedLookup => {
                "Use the existing reference if it settles the question. Otherwise narrow the search to a new path or caller."
            }
            Self::UnchangedCheck => {
                "Use the existing check result. Identify the failing example and change the proposal before another check."
            }
            Self::RepeatedFailure => {
                "Compare expected and observed values for the first failing example. Revisit the hypothesis or report the remaining uncertainty."
            }
        }
    }
    fn bytes(self) -> usize {
        // One JSON object member, with the comma replacing the outer braces.
        serde_json::to_vec(&json!({"guidance": self.hint()}))
            .unwrap()
            .len()
            - 1
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
enum Action {
    Uncalibrated,
    Minimal,
    NoNextRequest,
    Capacity,
    Included,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Note {
    reason: Reason,
    decision: u32,
    revision: String,
    action: Action,
}

impl Note {
    pub fn public(&self) -> Value {
        let include = self.action == Action::Included;
        json!({"class": self.reason, "decision": self.decision, "revision": self.revision,
            "trigger": self.reason.trigger(), "action": self.action,
            "guidance": include.then(|| self.reason.hint()),
            "context_bytes": if include { self.reason.bytes() } else { 0 },
            "additional_requests": 0, "incremental_tokens": if include {None} else {Some(0)},
            "incremental_microusd": if include {None} else {Some(0)}})
    }
    pub fn display(&self) -> String {
        let cause = self.reason.trigger();
        let action = match self.action {
            Action::Uncalibrated => "Auto has no validated rule for this route.",
            Action::Minimal => "Minimal help was selected.",
            Action::NoNextRequest => "No further request was prepared.",
            Action::Capacity => "Preserved space for task evidence.",
            Action::Included => {
                return format!(
                    "Turn {} · {cause} {} · +{} context bytes · token and price impact unknown · no extra call",
                    self.decision,
                    self.reason.hint(),
                    self.reason.bytes()
                );
            }
        };
        format!(
            "Turn {} · {cause} {action} · 0 added bytes · no extra call",
            self.decision
        )
    }
}

pub fn remember(r: &mut Receipt, reason: Reason) {
    if r.usage.help.iter().any(|n| n.reason == reason) {
        return;
    }
    let auto = adaptive(r);
    r.usage.help.push(Note {
        decision: r.usage.decisions,
        revision: r.revision.clone(),
        reason,
        action: match r.limits.help_level {
            Level::Minimal => Action::Minimal,
            Level::Auto if auto => Action::NoNextRequest,
            Level::Auto => Action::Uncalibrated,
            Level::Guided => Action::NoNextRequest,
        },
    });
}

/// Assemble only into an already necessary request. Skipping an optional
/// hint preserves all existing observations and their truncation order.
pub fn attach(r: &mut Receipt, context: &mut Value, remaining: usize) {
    if let Some(note) = r.usage.help.last_mut()
        && note.action == Action::NoNextRequest
        && note.decision == r.usage.decisions
        && note.revision == r.revision
    {
        if note.reason.bytes() <= remaining {
            context["guidance"] = json!(note.reason.hint());
            note.action = Action::Included;
        } else {
            note.action = Action::Capacity;
        }
    }
}

pub fn valid(r: &Receipt) -> bool {
    let notes = &r.usage.help;
    r.usage.coaching.is_none_or(|c| c.valid(r))
        && notes.len() <= 5
        && notes.iter().enumerate().all(|(i, n)| {
            (1..=r.usage.decisions).contains(&n.decision)
                && valid_hex(&n.revision, 64)
                && notes[..i]
                    .iter()
                    .all(|prev| prev.decision < n.decision && prev.reason != n.reason)
                && match r.limits.help_level {
                    Level::Auto => {
                        n.action == Action::Uncalibrated
                            || (adaptive(r)
                                && matches!(
                                    n.action,
                                    Action::Capacity | Action::Included | Action::NoNextRequest
                                ))
                    }
                    Level::Minimal => n.action == Action::Minimal,
                    Level::Guided => matches!(
                        n.action,
                        Action::Capacity | Action::Included | Action::NoNextRequest
                    ),
                }
        })
}

/// One typed example in the changing tail. Never include source, a generated
/// completion, an old handle, a user-controlled tool name or a proposed result.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
enum Shape {
    Read,
    Cite,
    Chat,
    Edit,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
enum Trigger {
    Guided,
    Recovery,
    PriorDifficulty,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Coaching {
    shape: Shape,
    trigger: Trigger,
    decision: u32,
    context_bytes: usize,
}

impl Coaching {
    fn valid(self, r: &Receipt) -> bool {
        (1..=r.usage.decisions.saturating_add(1)).contains(&self.decision)
            && (1..=1024).contains(&self.context_bytes)
            && match self.shape {
                Shape::Read => true,
                Shape::Cite => matches!(r.intent.as_str(), "ask" | "chat"),
                Shape::Edit => r.intent == "fix",
                Shape::Chat => r.intent == "chat" && r.scope.entries.values().any(|e| e.editable()),
            }
            && adaptive(r)
            && match self.trigger {
                Trigger::Guided => r.limits.help_level == Level::Guided,
                Trigger::Recovery => {
                    r.limits.help_level.auto()
                        && r.usage
                            .help
                            .iter()
                            .any(|hint| hint.decision < self.decision)
                }
                Trigger::PriorDifficulty => r.limits.help_level.auto(),
            }
    }
    pub fn display(self) -> String {
        let why = match self.trigger {
            Trigger::Guided => "Guided help",
            Trigger::Recovery => "A failed operation in this task",
            Trigger::PriorDifficulty => "A failed operation on an earlier task in this chat",
        };
        let shape = match self.shape {
            Shape::Read => "inspect",
            Shape::Cite => "finish",
            Shape::Chat => "answer or edit",
            Shape::Edit => "change",
        };
        format!(
            "{why} · {shape} example for turn {} · {} context bytes · no extra call",
            self.decision, self.context_bytes
        )
    }
}

fn adaptive(r: &Receipt) -> bool {
    matches!(r.provider.as_str(), "local" | "chatgpt")
        && r.host_commands.is_none()
        && r.sandbox.is_none()
        && r.addons.is_none()
}

pub(crate) fn recovered_operation(r: &Receipt) -> bool {
    adaptive(r)
        && matches!(
            r.status,
            crate::problem::Status::Answered | crate::problem::Status::Verified
        )
        && r.usage
            .coaching
            .is_none_or(|coaching| coaching.trigger == Trigger::Recovery)
        && !r.usage.help.is_empty()
        && r.limits.help_level.auto()
        && !r.outstanding()
        && r.usage.attempts() == u64::from(r.usage.reported_turns)
}

// This only shortens two already permitted decisions. The same checks
// for a private replacement and an explicit unchecked finish still apply.
fn may_finish_edit(r: &Receipt) -> bool {
    adaptive(r)
        && r.limits.help_level == Level::Guided
        && r.intent == "chat"
        && r.scope.inventory.project
        && r.frozen.is_none()
        && !r.explain_change
        && r.usage.edits == 0
        && r.revision == r.scope.revision
        && r.parent.is_none()
        && r.session.is_none()
        && r.follow.is_none()
        && r.recipe.is_none()
        && !r.scope.allows_deletion()
        && r.problems.is_empty()
}

pub(crate) fn paired_finish(r: &Receipt) -> bool {
    may_finish_edit(r)
        && r.usage.coaching.is_some_and(|cue| {
            cue.shape == Shape::Chat
                && cue.trigger == Trigger::Guided
                && cue.decision == r.usage.decisions
        })
}

pub(crate) fn project(
    r: &mut Receipt,
    ws: &crate::edit::Workspace,
    earlier: bool,
    view: &mut Value,
    free: usize,
) {
    let before = r
        .usage
        .help
        .last()
        .is_some_and(|n| n.action == Action::NoNextRequest);
    attach(r, view, free);
    if !adaptive(r)
        || r.usage.coaching.is_some()
        || r.usage.edits != 0
        || r.limits.help_level == Level::Minimal
    {
        return;
    }
    let trigger = if r.limits.help_level == Level::Guided {
        Trigger::Guided
    } else if !r.usage.help.is_empty() {
        Trigger::Recovery
    } else if earlier {
        Trigger::PriorDifficulty
    } else {
        return;
    };
    let spent = if before
        && let Some(note) = r.usage.help.last()
        && note.action == Action::Included
    {
        note.reason.bytes()
    } else {
        0
    };
    let (shape, text) = if let Some((id, editable)) = ws.only_span() {
        match r.intent.as_str() {
            "chat" if editable && ws.single_line(id) && may_finish_edit(r) => (
                Shape::Chat,
                format!(
                    r#"For a question answer with {{"action":{{"op":"finish","answer":"<answer>","refs":["{id}"]}}}}. Only if the entire request is one exact edit on this line, change and finish on success with {{"action":{{"op":"change","base":"{}","edits":[{{"span":"{id}","old":"<exact substring>","new":"<replacement>"}}],"finish":"<brief summary>"}}}}. No checks selected. Omit finish when more work is needed."#,
                    ws.alias()
                ),
            ),
            "chat" if editable => (
                Shape::Chat,
                format!(
                    r#"Choose one action. If the question is settled, answer it using {{"action":{{"op":"finish","answer":"<answer>","refs":["{id}"]}}}}. Only for an explicitly requested edit to this span, use {{"action":{{"op":"change","base":"{}","edits":[{{"span":"{id}","old":"<exact substring>","new":"<replacement>"}}]}}}}."#,
                    ws.alias()
                ),
            ),
            "ask" | "chat" => (
                Shape::Cite,
                format!(
                    r#"When the evidence answers the question, finish now. Match the requested format. A string's value excludes its surrounding code quotes. Cite the span ID, e.g. {{"action":{{"op":"finish","answer":"<answer>","refs":["{id}"]}}}}."#
                ),
            ),
            "fix" if editable => (
                Shape::Edit,
                format!(
                    r#"If the text contains the requested edit target, change now. Return {{"action":{{"op":"change","base":"{}","edits":[{{"span":"{id}","old":"<exact substring>","new":"<replacement>"}}]}}}}."#,
                    ws.alias()
                ),
            ),
            _ => return,
        }
    } else if r.lookups.is_empty() && r.scope.entries.len() == 1 {
        let path = r.scope.entries.first_key_value().unwrap().0;
        let read = json!({"action":{"op":"inspect","path":path,"start":1,"end":0,"query":""}});
        (
            Shape::Read,
            format!("Inspect the file first when you need evidence. Use {read}."),
        )
    } else {
        return;
    };
    let context_bytes = serde_json::to_vec(&json!({"response":&text}))
        .unwrap()
        .len()
        - 1;
    if context_bytes > 1024 || context_bytes > free.saturating_sub(spent) {
        return;
    }
    view["response"] = Value::String(text);
    r.usage.coaching = Some(Coaching {
        shape,
        trigger,
        decision: r.usage.decisions.saturating_add(1),
        context_bytes,
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn counts_inserted_json_bytes_in_nonempty_request() {
        for why in [
            Reason::InvalidRequest,
            Reason::EditConflict,
            Reason::RepeatedLookup,
            Reason::UnchangedCheck,
            Reason::RepeatedFailure,
        ] {
            let mut value = json!({"goal":"已选择", "recent":[]});
            let before = serde_json::to_vec(&value).unwrap().len();
            value["guidance"] = json!(why.hint());
            assert_eq!(
                serde_json::to_vec(&value).unwrap().len() - before,
                why.bytes()
            );
        }
    }
}
