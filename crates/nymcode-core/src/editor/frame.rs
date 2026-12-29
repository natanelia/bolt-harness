//! Only the visible rows of the draft are retained. No alternate screen,
//! scrollback rewrite or project lookup is needed for editor updates.
use super::{CAP, Editor, composer::Panel};
use std::fmt::Write as _;
use unicode_segmentation::UnicodeSegmentation;
use unicode_width::UnicodeWidthStr;

const ROWS: usize = 6;

#[derive(Default)]
pub(super) struct Frame {
    lines: [String; ROWS],
    rows: usize,
    caret: usize,
    column: usize,
    indent: usize,
    size: (usize, usize),
    overflow: bool,
    rails: bool,
    panel: Panel,
    names: bool,
}

impl Frame {
    pub(super) fn erase(&self) -> String {
        let mut s = String::new();
        if self.rows != 0 {
            s.push('\r');
            let up = self.caret + usize::from(self.rails);
            if up > 0 {
                let _ = write!(s, "\x1b[{up}A");
            }
            s.push_str("\x1b[J");
        }
        s
    }

    fn position(&mut self, row: usize, column: usize, out: &mut String) {
        if row != self.caret {
            let code = if row < self.caret { 'A' } else { 'B' };
            let _ = write!(out, "\x1b[{}{code}", row.abs_diff(self.caret));
            self.caret = row;
        }
        if column != self.column {
            out.push('\r');
            if column > 0 {
                let _ = write!(out, "\x1b[{column}C");
            }
            self.column = column;
        }
    }

    fn draw(
        &mut self,
        size: (usize, usize),
        prefix: &str,
        lines: &[&str],
        caret: (usize, usize),
        editor: &Editor,
    ) -> String {
        let composer = editor.composer;
        let rails = composer.enabled() && size.0 >= 22 && size.1 >= 6;
        let width = size.0.min(113);
        let tools = rails && size.1 >= 10;
        let overflow = editor.overflow;
        let panel = if rails {
            composer.panel(&editor.draft)
        } else {
            Panel::Idle
        };
        let indent = prefix.width();
        let full = self.size != size
            || self.rails != rails
            || self.rows != lines.len()
            || self.overflow
            || overflow;
        let mut out = if full { self.erase() } else { String::new() };
        let mut repaint_panel = full || self.panel != panel || self.names || editor.names.is_some();
        if full && rails {
            composer.rule(&mut out, width, true);
            out.push_str("\r\n");
        }
        for (row, &line) in lines.iter().enumerate() {
            if !full && self.lines[row] == line {
                continue;
            }
            if full {
                if row > 0 {
                    out.push_str("\r\n");
                }
            } else {
                // A non-ASCII edit can change the width of an earlier
                // grapheme. Repaint this row from its own prefix.
                self.position(row, 0, &mut out);
            }
            repaint_panel |= panel != Panel::Idle;
            if rails {
                composer.prefix(&mut out, prefix, false);
            } else if row == 0 {
                composer.prefix(&mut out, prefix, true);
            } else if indent >= 2 {
                for _ in 2..indent {
                    out.push(' ');
                }
                composer.prefix(&mut out, "│ ", false);
            }
            let ghost = rails && editor.draft.is_empty() && composer.color && !overflow;
            if ghost {
                composer.prefix(
                    &mut out,
                    if width >= 48 {
                        "Ask NymCode to build, fix, or explain…"
                    } else {
                        "Ask NymCode…"
                    },
                    false,
                );
            } else {
                out.push_str(line);
            }
            if !full {
                out.push_str("\x1b[K");
            }
            if rails {
                composer.close_row(&mut out, width);
            }
            self.lines[row].clear();
            self.lines[row].push_str(line);
            self.caret = row;
            self.column = if !rails && !ghost && line.is_ascii() {
                indent + line.len()
            } else {
                usize::MAX
            };
        }
        if overflow {
            out.push_str(if size.0 >= 30 {
                "\r\n4 KiB limit · Ctrl+U to clear"
            } else if size.0 >= 15 {
                "\r\n4 KiB · Ctrl+U"
            } else {
                "\r\n4 KiB"
            });
            self.caret += 1;
        }
        let rows = lines.len() + usize::from(overflow);
        if rails && repaint_panel {
            if !full {
                self.position(rows - 1, 0, &mut out);
            }
            out.push_str("\r\n");
            if !full {
                out.push_str("\x1b[J");
            }
            if tools {
                composer.toolbar(&mut out, width);
                out.push_str("\r\n");
            }
            composer.rule(&mut out, width, false);
            out.push_str("\r\n");
            let start = out.len();
            let available = size.1.saturating_sub(rows + 3 + usize::from(tools));
            let extra = if let Some(menu) = &editor.names {
                menu.render(&mut out, width, available, composer.color)
            } else {
                composer.footer(&mut out, &editor.draft, width, available, &editor.status)
            };
            if extra == 0 {
                out.truncate(start - 2);
            }
            self.caret = rows + extra + usize::from(tools);
            self.column = usize::MAX;
        }
        self.panel = panel;
        self.names = editor.names.is_some();
        self.rails = rails;
        self.size = size;
        self.indent = indent;
        self.overflow = overflow;
        self.rows = rows;
        // After a complete redraw explicitly anchor the cursor. An SSH
        // terminal may calculate cell width differently for emoji.
        if full {
            self.column = usize::MAX;
        }
        self.position(caret.0, indent + caret.1, &mut out);
        out
    }
}

