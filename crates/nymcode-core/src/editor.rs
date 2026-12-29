//! Bounded UTF-8 prompt editor. Only the visible draft is redrawn.
//! Normal command output stays in the terminal's native scrollback.
pub(crate) mod ahead;
pub mod completion;
mod composer;
mod frame;
mod status;
mod transcript;
use super::terminal;
use composer::Composer;
use frame::Frame;
pub use status::status_line;
use std::{
    io::{self, Write},
    sync::atomic::{AtomicBool, Ordering},
};
use unicode_segmentation::UnicodeSegmentation;

const CAP: usize = 4096;
const PASTE_END: &[u8] = b"\x1b[201~";

#[derive(Default)]
pub struct Editor {
    composer: Composer,
    names: Option<Box<completion::Menu>>,
    status: Vec<String>,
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
    /// Supply the display-only values for the next prompt. The ordering
    /// comes from the user. An empty list hides the status line.
    pub fn set_status(&mut self, cells: Vec<String>) {
        self.status = cells;
    }
    pub fn remember(&mut self, text: String) {
        self.previous = text;
    }
    pub fn restore(&mut self) {
        self.draft.clone_from(&self.previous);
        self.cursor = self.draft.len();
    }
    pub fn forget(&mut self) {
        let arguments = self.composer.arguments;
        *self = Self::interactive(self.composer.entries, self.composer.color);
        self.composer.arguments = arguments;
    }
    fn refilter(&mut self) {
        self.cancel_names();
        self.composer.selected = 0;
        self.composer.dismissed = false;
    }
    fn reset(&mut self) {
        self.refilter();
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
        self.refilter();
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
    // Match Ctrl+W. Skip whitespace, then cross a single non-space run.
    // Paths and identifiers stay together. Count bytes of whole graphemes.
    fn word_bytes<'a>(cells: impl Iterator<Item = &'a str>) -> usize {
        let mut bytes = 0;
        let mut word = false;
        for cell in cells {
            let space = cell.trim().is_empty();
            if word && space {
                break;
            }
            word |= !space;
            bytes += cell.len();
        }
        bytes
    }
    fn word_left(&self) -> usize {
        self.cursor - Self::word_bytes(self.draft[..self.cursor].graphemes(true).rev())
    }
    fn word_right(&self) -> usize {
        self.cursor + Self::word_bytes(self.draft[self.cursor..].graphemes(true))
    }
    fn home(&mut self) {
        self.cursor = self.draft[..self.cursor].rfind('\n').map_or(0, |i| i + 1);
    }
    fn end(&mut self) {
        self.cursor += self.draft[self.cursor..].split('\n').next().unwrap().len();
    }
    fn delete(&mut self) {
        self.refilter();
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
            let up = matches!(&self.escape[1..], b"[A" | b"OA");
            let down = matches!(&self.escape[1..], b"[B" | b"OB");
            if (up || down) && (self.navigate_names(down) || self.navigate(down)) {
                self.escape.clear();
                return None;
            }
            self.cancel_names();
            match &self.escape[1..] {
                b"[A" | b"OA" if self.draft.is_empty() => self.restore(),
                b"[A" | b"OA" => self.cursor = 0,
                b"[B" | b"OB" => self.cursor = self.draft.len(),
                b"[C" | b"OC" => self.cursor = self.right(),
                b"[D" | b"OD" => self.cursor = self.left(),
                // Alt/Ctrl+arrow, plus the Meta+b/f sequences sent by some terminals.
                b"[1;3D" | b"[1;5D" | b"b" => self.cursor = self.word_left(),
                b"[1;3C" | b"[1;5C" | b"f" => self.cursor = self.word_right(),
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
        if self.names.is_some() && b != 27 {
            if matches!(b, b'\t' | b'\r') {
                self.fill_name();
                return None;
            }
            self.cancel_names();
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
                self.refilter();
                let prior = self.left();
                self.draft.drain(prior..self.cursor);
                self.cursor = prior;
            }
            21 => self.reset(),
            11 => {
                self.refilter();
                self.draft.truncate(self.cursor);
            }
            23 => {
                self.refilter();
                let end = self.cursor;
                self.cursor = self.word_left();
                self.draft.drain(self.cursor..end);
            }
            b'\n' => self.insert('\n'),
            b'\t' => {
                self.complete(true);
            }
            b'\r' if self.complete(false) => {}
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
        self.prompt_with_names(label, plain, cancel, &mut |_| None)
    }

    pub fn prompt_with_names(
        &mut self,
        label: &str,
        plain: bool,
        cancel: &AtomicBool,
        request: &mut dyn FnMut(&str) -> Option<completion::Pending>,
    ) -> io::Result<Input> {
        self.prompt_with_notice(label, plain, cancel, request, || None)
    }

    /// Deliver a one-line notice while idle, preserving the active draft and selection.
    pub fn prompt_with_notice(
        &mut self,
        label: &str,
        plain: bool,
        cancel: &AtomicBool,
        request: &mut dyn FnMut(&str) -> Option<completion::Pending>,
        mut notice: impl FnMut() -> Option<String>,
    ) -> io::Result<Input> {
        let mut stdout = io::stdout().lock();
        let raw = if plain {
            None
        } else {
            terminal::Mode::enter().ok()
        };
        self.composer.compact = raw.is_none() || label == "discard";
        self.refilter();
        let mut frame = Frame::default();
        let mut size = terminal::size();
        self.composer.resize(size);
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
            let single_esc = self.escape.as_slice() == [27];
            if !self.input_ready(single_esc)? {
                let changed = terminal::size();
                let dismissed = single_esc && {
                    self.escape.clear();
                    self.dismiss_panel()
                };
                let ready = self.refresh_names();
                let message = if raw.is_some() {
                    notice().filter(|m| m.len() <= 256 && m.chars().all(safe))
                } else {
                    None
                };
                if let Some(text) = &message {
                    write!(stdout, "{}  {text}\r\n", frame.erase())?;
                    frame = Frame::default();
                }
                if raw.is_some() && (changed != size || dismissed || ready || message.is_some()) {
                    size = changed;
                    self.resize_with_names(size);
                    write!(stdout, "{}", self.render(label, size, &mut frame))?;
                    stdout.flush()?;
                }
                continue;
            }
            let n = terminal::read(&mut buf)?;
            if n == 0 {
                break Input::Exit;
            }
            if raw.is_some() {
                size = terminal::size();
                self.resize_with_names(size);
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
                } else if b == b'\t' && self.request_names(request) {
                    dirty = true;
                    continue;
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
        self.cancel_names();
        if raw.is_some() {
            write!(stdout, "{}\x1b[?2004l", frame.erase())?;
            if let Input::Submit(line) = &outcome
                && label != "discard"
                && (line.starts_with('/') || (self.composer.enabled() && !line.trim().is_empty()))
                && crate::safe_text(line).is_ok()
            {
                if self.composer.enabled() {
                    writeln!(stdout, "{}", self.composer.echo(line, size.0))?;
                } else {
                    writeln!(stdout, "{label} › {line}")?;
                }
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
    fn word_keys_cross_paths_unicode_and_whitespace_without_editing() {
        let keys: &[(&[u8], &[u8])] = &[
            (b"\x1b[1;3D", b"\x1b[1;3C"),
            (b"\x1b[1;5D", b"\x1b[1;5C"),
            (b"\x1bb", b"\x1bf"),
        ];
        let text = "src/a-b.rs  e\u{301}👍🏽\u{3000}界\n  ";
        let middle = text.find('e').unwrap();
        let last = text.find('界').unwrap();
        for &(left, right) in keys {
            let mut e = Editor::default();
            assert_eq!(send(&mut e, text.as_bytes()), None);
            for position in [last, middle, 0, 0] {
                assert_eq!(send(&mut e, left), None);
                assert_eq!(e.cursor, position);
            }
            for position in [
                "src/a-b.rs".len(),
                text.find('\u{3000}').unwrap(),
                text.find('\n').unwrap(),
                text.len(),
                text.len(),
            ] {
                assert_eq!(send(&mut e, right), None);
                assert_eq!(e.cursor, position);
            }
            assert_eq!(e.draft, text);
        }
    }
    #[test]
    fn split_word_sequence_and_ctrl_w_share_a_boundary() {
        let mut e = Editor::default();
        send(&mut e, "open   e\u{301}文  tail".as_bytes());
        let end = e.cursor;
        assert_eq!(send(&mut e, b"\x1b[1;"), None);
        assert_eq!(e.cursor, end);
        assert_eq!(send(&mut e, b"5D"), None);
        assert_eq!(&e.draft[e.cursor..], "tail");
        assert_eq!(send(&mut e, b"\x17"), None);
        assert_eq!(e.draft, "open   tail");
        assert_eq!(e.cursor, "open   ".len());
        assert_eq!(send(&mut e, b"\x1b[1;2D"), None);
        assert_eq!(e.cursor, "open   ".len());
    }
    #[test]
    fn pasted_word_keys_cannot_move_the_insertion_point() {
        let mut e = Editor::default();
        let bytes = b"one two\x1b[200~\x1b[1;5D\x1bb!\x1b[201~";
        assert_eq!(send(&mut e, bytes), None);
        assert!(e.draft.starts_with("one two"));
        assert!(e.draft.ends_with('!'));
        assert_eq!(e.cursor, e.draft.len());
        assert!(e.paste.is_none());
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
