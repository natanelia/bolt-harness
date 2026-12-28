//! In-chat access to the same private checkpoints as the one-shot commands.
//! Row numbers resolve only against the last completely rendered page. Never
//! look up an ordinal by sorting again. Opening still verifies the entire ID.
use super::{Action, Clock, Command, Problem, Result, Session, Status, Ui};
use crate::store::session;
use serde_json::Value;

fn select(page: &[String], spec: &str) -> Result<String> {
    if crate::problem::valid_hex(spec, 32) {
        return Ok(spec.to_owned());
    }
    if spec.len() <= 2
        && !spec.starts_with('0')
        && spec.bytes().all(|b| b.is_ascii_digit())
        && let Ok(row) = spec.parse::<usize>()
        && let Some(id) = row.checked_sub(1).and_then(|n| page.get(n))
    {
        return Ok(id.clone());
    }
    Err(Problem::blocked(
        "Use a row from /sessions or a complete session ID.",
    ))
}

impl Session {
    pub(super) fn history_action(&self, arg: &str) -> Result<Action> {
        let help = || {
            Problem::blocked("Use /session, /session new, /session open NUMBER or /session close.")
        };
        let words: Vec<_> = arg.split_ascii_whitespace().take(4).collect();
        let (id, after) = match words.as_slice() {
            ["new"] => return Ok(Action::Checkpoint(Some("new".into()))),
            ["close"] => return Ok(Action::Checkpoint(None)),
            ["open", spec] => {
                return Ok(Action::Checkpoint(Some(select(&self.session_page, spec)?)));
            }
            [] => (
                self.setup.session.clone().ok_or_else(|| {
                    Problem::blocked(
                        "No session open. Use /session new to start one or /sessions to browse.",
                    )
                })?,
                None,
            ),
            [spec] => (select(&self.session_page, spec)?, None),
            [spec, "after", n] => (
                select(&self.session_page, spec)?,
                Some(n.parse().map_err(|_| help())?),
            ),
            _ => return Err(help()),
        };
        Ok(Action::Command(Box::new(Command::Session(
            session::Command {
                id,
                base: self.setup.scope.base.clone(),
                after,
                audit: false,
                forget: false,
                confirm: None,
            },
        ))))
    }

    pub(super) fn checkpoint(
        &mut self,
        requested: Option<String>,
        clock: &Clock,
        ui: &mut Ui,
    ) -> Result<Status> {
        if self.setup.session == requested {
            return Err(Problem::blocked(if requested.is_some() {
                "This session is already open. Use /session to see its history."
            } else {
                "No session is open."
            }));
        }
        // A session boundary is never an implicit /clear. In particular it
        // cannot widen a read-only file selection into project permission.
        if !self.offer_preview("")
            || !self.setup.scope.grant.globs.is_empty()
            || self.question.is_some()
        {
            return Err(Problem::blocked(
                "Clear file and check selections before changing sessions. Use /clear for a chat selection.",
            ));
        }
        clock.admit_controller(false)?;
        let (next, latest, mut text) = if let Some(spec) = requested {
            let (id, latest, count) =
                session::start_chat(self.state.as_deref(), &self.setup.scope.base, &spec, clock)?;
            let mut text = if spec == "new" {
                format!("New session {id} · Saving future task references.")
            } else {
                let unit = if count == 1 { "turn" } else { "turns" };
                format!("Opened session {id} · {count} recorded {unit}.")
            };
            if let Some(task) = &latest {
                text.push_str(&format!("\n  Latest · {task} · /review"));
            }
            (Some(id), latest, text)
        } else {
            clock.guard()?;
            (
                None,
                None,
                String::from("Session closed. Saved tasks are still in /sessions."),
            )
        };
        // Nothing above can change the active chat on a failed selection.
        // The next turn has no carry-over from the old or the opened session.
        if self.memory.draft.is_some() {
            text.push_str("\n  Your earlier private patch is still in /tasks.");
        }
        text.push_str("\n  Fresh chat. No prompts or permissions restored. Saved project choices still apply.");
        self.setup.session = next;
        self.last = latest;
        self.reviewed_last = false;
        self.last_scan = None;
        self.last_folder = None;
        self.cursor = None;
        self.session_page.clear();
        self.permissions = 0;
        self.memory.clear();
        self.bar.forget();
        ui.answer(&text, Value::Null)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_row_is_a_scoped_reference_and_not_a_fresh_search() {
        let ids = vec!["1".repeat(32), "2".repeat(32)];
        for reject in ["new", "0", "01", "+1", "1 ", "3", "12", "1111", "2.0"] {
            assert!(select(&ids, reject).is_err(), "{reject}");
        }
        let second = select(&ids, "2").unwrap();
        assert_eq!(second, ids[1]);
        assert!(select(&[], "2").is_err());
        assert_eq!(select(&[], &second).unwrap(), second);
    }
}