impl Editor {
    /// An incremental update is legal only when row boundaries, terminal
    /// geometry and the active key decoder are unchanged. Controls are never
    /// echoed. Movement returns a fixed terminal instruction.
    pub(super) fn incremental<'a>(
        &mut self,
        input: &'a [u8],
        size: (usize, usize),
        frame: &mut Frame,
    ) -> Option<&'a [u8]> {
        if frame.rows == 0
            || frame.size != size
            || frame.names
            || self.names.is_some()
            || (self.composer.enabled()
                && (self.draft.is_empty()
                    || self.composer.dismissed
                    || (matches!(input, b"\x08" | b"\x7f")
                        && self.draft.len() <= 42
                        && self.draft.starts_with(['/', '?']))
                    || frame.panel != Panel::Idle))
            || frame.overflow
            || self.overflow
            || self.paste.is_some()
            || !self.escape.is_empty()
            || !self.utf8.is_empty()
            || frame.column >= size.0
        {
            return None;
        }
        let at_end = self.cursor == self.draft.len() && frame.caret + 1 == frame.rows;
        let line = &mut frame.lines[frame.caret];
        if at_end
            && self.cursor + input.len() <= CAP
            && frame.column + input.len()
                < if frame.rails {
                    size.0.min(113) - 3
                } else {
                    size.0
                }
            && self.draft.as_bytes().last().is_none_or(u8::is_ascii)
            && input.iter().all(|b| (32..=126).contains(b))
        {
            let text = std::str::from_utf8(input).expect("only printable ASCII");
            self.draft.push_str(text);
            self.cursor += text.len();
            line.push_str(text);
            frame.column += text.len();
            return Some(input);
        }
        if !line.is_ascii() {
            return None;
        }
        let offset = frame.column.checked_sub(frame.indent)?;
        match input {
            b"\x02" | b"\x1b[D" | b"\x1bOD" if offset > 0 => {
                self.cursor -= 1;
                frame.column -= 1;
                Some(b"\x1b[D")
            }
            b"\x06" | b"\x1b[C" | b"\x1bOC"
                if offset + 1 < line.len()
                    || (offset < line.len() && self.cursor + 1 == self.draft.len()) =>
            {
                self.cursor += 1;
                frame.column += 1;
                Some(b"\x1b[C")
            }
            // Leaving one cell visible guarantees the row cannot disappear.
            b"\x08" | b"\x7f" if at_end && offset == line.len() && offset > 1 => {
                self.draft.pop();
                line.pop();
                self.cursor -= 1;
                frame.column -= 1;
                if frame.rails {
                    Some(b"\x1b[D \x1b[D")
                } else {
                    Some(b"\x1b[D\x1b[K")
                }
            }
            _ => None,
        }
    }

    pub(super) fn render(&self, label: &str, size: (usize, usize), old: &mut Frame) -> String {
        let enabled = self.composer.enabled();
        let rails = enabled && size.0 >= 22 && size.1 >= 6;
        let label_prefix;
        let prefix = if size.0 < 4 {
            ""
        } else if rails {
            "│  "
        } else if enabled {
            "› "
        } else {
            label_prefix = format!("{label} › ");
            &label_prefix
        };
        let columns = if rails {
            size.0.min(113) - 7
        } else {
            size.0.saturating_sub(prefix.width() + 1).clamp(1, CAP)
        };
        let visible = size
            .1
            .saturating_sub(if rails {
                5 + usize::from(size.1 >= 10)
            } else {
                3
            })
            .clamp(1, ROWS);
        let mut lines = Vec::with_capacity(visible);
        let mut start = 0;
        let mut width = 0;
        let mut caret = None;
        for (i, g) in self.draft.grapheme_indices(true) {
            let cells = g.width();
            if width > 0 && width + cells > columns {
                lines.push(&self.draft[start..i]);
                if lines.len() == visible {
                    if caret.is_some() {
                        break;
                    }
                    lines.remove(0);
                }
                start = i;
                width = 0;
            }
            if (i..i + g.len()).contains(&self.cursor) {
                caret = Some((lines.len(), width));
            }
            if g == "\n" {
                lines.push(&self.draft[start..i]);
                if lines.len() == visible {
                    if caret.is_some() {
                        break;
                    }
                    lines.remove(0);
                }
                start = i + 1;
                width = 0;
            } else {
                width += cells;
            }
        }
        if lines.len() < visible {
            if self.cursor == self.draft.len() {
                caret = Some((lines.len(), width));
            }
            lines.push(&self.draft[start..]);
        }
        old.draw(size, prefix, &lines, caret.unwrap_or_default(), self)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn send(editor: &mut Editor, frame: &mut Frame, bytes: &[u8], size: (usize, usize)) -> String {
        if let Some(output) = editor.incremental(bytes, size, frame) {
            return std::str::from_utf8(output).unwrap().to_owned();
        }
        for &b in bytes {
            assert!(editor.key(b).is_none());
        }
        if editor.paste.is_some() {
            String::new()
        } else {
            editor.render("ask", size, frame)
        }
    }

    #[test]
    fn append_and_move_do_only_the_requested_terminal_work() {
        let mut editor = Editor::default();
        let mut frame = Frame::default();
        let size = (40, 10);
        assert_eq!(editor.render("ask", size, &mut frame), "ask › \r\x1b[6C");
        assert_eq!(send(&mut editor, &mut frame, b"abc", size), "abc");
        assert_eq!(send(&mut editor, &mut frame, b"d", size), "d");
        assert_eq!(send(&mut editor, &mut frame, b"\x1b[D", size), "\x1b[D");
        let inserted = send(&mut editor, &mut frame, b"X", size);
        assert!(inserted.contains("abcXd") && !inserted.contains("\x1b[J"));
        let changed = send(&mut editor, &mut frame, b"\x05\nanother", size);
        assert!(changed.contains("another"));
        let clipped = send(&mut editor, &mut frame, b"\x7f", size);
        assert_eq!(clipped, "\x1b[D\x1b[K");
        assert_eq!(send(&mut editor, &mut frame, b"r", size), "r");
        let resized = send(&mut editor, &mut frame, b"x", (24, 8));
        assert!(resized.contains("abcXd") && resized.contains("anotherx"));
        assert_eq!(editor.draft, "abcXd\nanotherx");
    }

    #[test]
    fn controls_incomplete_input_and_full_width_do_not_take_the_append_path() {
        let mut editor = Editor::default();
        let mut frame = Frame::default();
        let size = (11, 6);
        editor.render("ask", size, &mut frame);
        assert_eq!(send(&mut editor, &mut frame, b"abcd", size), "abcd");
        assert!(editor.incremental(b"e", size, &mut frame).is_none());
        assert!(send(&mut editor, &mut frame, b"e", size).contains("│ e"));
        assert_eq!(send(&mut editor, &mut frame, b"\x1b[2", size), "");
        assert!(editor.incremental(b"00~", size, &mut frame).is_none());
        assert_eq!(send(&mut editor, &mut frame, b"00~", size), "");
        assert!(editor.incremental(b"!", size, &mut frame).is_none());
        send(&mut editor, &mut frame, b"!\x1b[201~", size);
        assert_eq!(editor.draft, "abcde!");
        send(&mut editor, &mut frame, b"\xc3", size);
        assert!(editor.incremental(b"?", size, &mut frame).is_none());
        send(&mut editor, &mut frame, b"\xa9", size);
        assert_eq!(editor.draft, "abcde!é");
        for b in [b"\r".as_slice(), b"\x1b", b"\x03", b"\t", b"\n", b"\x7f"] {
            assert!(editor.incremental(b, size, &mut frame).is_none());
        }
    }

    #[test]
    fn incremental_edits_agree_with_ordinary_keys_and_full_redraws() {
        let keys: &[&[u8]] = &[
            b"abc",
            b" ",
            b"x",
            b"\x1b[D",
            b"\x1b[C",
            b"\x02",
            b"\x06",
            b"\x7f",
            b"\x08",
            b"\x1bOD",
            b"\x1bOC",
            b"\x0b",
            b"\x01",
            b"\x05",
            b"\n",
            b"\x15",
            b"\x17",
            "界".as_bytes(),
            "e\u{301}".as_bytes(),
            b"\x1b[200~word\x1b[201~",
            b"1234567",
            b"Wide draft row",
            b"again",
            b"j",
            b"Q",
            b"Z",
            b"\x7f",
            b"\x1b[3~",
            b"\x1b[A",
            b"\x1b[B",
            b"\x1b[H",
            b"\x1b[F",
        ];
        let mut quick = Editor::default();
        let mut slow = Editor::default();
        let mut frame = Frame::default();
        let mut seed = 0x600d_b01du32;
        for step in 0..16_384 {
            seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
            let input = keys[(seed >> 16) as usize % keys.len()];
            let size = (9 + (step / 43) % 27, 4 + (step / 119) % 7);
            send(&mut quick, &mut frame, input, size);
            for &byte in input {
                assert!(slow.key(byte).is_none());
            }
            let mut full = Frame::default();
            slow.render("ask", size, &mut full);
            assert_eq!(quick.draft, slow.draft, "step {step}");
            assert_eq!(quick.cursor, slow.cursor, "step {step}");
            assert_eq!(
                (frame.column, frame.caret, frame.rows),
                (full.column, full.caret, full.rows),
                "step {step}"
            );
            assert_eq!(
                frame.lines[..frame.rows],
                full.lines[..full.rows],
                "step {step}"
            );
        }
    }

    #[test]
    fn visible_window_agrees_with_full_layout_at_each_grapheme() {
        let mut editor = Editor {
            draft: "\nfee = 42\nA界e\u{301} xyz\t\n\n123456789\n\nq\n"
                .repeat(3)
                .replace('\t', " "),
            ..Default::default()
        };
        let mut frame = Frame::default();
        for width in 9..=23 {
            let mut full = vec![String::new()];
            let mut positions = vec![];
            let mut col = 0;
            for (i, g) in editor.draft.grapheme_indices(true) {
                if col > 0 && col + g.width() > width - 7 {
                    full.push(String::new());
                    col = 0;
                }
                positions.push((i, full.len() - 1, col + 6));
                if g == "\n" {
                    full.push(String::new());
                    col = 0;
                } else {
                    full.last_mut().unwrap().push_str(g);
                    col += g.width();
                }
            }
            positions.push((editor.draft.len(), full.len() - 1, col + 6));
            for height in 4..=10 {
                let visible = ROWS.min(height - 3);
                for &(pos, row, column) in &positions {
                    editor.cursor = pos;
                    editor.render("ask", (width, height), &mut frame);
                    let first = (row + 1).saturating_sub(visible);
                    let end = full.len().min(first + visible);
                    assert_eq!(&frame.lines[..frame.rows], &full[first..end]);
                    assert_eq!((frame.caret, frame.column), (row - first, column));
                }
            }
        }
    }
}
