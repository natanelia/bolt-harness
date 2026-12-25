//! Bounded UTF-8 prompt editor. Only the visible draft is redrawn.
//! Normal command output stays in the terminal's native scrollback.
mod frame;
use super::terminal;
use frame::Frame;
use std::{
    io::{self, Write},
    sync::atomic::{AtomicBool, Ordering},
};
use unicode_segmentation::UnicodeSegmentation;

const CAP: usize = 4096;
const PASTE_END: &[u8] = b"\x1b[201~";

#[derive(Default)]
pub struct Editor {
    draft: String,
    cursor: usize,
    previous: String,
    escape: Vec<u8>,
    utf8: Vec<u8>,
    paste: Option<usize>,
    overflow: bool,
}

#[derive(Debug, PartialEq, Eq)]
pub enum Input {
    Submit(String),
    Clear,
    Exit,
}

fn safe(c: char) -> bool {
    !c.is_control()
        && !matches!(c,'\u{061c}'|'\u{200b}'..='\u{200f}'|'\u{2028}'..='\u{202e}'|'\u{2060}'..='\u{206f}'|'\u{feff}')
}
impl Editor {
    pub fn remember(&mut self, text: String) {
        self.previous = text;
    }
    pub fn restore(&mut self) {
        self.draft.clone_from(&self.previous);
        self.cursor = self.draft.len();
    }
    pub fn forget(&mut self) {
        *self = Self::default();
    }
    fn reset(&mut self) {
        self.draft.clear();
        self.cursor = 0;
        self.overflow = false;
        self.escape.clear();
        self.utf8.clear();
        self.paste = None;
    }
    fn insert(&mut self, c: char) {
        if self.overflow || self.draft.len() + c.len_utf8() > CAP {
            self.overflow = true;
            return;
        }
        self.draft.insert(self.cursor, c);
        self.cursor += c.len_utf8();
    }
    fn left(&self) -> usize {
        self.draft[..self.cursor]
            .grapheme_indices(true)
            .next_back()
            .map_or(0, |(i, _)| i)
    }
    fn right(&self) -> usize {
        self.cursor
            + self.draft[self.cursor..]
                .graphemes(true)
                .next()
                .map_or(0, str::len)
    }
    fn home(&mut self) {
        self.cursor = self.draft[..self.cursor].rfind('\n').map_or(0, |i| i + 1);
    }
    fn end(&mut self) {
        self.cursor += self.draft[self.cursor..].split('\n').next().unwrap().len();
    }
    fn delete(&mut self) {
        let next = self.right();
        self.draft.drain(self.cursor..next);
    }
    fn character(&mut self, b: u8) {
        if self.utf8.len() == 4 {
            self.utf8.clear();
        }
        self.utf8.push(b);
        match std::str::from_utf8(&self.utf8) {
            Ok(s) => {
                if let Some(c) = s.chars().next().filter(|&c| safe(c)) {
                    self.insert(c);
                }
                self.utf8.clear();
            }
            Err(e) if e.error_len().is_some() => self.utf8.clear(),
            Err(_) => {}
        }
    }
    fn key(&mut self, b: u8) -> Option<Input> {
        if b == 3 {
            self.reset();
            return Some(Input::Clear);
        }
        if let Some(matched) = self.paste {
            if b == PASTE_END[matched] {
                self.paste = (matched + 1 < PASTE_END.len()).then_some(matched + 1);
            } else {
                self.paste = Some(usize::from(b == 27));
                match b {
                    b'\r' | b'\n' => self.insert('\n'),
                    b'\t' => self.insert(' '),
                    32..=255 => self.character(b),
                    _ => {}
                }
            }
            return None;
        }
        if !self.escape.is_empty() {
            if self.escape.len() >= 20 {
                self.escape.clear();
                return None;
            }
            self.escape.push(b);
            if self.escape.len() == 2 && matches!(b, b'[' | b'O') {
                return None;
            }
            if self.escape.len() > 2 && !(0x40..=0x7e).contains(&b) {
                return None;
            }
            match &self.escape[1..] {
                b"[A" | b"OA" if self.draft.is_empty() => self.restore(),
                b"[A" | b"OA" => self.cursor = 0,
                b"[B" | b"OB" => self.cursor = self.draft.len(),
                b"[C" | b"OC" => self.cursor = self.right(),
                b"[D" | b"OD" => self.cursor = self.left(),
                b"[H" | b"OH" | b"[1~" => self.home(),
                b"[F" | b"OF" | b"[4~" => self.end(),
                b"[3~" => self.delete(),
                b"[200~" => self.paste = Some(0),
                b"\r" | b"\n" | b"[13;2u" => self.insert('\n'),
                _ => {}
            }
            self.escape.clear();
            return None;
        }
        match b {
            27 => self.escape.push(b),
            1 => self.home(),
            5 => self.end(),
            2 => self.cursor = self.left(),
            6 => self.cursor = self.right(),
            4 if self.draft.is_empty() => return Some(Input::Exit),
            4 => self.delete(),
            8 | 127 => {
                let prior = self.left();
                self.draft.drain(prior..self.cursor);
                self.cursor = prior;
            }
            21 => self.reset(),
            11 => self.draft.truncate(self.cursor),
            23 => {
                let end = self.cursor;
                let mut word = false;
                while self.cursor > 0 {
                    let start = self.left();
                    let space = self.draft[start..self.cursor].trim().is_empty();
                    if word && space {
                        break;
                    }
                    word |= !space;
                    self.cursor = start;
                }
                self.draft.drain(self.cursor..end);
            }
            b'\n' => self.insert('\n'),
            b'\r' if !self.overflow && self.utf8.is_empty() => {
                let line = std::mem::take(&mut self.draft);
                self.reset();
                return Some(Input::Submit(line));
            }
            32..=255 => self.character(b),
            _ => {}
        }
        None
    }

