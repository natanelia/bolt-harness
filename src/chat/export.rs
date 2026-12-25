//! A separate one-use input path for an inert, verified package. A model
//! reply, command submission or previous prompt cannot supply the response.
use super::*;
use crate::{policy::Right, store};
use serde_json::json;
use std::path::Path;

impl Session {
    pub(super) fn export_reviewed(
        &mut self,
        task: &str,
        path: &Path,
        clock: &Clock,
        ui: &mut Ui,
    ) -> Result<Status> {
        ui.bind(task);
        clock.guard()?;
        let (project, _) = source::root(&self.setup.scope.base)?;
        clock
            .limits
            .permit(Some(&project), &[Right::Read, Right::Export])?;
        let db = store::Store::open(self.state.as_deref(), Some(&project), false)?;
        let r = db.read(task)?;
        if r.scope.root != project
            || r.status != Status::Verified
            || r.limits.policy_id != clock.limits.policy_id
        {
            return Err(Problem::blocked(
                "Select a verified patch in this project under the current policy with /review TASK_ID.",
            ));
        }
        let result = store::review_export(&r, path, clock, |destination, seal| {
            let grade = r.grade(false)?;
            let impact = r
                .impact()?
                .ok_or_else(|| Problem::blocked("No private change to export."))?;
            let feedback = db.feedback(&r)?;
            ui.progress("behavior", json!(&grade), &crate::ui::witness(&grade))?;
            ui.diff(&r.patch)?;
            impact.show(ui)?;
            let reviewed = feedback
                .as_ref()
                .and_then(|row| row["action"].as_str())
                .unwrap_or("pending");
            let exact = destination
                .to_str()
                .ok_or_else(|| Problem::blocked("Choose a UTF-8 path."))?;
            if exact.chars().any(char::is_control) {
                return Err(Problem::blocked(
                    "Choose a destination without control characters.",
                ));
            }
            ui.progress("export", json!({}), &format!(
                "Verified patch · {}/{} passed · human review {reviewed}\n  Task         {task}\n  Revision     {}\n  Destination  {exact}\n  Package      {seal}\n  Files        patch, inverse, manifests and receipt · checkout untouched",
                grade.passed, grade.total, r.revision))?;
            ui.confirm_notice(clock)?;
            confirm(ui, clock, self.plain, &mut self.unfinished_confirmation)?;
            if db.feedback(&r)? != feedback || db.read(task)? != r {
                return Err(Problem::stale(
                    "The receipt or review changed during confirmation.",
                ));
            }
            clock
                .limits
                .permit(Some(&project), &[Right::Read, Right::Export])
        })?;
        ui.answer(
            &format!("Exported verified patch and inverse · checkout untouched\n  Seal      {}\n  Read back with bh verify-export {task} --dir DIR", result.seal),
            json!({"seal":result.seal,"host_changes":false}),
        )
    }
}

fn cancelled() -> Problem {
    Problem::new(Status::Cancelled, "Export cancelled. Nothing written.")
}

fn confirm(ui: &mut Ui, clock: &Clock, plain: bool, pending: &mut bool) -> Result<()> {
    let _exclusive = terminal::INPUT.lock().map_err(|_| cancelled())?;
    clock.guard()?;
    let _mode =
        terminal::Mode::enter().map_err(|e| Problem::io("Cannot start a fresh confirmation", e))?;
    // Mode entry flushes pending input. Issue a new challenge only after
    // the entire review has been delivered and the normal editor is gone.
    let id = store::id()?;
    let challenge = &id[..8];
    let prefix = if plain { "" } else { "\x1b[?2004h" };
    let answer = (|| {
        ui.event("confirm", json!({}), &format!(
            "{prefix}  Confirm     Type {challenge} and press Enter. Ctrl+C cancels. Pasting is disabled."
        ))?;
        ui.confirm_notice(clock)?;
        let mut line = Confirmation::new(challenge);
        loop {
            clock.guard()?;
            if !terminal::ready(50).map_err(|_| cancelled())? {
                continue;
            }
            let mut keys = [0; 32];
            let n = read_keys(&mut keys)?;
            if n == 0 {
                continue;
            }
            *pending = true;
            let rejected = line.rejected;
            if let Some(confirmed) = line.feed(&keys[..n]) {
                *pending = false;
                return if confirmed {
                    clock.guard()
                } else {
                    Err(cancelled())
                };
            }
            if !rejected && line.rejected {
                ui.event(
                    "invalid_confirmation",
                    json!({}),
                    "  Input rejected. Press Enter or Ctrl+C to return to chat.",
                )?;
            }
        }
    })();
    if !plain {
        ui.event("end_confirmation", json!({}), "\x1b[?2004l")?;
    }
    answer
}

