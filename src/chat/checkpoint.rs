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
        // Delivery is the last fallible step. A disconnected terminal can
        // leave a newly created, empty checkpoint, but must never detach
        // this chat or invalidate its draft and permissions.
        if self.memory.draft.is_some() {
            text.push_str("\n  Your earlier private patch is still in /tasks.");
        }
        text.push_str("\n  Fresh chat. No prompts or permissions restored. Saved project choices still apply.");
        let status = ui.answer(&text, Value::Null)?;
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
        Ok(status)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_lost_confirmation_never_switches_the_active_chat() {
        use crate::{Selection, Setup, provider::Route, runtime::Limits};
        use std::sync::{Arc, atomic::AtomicBool, mpsc::sync_channel};
        let root = tempfile::tempdir().unwrap();
        let project = root.path().join("project");
        std::fs::create_dir(&project).unwrap();
        let mut setup = Setup::empty(
            Selection {
                base: project,
                ..Selection::default()
            },
            Route::ChatGpt,
        );
        let old = "1".repeat(32);
        let last = "2".repeat(32);
        setup.session = Some(old.clone());
        let mut limits = Limits::new(30, 1024);
        limits.bare = true;
        let clock = Clock::new(limits.clone(), Arc::new(AtomicBool::new(false)));
        let mut chat = Session::new(setup, Some(root.path().join("state")), limits, true);
        chat.last = Some(last.clone());
        chat.reviewed_last = true;
        chat.permissions = b's';
        chat.session_page = vec![old.clone()];
        chat.memory.cache = Some("prefix".to_owned());

        let (events, reader) = sync_channel(1);
        drop(reader);
        let mut ui = Ui::connected(events, sync_channel(1).1, sync_channel(1).0);
        for request in [None, Some("new".to_owned())] {
            let problem = chat.checkpoint(request, &clock, &mut ui).unwrap_err();
            assert!(
                problem.reason.contains("disconnected"),
                "{}",
                problem.reason
            );
            assert_eq!(chat.setup.session.as_ref(), Some(&old));
            assert_eq!(chat.last.as_ref(), Some(&last));
            assert!(chat.reviewed_last);
            assert_eq!(chat.permissions, b's');
            assert_eq!(chat.session_page, std::slice::from_ref(&old));
            assert_eq!(chat.memory.cache.as_deref(), Some("prefix"));
        }
    }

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
