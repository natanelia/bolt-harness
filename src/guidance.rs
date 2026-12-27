//! Optional next-turn guidance. No inference, authority, check selection or
//! retry can originate here. The input is a fixed reason code, never prose.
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
    r.usage.help.push(Note {
        decision: r.usage.decisions,
        revision: r.revision.clone(),
        reason,
        action: match r.limits.help_level {
            Level::Minimal => Action::Minimal,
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
    notes.len() <= 5
        && notes.iter().enumerate().all(|(i, n)| {
            (1..=r.usage.decisions).contains(&n.decision)
                && valid_hex(&n.revision, 64)
                && notes[..i]
                    .iter()
                    .all(|prev| prev.decision < n.decision && prev.reason != n.reason)
                && match r.limits.help_level {
                    Level::Auto => n.action == Action::Uncalibrated,
                    Level::Minimal => n.action == Action::Minimal,
                    Level::Guided => matches!(
                        n.action,
                        Action::Capacity | Action::Included | Action::NoNextRequest
                    ),
                }
        })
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
