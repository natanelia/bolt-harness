//! A draft layout lives only for the duration of this picker. Rendering a
//! preview never opens a Git repository or changes a setting.
use super::{Field, Session, preset, terminal};
use bolt_core::editor::status_line;
use std::{
    fmt::Write as _,
    io::{self, Write},
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
};

const PRESETS: [&str; 5] = ["Default", "Minimal", "Coding", "Usage", "Off"];
const MAX_FILTER: usize = 32;
const MAX_ITEMS: usize = 8;

struct Draft {
    order: Vec<Field>,
    filter: String,
    matches: Vec<Field>,
    focus: usize,
    git: bool,
}

impl Draft {
    fn new(order: &[Field]) -> Self {
        Self {
            order: order.to_vec(),
            filter: String::new(),
            matches: Field::ALL.to_vec(),
            focus: 0,
            git: false,
        }
    }

    fn current(&self) -> Option<Field> {
        self.matches.get(self.focus).copied()
    }

    fn refilter(&mut self) {
        self.focus = 0;
        self.matches.clear();
        self.matches.extend(Field::ALL.iter().copied().filter(|f| {
            f.id().contains(&self.filter) || f.name().to_ascii_lowercase().contains(&self.filter)
        }));
    }

    fn preset_index(&self) -> Option<usize> {
        (0..PRESETS.len()).find(|&i| preset(i) == self.order.as_slice())
    }

    fn edit(&mut self, key: &[u8]) {
        match key {
            b"\t" => {
                let next = self.preset_index().map_or(0, |n| (n + 1) % PRESETS.len());
                self.order = preset(next).to_vec();
                self.git = false;
                self.filter.clear();
                self.refilter();
            }
            b"\x1b[A" | b"\x1bOA" | b"\x10" => {
                self.focus = self
                    .focus
                    .checked_sub(1)
                    .unwrap_or(self.matches.len().saturating_sub(1));
            }
            b"\x1b[B" | b"\x1bOB" | b"\x0e" => {
                self.focus = (self.focus + 1) % self.matches.len().max(1);
            }
            b"\x1b[H" | b"\x1bOH" => self.focus = 0,
            b"\x1b[F" | b"\x1bOF" => self.focus = self.matches.len().saturating_sub(1),
            b" " => {
                if let Some(f) = self.current() {
                    let enabled = self.order.contains(&f);
                    if enabled {
                        self.order.retain(|&old| old != f);
                    } else {
                        self.order.push(f);
                    }
                    if f == Field::Git {
                        self.git = !enabled;
                    }
                }
            }
            b"\x1b[D" | b"\x1bOD" | b"\x1b[C" | b"\x1bOC" => {
                if let Some(field) = self.current()
                    && let Some(i) = self.order.iter().position(|f| *f == field)
                {
                    let j = if key.ends_with(b"D") {
                        i.saturating_sub(1)
                    } else {
                        (i + 1).min(self.order.len() - 1)
                    };
                    self.order.swap(i, j);
                }
            }
            b"\x7f" | b"\x08" => {
                self.filter.pop();
                self.refilter();
            }
            b"\x15" => {
                self.filter.clear();
                self.refilter();
            }
            [c] if (c.is_ascii_alphanumeric() || *c == b'-') && self.filter.len() < MAX_FILTER => {
                self.filter.push(c.to_ascii_lowercase() as char);
                self.refilter();
            }
            _ => {}
        }
    }
}

// No content from a pasted block is interpreted as a key, even if the
// delimiters span multiple reads. Unknown escape sequences have no action.
#[derive(Default)]
struct KeyState {
    escape: Vec<u8>,
    pasted: usize,
}

#[derive(Debug, PartialEq, Eq)]
enum Outcome {
    Save,
    Cancel,
    Update,
    Wait,
}

impl KeyState {
    fn feed(&mut self, byte: u8, draft: &mut Draft) -> Outcome {
        if byte == 3 {
            return Outcome::Cancel;
        }
        if byte == 27 {
            self.escape.clear();
            self.escape.push(byte);
            return Outcome::Wait;
        }
        if !self.escape.is_empty() {
            self.escape.push(byte);
            if self.escape.len() == 2 && matches!(byte, b'[' | b'O') {
                return Outcome::Wait;
            }
            if self.escape.len() < 20 && (0x20..=0x3f).contains(&byte) {
                return Outcome::Wait;
            }
            let outcome = match &self.escape[..] {
                b"\x1b[200~" => {
                    self.pasted = self.pasted.saturating_add(1);
                    Outcome::Wait
                }
                b"\x1b[201~" => {
                    self.pasted = self.pasted.saturating_sub(1);
                    Outcome::Wait
                }
                _ if self.pasted > 0 => Outcome::Wait,
                key => {
                    draft.edit(key);
                    Outcome::Update
                }
            };
            self.escape.clear();
            return outcome;
        }
        if self.pasted > 0 {
            return Outcome::Wait;
        }
        match byte {
            4 => Outcome::Cancel,
            b'\r' | b'\n' => Outcome::Save,
            _ => {
                draft.edit(&[byte]);
                Outcome::Update
            }
        }
    }
}

