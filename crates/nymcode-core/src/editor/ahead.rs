//! In-flight typing is an unsent draft. Only cancellation can affect the
//! running task. The main prompt must see a fresh Enter to submit anything.
use super::{Editor, Input};
use std::fmt::Write as _;
use unicode_segmentation::UnicodeSegmentation;
use unicode_width::UnicodeWidthStr;

#[derive(Default)]
pub(crate) struct Ahead {
    editor: Editor,
    held: bool,
    pasted: bool,
    stop_progress: usize,
}

impl Ahead {
    pub(crate) fn read(&mut self, buf: &[u8]) -> bool {
        for &b in buf {
            if b == 3 {
                return true;
            }
            let e = &mut self.editor;
            if self.held {
                // Nothing after a buffered Enter can queue a command.
                if b == 21 {
                    *self = Self::default();
                } else {
                    const STOP: &[u8] = b"/stop\r";
                    if STOP.get(self.stop_progress) == Some(&b) {
                        self.stop_progress += 1;
                        if self.stop_progress == STOP.len() {
                            return true;
                        }
                    } else {
                        self.stop_progress = if b == b'\r' { 0 } else { usize::MAX };
                    }
                }
                continue;
            }
            if e.paste.is_none() && e.escape.is_empty() && b == b'\r' {
                if !self.pasted && e.draft.trim() == "/stop" {
                    *self = Self::default();
                    return true;
                }
                self.held = !e.draft.trim().is_empty();
                continue;
            }
            if matches!(e.key(b), Some(Input::Clear)) {
                return true;
            }
            self.pasted |= e.paste.is_some();
            if e.draft.is_empty() && e.paste.is_none() && b == 21 {
                self.pasted = false;
            }
        }
        false
    }

    pub(crate) fn visible(&self) -> bool {
        !self.editor.draft.is_empty()
    }

    pub(crate) fn render(&self, columns: usize) -> String {
        let editor = &self.editor;
        if editor.draft.is_empty() || columns < 8 {
            return String::new();
        }
        if editor.overflow {
            return if columns >= 30 {
                "  Draft too long · Ctrl+U"
            } else {
                "  Full"
            }
            .to_string();
        }
        let marker = if columns >= 30 {
            if self.held {
                "  Unsent › "
            } else {
                "  Next › "
            }
        } else {
            "› "
        };
        let width = columns.min(240).saturating_sub(2 + marker.width());
        let left = &editor.draft[..editor.cursor];
        let mut start = left.len();
        let mut cells = 0;
        for (i, g) in left.grapheme_indices(true).rev() {
            let w = g.width().max(usize::from(g == "\n"));
            if cells + w > width {
                break;
            }
            start = i;
            cells += w;
        }
        let mut result = marker.to_string();
        result.push_str(&left[start..].replace('\n', "↵"));
        let mut after = 0;
        for g in editor.draft[editor.cursor..].graphemes(true) {
            let glyph = if g == "\n" { "↵" } else { g };
            if cells + after + glyph.width() > width {
                break;
            }
            result.push_str(glyph);
            after += glyph.width();
        }
        if after > 0 {
            let _ = write!(result, "\x1b[{after}D");
        }
        result
    }
}

impl Editor {
    /// A running task cannot approve or enqueue a slash command. Keep the
    /// previous submitted request under /edit even when a draft supersedes it.
    pub(crate) fn adopt(&mut self, ahead: Ahead) -> Result<bool, &'static str> {
        let e = ahead.editor;
        if e.overflow || e.paste.is_some() || !e.utf8.is_empty() || !e.escape.is_empty() {
            return Err("Incomplete or oversized draft discarded. Nothing sent.");
        }
        let trimmed = e.draft.trim();
        if trimmed.is_empty() {
            return Ok(false);
        }
        if trimmed.starts_with('/') {
            return Err("Type commands at the prompt. Nothing sent.");
        }
        if crate::safe_text(&e.draft).is_err() {
            return Err("Sensitive or unsupported draft discarded. Nothing sent.");
        }
        self.reset();
        self.draft = e.draft;
        self.cursor = e.cursor;
        Ok(true)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn enter_holds_text_and_never_queues_a_command() {
        let mut a = Ahead::default();
        assert!(!a.read(b"fix tyop\x7f\x7fpo\r/permissions\rf\r"));
        assert!(a.render(80).contains("Unsent"));
        assert!(!a.read(b"ignored/stop\r"));
        assert!(a.read(b"/stop\r"));
        let mut e = Editor::default();
        e.remember("prior goal".into());
        assert!(e.adopt(a).unwrap());
        assert_eq!(e.draft, "fix typo");
        e.restore();
        assert_eq!(e.draft, "prior goal");
    }

    #[test]
    fn incomplete_text_slash_commands_and_pasted_stop_cannot_cross() {
        for text in [
            b" /exit\r".as_slice(),
            b"\x1b[200~/stop\r\x1b[201~\r",
            b"\x1b[200~partial",
            b"partial\xdf",
            b"partial\x1b[",
        ] {
            let mut a = Ahead::default();
            assert!(!a.read(text));
            assert!(Editor::default().adopt(a).is_err());
        }
        let mut a = Ahead::default();
        assert!(a.read(b"/stop\rnext request"));
        assert!(!Editor::default().adopt(a).unwrap());
        let mut a = Ahead::default();
        assert!(a.read(b"next\x03"));
        assert!(Editor::default().adopt(a).unwrap());
        let mut a = Ahead::default();
        assert!(!a.read(&[b'x'; 4097]));
        assert!(Editor::default().adopt(a).is_err());
    }

    #[test]
    fn bounded_line_and_incremental_utf8_survive_a_resize() {
        let mut a = Ahead::default();
        for b in "Read this next\n修复".as_bytes() {
            assert!(!a.read(&[*b]));
        }
        for columns in 0..150 {
            let v = a.render(columns);
            assert!(!v.contains('\n'));
            assert!(v.is_empty() || v.width() < columns);
        }
        assert!(!a.read(b"\x1b[D"));
        assert!(a.render(50).ends_with("\x1b[2D"));
        let mut e = Editor::default();
        assert!(e.adopt(a).unwrap());
        assert_eq!(&e.draft[e.cursor..], "复");
    }
}
