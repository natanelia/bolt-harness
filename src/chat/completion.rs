//! An explicit Tab may inspect one directory. The worker never sees the
//! rest of the message or an editor handle. Its final answer is text only.
use super::{Clock, Session, Setup};
use crate::{sandbox, source::across, store::trust::Access};
use nymcode_core::editor::completion::{Answer, Choices, Pending};
use std::{
    path::Path,
    sync::{Arc, Weak, atomic::AtomicBool},
    thread,
};

const UNAVAILABLE: &str = "Names unavailable · check /permissions";
const MISSED: &str = "No matching names";

struct Reference {
    start: usize,
    directory: String,
    prefix: String,
    quote: bool,
}

impl Reference {
    fn parse(draft: &str) -> Option<Self> {
        // Only first-line references are recognized by sandbox_opening.
        // No completion of commands, account names, urls or literal searches.
        if draft.contains(['\n', '\r']) {
            return None;
        }
        let start = draft.rfind('@')?;
        let before = &draft[..start];
        if !before.is_empty() && !before.as_bytes().last()?.is_ascii_whitespace() {
            return None;
        }
        if draft.trim_start().starts_with('/') && before.trim() != "/view" {
            return None;
        }
        let raw = &draft[start + 1..];
        let quote = raw.starts_with('"');
        let raw = raw.strip_prefix('"').unwrap_or(raw);
        if raw.is_empty() {
            return Some(Self {
                start,
                directory: "./".into(),
                prefix: String::new(),
                quote,
            });
        }
        let drive = cfg!(windows)
            && raw.as_bytes().first().is_some_and(u8::is_ascii_alphabetic)
            && raw.as_bytes().get(1..3) == Some(b":/");
        if !(raw.starts_with("./")
            || raw.starts_with("../")
            || raw.starts_with("~/")
            || raw.starts_with('/')
            || drive)
            || raw.contains("//")
            || !raw[if drive { 2 } else { 0 }..].chars().all(|c| {
                c.is_alphanumeric() || matches!(c, '_' | '-' | '.' | '/' | '~') || quote && c == ' '
            })
        {
            return None;
        }
        let split = raw.rfind('/')? + 1;
        let (directory, prefix) = raw.split_at(split);
        if prefix.len() > 255 {
            return None;
        }
        Some(Self {
            start,
            directory: directory.into(),
            prefix: prefix.into(),
            quote,
        })
    }

    fn fill(&self, name: &str) -> String {
        let folder = &self.directory;
        if self.quote || name.contains(' ') {
            // Leave the quote open for a directory. Another Tab can descend
            // and selecting a file supplies the closing delimiter.
            let end = if name.ends_with('/') { "" } else { "\"" };
            format!("@\"{folder}{name}{end}")
        } else {
            format!("@{folder}{name}")
        }
    }

    fn load(self, setup: &Setup, state: Option<&Path>, grant: &[u8], clock: &Clock) -> Answer {
        clock.admit_controller(false).map_err(|_| UNAVAILABLE)?;
        sandbox::allowed(clock).map_err(|_| UNAVAILABLE)?;
        let access = Access::inspect(setup, state, clock).map_err(|_| UNAVAILABLE)?;
        if access.token() != Some(grant) {
            return Err(UNAVAILABLE);
        }
        sandbox::check(&access, clock).map_err(|_| UNAVAILABLE)?;
        let path = across::resolve(&access.project, access.private_state(), &self.directory)
            .map_err(|_| UNAVAILABLE)?;
        let (names, more) = across::suggestions(&path, access.private_state(), &self.prefix, clock)
            .map_err(|_| UNAVAILABLE)?;
        sandbox::check(&access, clock).map_err(|_| UNAVAILABLE)?;
        if names.is_empty() {
            return Err(MISSED);
        }
        let items = names
            .into_iter()
            .map(|name| {
                let replacement = self.fill(&name);
                (name, replacement)
            })
            .collect();
        Ok(Choices {
            start: self.start,
            items,
            more,
        })
    }
}

#[derive(Default)]
pub(super) struct Picker {
    // No queue or idle thread. An unresponsive filesystem can occupy
    // at most one slot, including after cancellation or a project change.
    active: Weak<AtomicBool>,
}

impl Picker {
    pub(super) fn request(&mut self, session: &Session, draft: &str) -> Option<Pending> {
        let target = Reference::parse(draft)?;
        if session.permissions != b's' || !session.offer_preview("") {
            return None;
        }
        let grant = session.memory.grant()?.to_owned();
        if self.active.strong_count() != 0 {
            return Some(Pending::unavailable("Lookup busy · Tab to retry"));
        }
        let (pending, cancel, reply) = Pending::channel();
        let setup = session.setup.clone();
        let state = session.state.clone();
        let mut limits = session.limits.clone();
        limits.seconds = Some(limits.seconds.unwrap_or(2).min(2));
        // The editor owns a strong reference until it consumes the reply
        // or cancels. The worker holds one only for the filesystem read.
        self.active = Arc::downgrade(&cancel);
        let clock = Clock::new(limits, cancel);
        let _ = thread::Builder::new()
            .name("nymcode-names".into())
            .spawn(move || {
                let answer = target.load(&setup, state.as_deref(), &grant, &clock);
                // Release the slot before the next Tab can see this answer.
                // A finished lookup may still have a thread exiting.
                drop(clock);
                let _ = reply.try_send(answer);
            });
        Some(pending)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::chat::sandbox_references;

    #[test]
    fn tail_only_preserves_the_first_line_reference_grammar() {
        for input in [
            "email@host",
            "@org/name",
            "@tag",
            "look @./rate.py:1",
            "@./tax now",
            "@./",
            "see @../",
            "see @\"../Billing Kit/ra",
            "/view @../Ca",
            "inspect @~/src/",
            "read @/opt/work/",
            "look @",
            "界 @../",
        ] {
            let Some(tail) = Reference::parse(input) else {
                assert!(matches!(
                    input,
                    "email@host" | "@org/name" | "@tag" | "look @./rate.py:1" | "@./tax now"
                ));
                continue;
            };
            let filled = format!("{}{}", &input[..tail.start], tail.fill("rate card.py"));
            let refs = sandbox_references(&filled).unwrap();
            assert_eq!(refs.len(), 1);
            assert_eq!(refs[0].path, format!("{}rate card.py", tail.directory));
        }
    }

    #[test]
    fn plain_text_commands_extra_lines_and_already_closed_paths_never_start_lookups() {
        for input in [
            "email@../",
            "ask @user",
            "plain ../path",
            "/login @../",
            "/find @../x",
            "/export @../",
            "@../rate.py:2",
            "first\n@../",
            "@\"../foo bar.py\"",
            "@@./",
            "@//host/dir",
            "@../rate\tis",
        ] {
            assert!(Reference::parse(input).is_none(), "{input}");
        }
    }

    #[test]
    fn selecting_a_directory_with_spaces_leaves_room_for_a_second_choice() {
        let input = "Compare @./base.py and @../Bi";
        let tail = Reference::parse(input).unwrap();
        let directory = format!("{}{}", &input[..tail.start], tail.fill("Billing Kit/"));
        assert_eq!(directory, "Compare @./base.py and @\"../Billing Kit/");
        let next = Reference::parse(&directory).unwrap();
        let message = format!("{}{}:4", &directory[..next.start], next.fill("rate.py"));
        let selected = sandbox_references(&message).unwrap();
        assert_eq!(selected.len(), 2);
        assert_eq!(selected[1].path, "../Billing Kit/rate.py");
        assert_eq!(selected[1].start, 4);
    }
}