    pub fn prompt(&mut self, label: &str, plain: bool, cancel: &AtomicBool) -> io::Result<Input> {
        let mut stdout = io::stdout().lock();
        let raw = if plain {
            None
        } else {
            terminal::Mode::enter().ok()
        };
        let mut frame = Frame::default();
        let mut size = terminal::size();
        let mut buf = [0u8; 1024];
        if raw.is_none() {
            write!(stdout, "{label}> {}", self.draft)?;
        } else {
            write!(
                stdout,
                "\x1b[?2004h{}",
                self.render(label, size, &mut frame)
            )?;
        }
        stdout.flush()?;
        let mut dirty = false;
        let outcome = 'outer: loop {
            if cancel.load(Ordering::Acquire) {
                self.reset();
                break Input::Clear;
            }
            if !terminal::ready(80)? {
                let changed = terminal::size();
                if raw.is_some() && changed != size {
                    size = changed;
                    write!(stdout, "{}", self.render(label, size, &mut frame))?;
                    stdout.flush()?;
                }
                if self.escape.as_slice() == [27] {
                    self.escape.clear();
                }
                continue;
            }
            let n = terminal::read(&mut buf)?;
            if n == 0 {
                break Input::Exit;
            }
            if raw.is_some() {
                size = terminal::size();
                if !dirty && let Some(delta) = self.incremental(&buf[..n], size, &mut frame) {
                    stdout.write_all(delta)?;
                    stdout.flush()?;
                    continue;
                }
            }
            for &b in &buf[..n] {
                if raw.is_none() {
                    if b == b'\n' {
                        if self.overflow {
                            self.reset();
                            writeln!(stdout, "Input exceeded 4 KiB. Nothing submitted.")?;
                            break 'outer Input::Clear;
                        }
                        let value = std::mem::take(&mut self.draft);
                        self.reset();
                        break 'outer Input::Submit(value);
                    }
                    if b >= 32 {
                        self.character(b);
                    }
                } else if let Some(input) = self.key(b) {
                    break 'outer input;
                }
                dirty = true;
            }
            if raw.is_some() && dirty && self.paste.is_none() {
                write!(stdout, "{}", self.render(label, size, &mut frame))?;
                stdout.flush()?;
                dirty = false;
            }
        };
        if raw.is_some() {
            write!(stdout, "{}\x1b[?2004l", frame.erase())?;
            if let Input::Submit(line) = &outcome
                && line.starts_with('/')
                && crate::source::safe_text(line).is_ok()
            {
                writeln!(stdout, "{label} › {line}")?;
            }
            stdout.flush()?;
        }
        Ok(outcome)
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    fn send(e: &mut Editor, bytes: &[u8]) -> Option<Input> {
        bytes.iter().find_map(|&b| e.key(b))
    }
    #[test]
    fn movement_and_erase_are_grapheme_aware() {
        let mut e = Editor::default();
        send(&mut e, "A界e\u{301}".as_bytes());
        send(&mut e, b"\x7f\x1b[D!\x1b[C\x1b\rX");
        assert_eq!(send(&mut e, b"\r"), Some(Input::Submit("A!界\nX".into())));
    }
    #[test]
    fn bracketed_paste_cannot_submit_or_grow_without_bound() {
        let mut e = Editor::default();
        assert_eq!(send(&mut e, b"\x1b[200~/exit\r/find a\n\x1b[201~"), None);
        assert_eq!(e.draft, "/exit\n/find a\n");
        send(&mut e, &[b'x'; 8192]);
        assert_eq!(send(&mut e, b"\r"), None);
        assert!(e.draft.len() <= CAP);
        assert_eq!(send(&mut e, b"\x15ok\r"), Some(Input::Submit("ok".into())));
    }
}
