//! A new physical line, fresh after the preview. Never interpret a goal,
//! previous authorization or pasted command as a confirmation.
use super::*;
use crate::store;
use serde_json::json;

/// A slash command constrains the local choice. It is not permission to
/// open files. The second review binds every approved byte and operation.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Mode {
    Choose,
    Ask,
    Fix,
}

impl Mode {
    pub(super) fn options(self) -> &'static str {
        match self {
            Self::Choose => {
                "  1  Ask a question · read only\n  2  Make a change  · private copy only"
            }
            Self::Ask => "  1  Ask a question · read only",
            Self::Fix => "  2  Make a change  · private copy only",
        }
    }
}

enum Gate {
    Preview(Mode),
    Request(&'static str),
}

pub(super) fn prompt(
    ui: &mut Ui,
    clock: &Clock,
    plain: bool,
    pending: &mut bool,
    purpose: &'static str,
) -> Result<u64> {
    collect(ui, clock, plain, pending, Gate::Request(purpose)).map(|(_, ms)| ms)
}

/// Choose the kind of local preview. This alone permits no provider call,
/// project execution, stored task or edit.
pub(super) fn choose(
    ui: &mut Ui,
    clock: &Clock,
    plain: bool,
    pending: &mut bool,
    mode: Mode,
) -> Result<bool> {
    collect(ui, clock, plain, pending, Gate::Preview(mode)).map(|(edit, _)| edit)
}

fn collect(
    ui: &mut Ui,
    clock: &Clock,
    plain: bool,
    pending: &mut bool,
    gate: Gate,
) -> Result<(bool, u64)> {
    let purpose = match gate {
        Gate::Preview(_) => "Local preview",
        Gate::Request(purpose) => purpose,
    };
    let cancelled = || {
        Problem::new(
            Status::Cancelled,
            format!("{purpose} cancelled. Nothing written."),
        )
    };
    let _exclusive = terminal::INPUT.lock().map_err(|_| cancelled())?;
    clock.guard()?;
    let _mode =
        terminal::Mode::enter().map_err(|e| Problem::io("Cannot start a fresh confirmation", e))?;
    // Mode entry flushes pending input. Issue a new challenge only after
    // the entire review has been delivered and the normal editor is gone.
    let id;
    let challenge = match gate {
        Gate::Preview(Mode::Fix) => "2",
        Gate::Preview(_) => "1",
        Gate::Request(_) => {
            id = store::id()?;
            &id[..8]
        }
    };
    let choice = matches!(gate, Gate::Preview(Mode::Choose));
    let prefix = if plain { "" } else { "\x1b[?2004h" };
    let answer = (|| {
        let instruction = if choice {
            "Choose 1 or 2 and press Enter.".to_owned()
        } else {
            format!("Type {challenge} and press Enter.")
        };
        let prompt = if ui.inline() {
            format!(
                "{prefix}\n  {}  {}\n     {}",
                ui.style("›", "1;38;5;75"),
                ui.style(&instruction, "1"),
                ui.style("Ctrl+C cancels. Pasting is disabled.", "2")
            )
        } else {
            format!("{prefix}  Confirm     {instruction} Ctrl+C cancels. Pasting is disabled.")
        };
        ui.event("confirm", json!({}), &prompt)?;
        ui.confirm_notice(clock)?;
        let delivered = clock.elapsed();
        let mut line = Confirmation::new(challenge);
        // Only the first, local choice has a second valid answer. Both
        // alternatives consume the same raw keystrokes and paste delimiters.
        let mut second = choice.then(|| Confirmation::new("2"));
        loop {
            clock.guard()?;
            if !terminal::ready(50).map_err(|_| cancelled())? {
                continue;
            }
            let mut keys = [0; 32];
            let n = read_keys(&mut keys).ok_or_else(cancelled)?;
            if n == 0 {
                continue;
            }
            *pending = true;
            let rejected = line.rejected && second.as_ref().is_none_or(|p| p.rejected);
            let edit = second.as_mut().and_then(|p| p.feed(&keys[..n])) == Some(true);
            if let Some(confirmed) = line.feed(&keys[..n]) {
                *pending = false;
                return if confirmed || edit {
                    clock.guard()?;
                    Ok((
                        edit || matches!(gate, Gate::Preview(Mode::Fix)),
                        clock.elapsed().saturating_sub(delivered) / 1_000,
                    ))
                } else {
                    Err(cancelled())
                };
            }
            if !line.rejected || second.as_ref().is_some_and(|p| !p.rejected) {
                ui.confirmation_tick()?;
            } else if !rejected {
                ui.event(
                    "invalid_confirmation",
                    json!({}),
                    if plain {
                        "  Input rejected. Press Enter or Ctrl+C to return to chat."
                    } else {
                        "\r\x1b[K  Input rejected. Press Enter or Ctrl+C to return to chat."
                    },
                )?;
            }
        }
    })();
    if !plain {
        ui.event("end_confirmation", json!({}), "\r\x1b[K\x1b[?2004l")?;
    }
    answer
}

#[cfg(unix)]
fn read_keys(bytes: &mut [u8; 32]) -> Option<usize> {
    match terminal::read(bytes) {
        Ok(n) if n != 0 => Some(n),
        _ => None,
    }
}

#[cfg(windows)]
fn read_keys(keys: &mut [u8; 32]) -> Option<usize> {
    use windows_sys::Win32::System::Console::*;
    let mut events = [INPUT_RECORD::default(); 32];
    let mut count = 0;
    // SAFETY: terminal readiness was signaled. The exclusive input lease
    // prevents a competing read. Only initialized key records are inspected.
    unsafe {
        let input = GetStdHandle(STD_INPUT_HANDLE);
        if ReadConsoleInputW(input, events.as_mut_ptr(), events.len() as u32, &mut count) == 0 {
            return None;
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
        Some(n)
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
