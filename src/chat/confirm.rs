//! A new physical line, fresh after the preview. Never interpret a goal,
//! previous authorization or pasted command as a confirmation.
use super::*;
use crate::store;
use serde_json::json;

/// Explicit slash commands may narrow a request. Ordinary chat needs no mode picker.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Mode {
    Chat,
    Ask,
    Fix,
}

enum Gate<'a> {
    Project(&'a mut u8, bool),
    Preview,
    Request(&'static str),
}

pub(super) fn prompt(
    ui: &mut Ui,
    clock: &Clock,
    plain: bool,
    pending: &mut bool,
    purpose: &'static str,
) -> Result<u64> {
    collect(ui, clock, plain, pending, Gate::Request(purpose))
}

/// Permission to inspect the local files only. The next review is still
/// required for model access, private changes or execution.
pub(super) fn preview(ui: &mut Ui, clock: &Clock, plain: bool, pending: &mut bool) -> Result<()> {
    collect(ui, clock, plain, pending, Gate::Preview).map(|_| ())
}

pub(super) fn project(
    ui: &mut Ui,
    clock: &Clock,
    plain: bool,
    pending: &mut bool,
    force: bool,
) -> Result<u8> {
    let mut remember = 0;
    collect(
        ui,
        clock,
        plain,
        pending,
        Gate::Project(&mut remember, force),
    )?;
    Ok(remember)
}

fn collect(
    ui: &mut Ui,
    clock: &Clock,
    plain: bool,
    pending: &mut bool,
    mut gate: Gate<'_>,
) -> Result<u64> {
    let purpose = match &gate {
        Gate::Project(..) => "Project access",
        Gate::Preview => "Local preview",
        Gate::Request(purpose) => *purpose,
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
    let challenge = match &gate {
        Gate::Project(..) | Gate::Preview => "y",
        Gate::Request(_) => {
            id = store::id()?;
            &id[..8]
        }
    };
    let prefix = if plain { "" } else { "\x1b[?2004h" };
    let answer = (|| {
        let instruction = format!("Type {challenge} and press Enter.");
        let prompt = if let Gate::Project(_, force) = &gate {
            format!(
                "{prefix}\n  [r] Keep this project read-only    {}    [f] Full access\n  {}    {}   {}",
                ui.style("[y] Trust project", "1;38;5;75"),
                if *force {
                    String::new()
                } else {
                    ui.style("[o] Read only for this request", "1")
                },
                "[n] Cancel",
                ui.style("then Enter", "2")
            )
        } else if ui.inline() {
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
            if let Gate::Project(remember, _) = &mut gate
                && !line.rejected
                && n == 1
                && line.next == b"y"
            {
                match keys[0].to_ascii_lowercase() {
                    choice @ (b'o' | b'y' | b'f' | b'r') => {
                        **remember = choice;
                        keys[0] = b'y';
                    }
                    // A decline can never become approval, even with a suffix.
                    b'n' => line.rejected = true,
                    _ => (),
                }
            }
            let rejected = line.rejected;
            if let Some(confirmed) = line.feed(&keys[..n]) {
                *pending = false;
                return if confirmed {
                    clock.guard()?;
                    Ok(clock.elapsed().saturating_sub(delivered) / 1_000)
                } else {
                    Err(cancelled())
                };
            }
            if !line.rejected {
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
