//! A submitted request becomes ordinary scrollback, separate from the live
//! composer. Wrapping and abbreviating apply only to this echo.
use super::Composer;
use std::fmt::Write;
use unicode_segmentation::UnicodeSegmentation;
use unicode_width::UnicodeWidthStr;

impl Composer {
    pub(super) fn echo(self, line: &str, columns: usize) -> String {
        let columns = columns.min(113);
        if line.starts_with('/') && !line.starts_with("/fix ") && !line.starts_with("/ask ") {
            let mut out = String::from("  ");
            self.prefix(&mut out, line, false);
            return out;
        }
        if !self.color || columns < 24 {
            return format!("  You  {line}");
        }
        let max = (columns * 3 / 4).min(76) - 4;
        let mut rows = Vec::with_capacity(6);
        let mut width = 0;
        for mut rest in line.split('\n') {
            loop {
                if rows.len() == 6 {
                    return format!("  You  Request · {} bytes", line.len());
                }
                let mut word = 0;
                let mut used = 0;
                let mut end = rest.len();
                for (pos, g) in rest.grapheme_indices(true) {
                    used += g.width();
                    if used > max {
                        end = if word > 0 { word } else { pos };
                        break;
                    }
                    if g == " " {
                        word = pos + 1;
                    }
                }
                if end == 0 && !rest.is_empty() {
                    return format!("  You  Request · {} bytes", line.len());
                }
                let row = &rest[..end];
                let cells = row.width();
                width = width.max(cells);
                rows.push((row, cells));
                rest = &rest[end..];
                if rest.is_empty() {
                    break;
                }
            }
        }
        let indent = columns.saturating_sub(width + 7);
        let mut out = String::new();
        for (row, cells) in rows {
            let pad = width - cells + 2;
            let _ = write!(
                out,
                "\n{:indent$}\x1b[48;5;236;38;5;255m  {row}{:pad$}\x1b[0m",
                "", ""
            );
        }
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn requests_wrap_by_cell_and_leave_the_last_column_free() {
        let composer = crate::editor::Editor::interactive(&[], true).composer;
        for width in 24..150 {
            let sample = "Use e\u{301} and 界\nsrc/long/path/to/file.ts";
            let echo = composer.echo(sample, width);
            let mut recovered = String::new();
            for line in echo.trim_start_matches('\n').lines() {
                let (space, body) = line.split_once("\x1b[48;5;236;38;5;255m").unwrap();
                let text = body.strip_suffix("\x1b[0m").unwrap();
                assert_eq!(space.len() + text.width(), width.min(113) - 3);
                recovered.push_str(text.trim());
            }
            assert_eq!(recovered.replace(' ', ""), sample.replace([' ', '\n'], ""));
        }
        assert_eq!(
            composer.echo("a\nb\nc\nd\ne\nf\ng", 80),
            "  You  Request · 13 bytes"
        );
        assert_eq!(composer.echo("/status", 80), "  \x1b[2m/status\x1b[0m");
        assert_eq!(Composer::default().echo("hello", 80), "  You  hello");
    }
}