// Labels, help and the ASCII-only filter all use single-cell characters.
// The live preview can contain arbitrary Unicode and is measured separately.
fn fit(s: &str, limit: usize) -> String {
    if s.chars().count() <= limit {
        return s.into();
    }
    s.chars()
        .take(limit.saturating_sub(1))
        .chain(['…'])
        .collect()
}

fn rows(d: &Draft, cells: &[String], (cols, height): (usize, usize), color: bool) -> Vec<String> {
    let width = cols.saturating_sub(1).min(160);
    let (blue, bold, dim, end) = if color {
        ("\x1b[1;38;5;75m", "\x1b[1m", "\x1b[2m", "\x1b[0m")
    } else {
        ("", "", "", "")
    };
    let mut lines = Vec::with_capacity(MAX_ITEMS + 6);
    let layout = d.preset_index().map_or("Custom", |i| PRESETS[i]);
    let header = format!(
        "  Status line   ·   {layout}   ·   {} selected",
        d.order.len()
    );
    lines.push(format!("{bold}{}{end}", fit(&header, width)));
    lines.push(if cells.is_empty() {
        format!("  {dim}Hidden{end}")
    } else {
        status_line(cells, cols, color)
    });
    let filter = if d.filter.is_empty() {
        "  Type to filter".to_owned()
    } else {
        format!("  Filter  {}", d.filter)
    };
    let hint = if width >= 60 {
        format!(
            "    {} of {}    Tab presets",
            d.focus + usize::from(!d.matches.is_empty()),
            d.matches.len()
        )
    } else if width >= 31 && d.filter.is_empty() {
        "  Tab presets".to_owned()
    } else {
        String::new()
    };
    lines.push(format!("{dim}{}{end}", fit(&(filter + &hint), width)));
    let narrow = width < 64;
    let count = height
        .saturating_sub(6)
        .clamp(1, MAX_ITEMS)
        .min(d.matches.len().max(1));
    let first = d
        .focus
        .saturating_sub(count / 2)
        .min(d.matches.len().saturating_sub(count));
    if d.matches.is_empty() {
        lines.push("  No matching fields".into());
    }
    for (i, f) in d.matches.iter().enumerate().skip(first).take(count) {
        let enabled = d.order.iter().position(|a| a == f);
        let active = i == d.focus;
        let pointer = if active { "›" } else { " " };
        let index = enabled.map_or("·".into(), |n| (n + 1).to_string());
        let label = fit(&format!("  {pointer} {index:>2}  {}", f.name()), width);
        let ink = if active {
            blue
        } else if enabled.is_some() {
            bold
        } else {
            ""
        };
        let mut row = format!("{ink}{label}{end}");
        if !narrow {
            let pad = 28usize.saturating_sub(label.chars().count());
            let _ = write!(row, "{:pad$}{dim}{}{end}", "", fit(f.note(), width - 28));
        }
        lines.push(row);
    }
    let detail = if narrow {
        if d.current() == Some(Field::Git) {
            "Read .git/HEAD locally"
        } else {
            d.current().map_or("Ctrl+U clears filter", Field::note)
        }
    } else {
        "↑↓ Move   Space Toggle  ←→ Order  Enter Save  Esc Cancel"
    };
    lines.push(format!("  {dim}{}{end}", fit(detail, width - 2)));
    if narrow {
        let keys = if width >= 48 {
            "Space Toggle  ←→ Order  Enter Save  Esc Cancel"
        } else if width >= 34 {
            "Space Toggle  ←→ Order  Enter Esc"
        } else {
            "Space  Enter  Esc"
        };
        lines.push(format!("  {dim}{}{end}", fit(keys, width - 2)));
    }
    lines
}

// The caret rests on the last picker row. Repaint only changed rows while
// navigating, leaving the output above the picker in native scrollback.
#[derive(Default)]
struct Frame {
    lines: Vec<String>,
    cols: usize,
}

impl Frame {
    fn erase(&self, out: &mut String) {
        if self.lines.is_empty() {
            return;
        }
        let _ = write!(out, "\r\x1b[{}A\x1b[J", self.lines.len() - 1);
    }
    fn paint(&mut self, lines: Vec<String>, cols: usize) -> String {
        let mut out = String::new();
        if self.cols != cols || self.lines.len() != lines.len() {
            self.erase(&mut out);
            out.push_str(&lines.join("\r\n"));
        } else {
            let last = lines.len() - 1;
            for (i, line) in lines.iter().enumerate() {
                if self.lines[i] == *line {
                    continue;
                }
                let up = last - i;
                out.push('\r');
                if up > 0 {
                    let _ = write!(out, "\x1b[{up}A");
                }
                out.push_str(line);
                out.push_str("\x1b[K");
                if up > 0 {
                    let _ = write!(out, "\x1b[{up}B");
                }
            }
        }
        self.lines = lines;
        self.cols = cols;
        out
    }
}