#[cfg(unix)]
fn read_keys(bytes: &mut [u8; 32]) -> Result<usize> {
    match terminal::read(bytes) {
        Ok(n) if n != 0 => Ok(n),
        _ => Err(cancelled()),
    }
}

#[cfg(windows)]
fn read_keys(keys: &mut [u8; 32]) -> Result<usize> {
    use windows_sys::Win32::System::Console::*;
    let mut events = [INPUT_RECORD::default(); 32];
    let mut count = 0;
    // SAFETY: terminal readiness was signaled. The exclusive input lease
    // prevents a competing read. Only initialized key records are inspected.
    unsafe {
        let input = GetStdHandle(STD_INPUT_HANDLE);
        if ReadConsoleInputW(input, events.as_mut_ptr(), events.len() as u32, &mut count) == 0 {
            return Err(cancelled());
        }
        let mut n = 0;
        for event in &events[..count as usize] {
            if event.EventType as u32 == KEY_EVENT {
                let pressed = event.Event.KeyEvent;
                if pressed.bKeyDown == 0 || pressed.uChar.UnicodeChar == 0 {
                    continue;
                }
                keys[n] = if pressed.wRepeatCount == 1 {
                    u8::try_from(pressed.uChar.UnicodeChar).unwrap_or(0)
                } else {
                    0
                };
                n += 1;
            }
        }
        Ok(n)
    }
}

/// One physical line belongs to this confirmation, including the suffix
/// of a rejected paste. Never recover a valid prefix after any mismatch.
/// Keep only the unconsumed challenge and the six-byte paste delimiter.
struct Confirmation<'a> {
    next: &'a [u8],
    rejected: bool,
    paste: u32,
    tail: [u8; 6],
}

impl<'a> Confirmation<'a> {
    fn new(challenge: &'a str) -> Self {
        Self {
            next: challenge.as_bytes(),
            rejected: false,
            paste: 0,
            tail: [0; 6],
        }
    }

    fn feed(&mut self, keys: &[u8]) -> Option<bool> {
        self.rejected |= keys.len() > 1;
        for &key in keys {
            self.tail.rotate_left(1);
            self.tail[5] = key;
            match &self.tail {
                b"\x1b[200~" => self.paste = self.paste.saturating_add(1),
                b"\x1b[201~" => self.paste = self.paste.saturating_sub(1),
                _ => (),
            }
            if self.paste > 0 {
                continue;
            }
            match key {
                b'\r' | b'\n' => return Some(!self.rejected && self.next.is_empty()),
                3 => return Some(false),
                _ if !self.rejected && self.next.first() == Some(&key) => {
                    self.next = &self.next[1..]
                }
                _ => self.rejected = true,
            }
        }
        None
    }
}

#[cfg(test)]
mod tests {
    use super::Confirmation;

    #[test]
    fn only_the_full_sequence_of_single_keys_can_confirm() {
        let input = b"ab123456\r";
        for cut in 0..(1u16 << (input.len() - 1)) {
            let mut line = Confirmation::new("ab123456");
            let mut start = 0;
            let mut result = None;
            for i in 0..input.len() {
                if cut & (1 << i) == 0 {
                    assert!(result.is_none());
                    result = line.feed(&input[start..=i]);
                    start = i + 1;
                }
            }
            assert_eq!(result, Some(cut == 0));
        }
        let mut line = Confirmation::new("ab123456");
        assert_eq!(line.feed(b"x"), None);
        assert_eq!(line.feed(b"ab123456"), None);
        assert_eq!(line.feed(b"\r"), Some(false));
        assert_eq!(Confirmation::new("ab123456").feed(b"\x03"), Some(false));
    }

    #[test]
    fn a_split_or_nested_paste_cannot_submit_a_second_command() {
        let paste =
            b"\x1b[200~ab123456\r\n\x1b[200~/fix first\r\x1b[201~\r/ask second\x03\x1b[201~";
        for split in 0..=paste.len() {
            let mut line = Confirmation::new("ab123456");
            assert_eq!(line.feed(&paste[..split]), None);
            assert_eq!(line.feed(&paste[split..]), None);
            assert_eq!(line.feed(b"\n"), Some(false));
        }
    }
}