pub(super) fn choose(
    session: &Session,
    cancel: &Arc<AtomicBool>,
    color: bool,
) -> io::Result<Option<(Vec<Field>, bool)>> {
    let _input = terminal::INPUT
        .lock()
        .map_err(|_| io::Error::other("Terminal busy"))?;
    let _mode = terminal::Mode::enter()?;
    let mut stdout = io::stdout().lock();
    let mut draft = Draft::new(&session.bar.order);
    let mut keys = KeyState::default();
    let mut frame = Frame::default();
    // Changing focus and filtering do not require another telemetry lookup.
    let mut shown = Vec::new();
    let mut cells = Vec::new();
    let mut buf = [0; 256];
    let mut too_small = false;
    let result = (|| {
        stdout.write_all(b"\x1b[?2004h\x1b[?25l")?;
        let mut old_size = (0, 0);
        let mut dirty = true;
        loop {
            if cancel.load(Ordering::Acquire) {
                return Ok(None);
            }
            let size = terminal::size();
            if size.0 < 24 || size.1 < 7 {
                too_small = true;
                return Ok(None);
            }
            if dirty || size != old_size {
                if shown != draft.order {
                    shown.clone_from(&draft.order);
                    cells.clear();
                    cells.extend(shown.iter().map(|field| session.status_cell(*field)));
                }
                let lines = rows(&draft, &cells, size, color);
                stdout.write_all(frame.paint(lines, size.0).as_bytes())?;
                stdout.flush()?;
                old_size = size;
                dirty = false;
            }
            if !terminal::ready(80)? {
                if keys.escape.as_slice() == [27] && keys.pasted == 0 {
                    return Ok(None);
                }
                continue;
            }
            let n = terminal::read(&mut buf)?;
            if n == 0 {
                return Ok(None);
            }
            for &byte in &buf[..n] {
                match keys.feed(byte, &mut draft) {
                    Outcome::Save => return Ok(Some((draft.order, draft.git))),
                    Outcome::Cancel => return Ok(None),
                    Outcome::Update => dirty = true,
                    Outcome::Wait => {}
                }
            }
        }
    })();
    let mut cleanup = String::new();
    frame.erase(&mut cleanup);
    cleanup.push_str("\x1b[?25h\x1b[?2004l");
    stdout.write_all(cleanup.as_bytes())?;
    if too_small {
        writeln!(
            stdout,
            "  Picker needs 24×7. Use /statusline list for field names."
        )?;
    }
    stdout.flush()?;
    result
}

#[cfg(test)]
mod tests {
    use super::super::{DEFAULT, Field::*};
    use super::*;

    #[test]
    fn filter_and_order_remain_independent_of_checkbox_position() {
        let mut d = Draft::new(DEFAULT);
        let mut keys = KeyState::default();
        for &b in b"BRAnch " {
            assert_eq!(keys.feed(b, &mut d), Outcome::Update);
        }
        assert_eq!(d.current(), Some(Git));
        assert_eq!(d.order, [Model, Project, Keys, Git]);
        assert!(d.git);
        for &b in b"\x1b[D" {
            keys.feed(b, &mut d);
        }
        assert_eq!(d.order, [Model, Project, Git, Keys]);
        d.edit(b" ");
        assert_eq!(d.order, DEFAULT);
        assert!(!d.git);
        d.edit(b"\x15");
        assert_eq!(d.current(), Some(Model));
        d.edit(b"\t");
        assert_eq!(d.order, [Model]);
    }

    #[test]
    fn a_saved_branch_does_not_renew_consent_and_pastes_never_save() {
        let mut d = Draft::new(&[Git, Model]);
        let mut k = KeyState::default();
        for &b in b"\x1b[200~\r\x1b[200~\x1b[201~ \r\n\t\x1b[201~" {
            assert_eq!(k.feed(b, &mut d), Outcome::Wait);
        }
        assert_eq!(d.order, [Git, Model]);
        assert!(!d.git);
        assert_eq!(k.feed(b'\r', &mut d), Outcome::Save);
    }

    #[test]
    fn menu_reserves_cells_and_stays_below_terminal_height() {
        let mut d = Draft::new(DEFAULT);
        let values = vec!["m".repeat(96)];
        for width in [24, 31, 36, 56, 64, 65, 80, 160, 270] {
            for height in [7, 8, 12, 24] {
                for focus in 0..Field::ALL.len() {
                    d.focus = focus;
                    let lines = rows(&d, &values, (width, height), false);
                    assert!(
                        lines.len() < height
                            && lines
                                .iter()
                                .all(|s| s.chars().count() < width && !s.contains('\x1b'))
                    );
                    assert!(lines.iter().any(|line| line.contains("› ")));
                }
            }
        }
    }

    #[test]
    fn stable_rows_do_not_repeat_the_preview() {
        let mut f = Frame::default();
        let mut d = Draft::new(DEFAULT);
        let cell = vec!["model-value".into()];
        let first = f.paint(rows(&d, &cell, (80, 24), true), 80);
        d.edit(b"\x1b[B");
        let second = f.paint(rows(&d, &cell, (80, 24), true), 80);
        assert!(first.contains("model-value"));
        assert!(!second.contains("model-value") && !second.contains("\x1b[J"));
        assert!(second.contains("Project"));
    }
}
