//! Compact inline sign-in. Never pass a credential through the chat editor,
//! prompt history, terminal transcript or an argument to another process.
use super::*;
use zeroize::Zeroizing;

pub(super) fn cancelled() -> Problem {
    Problem::new(
        Status::Cancelled,
        "Sign-in cancelled. Your current connection is unchanged.",
    )
}
fn io_error(_: io::Error) -> Problem {
    Problem::blocked("Could not read the sign-in prompt.")
}

struct Panel<'a> {
    out: io::StdoutLock<'a>,
    lines: usize,
    plain: bool,
    color: bool,
}
impl Panel<'_> {
    fn erase(&mut self) -> io::Result<()> {
        if self.lines > 0 && !self.plain {
            write!(self.out, "\r")?;
            if self.lines > 1 {
                write!(self.out, "\x1b[{}A", self.lines - 1)?;
            }
            write!(self.out, "\x1b[J")?;
        }
        self.lines = 0;
        Ok(())
    }
    fn paint(&mut self, rows: &[String]) -> Result<()> {
        self.erase().map_err(io_error)?;
        let text = rows.join("\n");
        if self.plain {
            writeln!(self.out, "{text}").map_err(io_error)?;
        } else {
            write!(self.out, "{text}").map_err(io_error)?;
        }
        self.lines = rows.len();
        self.out.flush().map_err(io_error)
    }
    fn style(&self, s: &str, code: &str) -> String {
        if self.color {
            format!("\x1b[{code}m{s}\x1b[0m")
        } else {
            s.to_owned()
        }
    }
}
impl Drop for Panel<'_> {
    fn drop(&mut self) {
        let _ = self.erase();
        if !self.plain {
            let _ = self.out.write_all(b"\x1b[?25h\x1b[?2004l");
        }
        let _ = self.out.flush();
    }
}

fn interact<T>(
    plain: bool,
    clock: &Clock,
    mut callback: impl FnMut(&mut Panel<'_>, Key) -> Result<Option<T>>,
) -> Result<T> {
    let _guard = terminal::INPUT.lock().map_err(|_| cancelled())?;
    clock.guard()?;
    let _mode = terminal::Mode::enter().map_err(io_error)?;
    let stdout = io::stdout();
    let mut panel = Panel {
        out: stdout.lock(),
        lines: 0,
        plain,
        color: !plain && std::env::var_os("NO_COLOR").is_none(),
    };
    if !plain {
        panel
            .out
            .write_all(b"\x1b[?2004h\x1b[?25l")
            .map_err(io_error)?;
    }
    callback(&mut panel, Key::Draw)?;
    let mut escape = Vec::with_capacity(8);
    let mut chunk = Zeroizing::new([0u8; 512]);
    let mut size = terminal::size();
    loop {
        clock.guard()?;
        if !terminal::ready(70).map_err(io_error)? {
            if !escape.is_empty() {
                return Err(cancelled());
            }
            let now = terminal::size();
            if size != now {
                size = now;
                callback(&mut panel, Key::Draw)?;
            }
            continue;
        }
        let n = terminal::read(&mut *chunk).map_err(io_error)?;
        if n == 0 {
            return Err(cancelled());
        }
        for &b in &chunk[..n] {
            let key = if !escape.is_empty() || b == 27 {
                escape.push(b);
                let k = match &escape[..] {
                    b"\x1b[A" | b"\x1bOA" => Key::Up,
                    b"\x1b[B" | b"\x1bOB" => Key::Down,
                    b"\x1b[200~" => Key::Paste(true),
                    b"\x1b[201~" => Key::Paste(false),
                    b"\x1b" | b"\x1bO" | b"\x1b[" | b"\x1b[2" | b"\x1b[20" | b"\x1b[200"
                    | b"\x1b[201" => continue,
                    _ => return Err(cancelled()),
                };
                escape.clear();
                k
            } else {
                match b {
                    3 | 4 => return Err(cancelled()),
                    b'\r' | b'\n' => Key::Enter,
                    127 | 8 => Key::Back,
                    21 => Key::Clear,
                    9 | 14 => Key::Down,
                    16 => Key::Up,
                    32..=126 => Key::Char(b),
                    _ => continue,
                }
            };
            if let Some(result) = callback(&mut panel, key)? {
                return Ok(result);
            }
        }
    }
}

#[derive(Clone, Copy)]
enum Key {
    Draw,
    Up,
    Down,
    Enter,
    Back,
    Clear,
    Paste(bool),
    Char(u8),
}

fn shorten(value: &str, room: usize) -> String {
    let n = value.chars().count();
    if n <= room {
        value.to_owned()
    } else {
        value
            .chars()
            .take(room.saturating_sub(1))
            .chain(['…'])
            .collect()
    }
}

/// Arrow keys, numbers and type-to-filter share one selection. Enter is
/// accepted only after this particular list has been painted.
pub(super) fn choose(
    title: &str,
    details: &str,
    labels: &[String],
    initial: usize,
    plain: bool,
    clock: &Clock,
) -> Result<usize> {
    if initial >= labels.len() {
        return Err(Problem::blocked("No sign-in choices are available."));
    }
    let mut visible = (0..labels.len()).collect::<Vec<_>>();
    let mut cursor = initial;
    // AWS profile names can begin with an account number. A valid row
    // number is a shortcut. Keep the digits if the user continues typing.
    let mut filter = Zeroizing::new(String::new());
    let mut shortcut = false;
    interact(plain, clock, |p, key| {
        match key {
            Key::Paste(_) => return Err(cancelled()),
            Key::Enter => {
                return visible.get(cursor).copied().map(Some).ok_or_else(cancelled);
            }
            Key::Up | Key::Down => {
                if shortcut {
                    filter.clear();
                    shortcut = false;
                }
                if !visible.is_empty() {
                    cursor = if matches!(key, Key::Up) {
                        (cursor + visible.len() - 1) % visible.len()
                    } else {
                        (cursor + 1) % visible.len()
                    };
                }
            }
            Key::Char(_) | Key::Back | Key::Clear => {
                match key {
                    Key::Char(c) if filter.len() < 128 => {
                        filter.push(c.to_ascii_lowercase() as char)
                    }
                    Key::Back => {
                        filter.pop();
                    }
                    Key::Clear => filter.clear(),
                    _ => {}
                }
                visible.clear();
                let number = filter
                    .parse::<usize>()
                    .ok()
                    .filter(|n| !filter.starts_with(['0', '+']) && (1..=labels.len()).contains(n));
                shortcut = number.is_some();
                if let Some(row) = number {
                    visible.extend(0..labels.len());
                    cursor = row - 1;
                    if plain {
                        return Ok(None);
                    }
                } else {
                    visible.extend((0..labels.len()).filter(|&i| {
                        filter.is_empty()
                            || labels[i].to_ascii_lowercase().contains(filter.as_str())
                    }));
                    cursor = 0;
                }
            }
            Key::Draw => {}
        }
        let (cols, rows) = terminal::size();
        let width = cols.saturating_sub(5).max(12);
        let mut lines = vec![p.style(&format!("  {}", shorten(title, width)), "1")];
        for line in details.lines() {
            // Full account, region and model names remain visible, including
            // on a narrow terminal where an option might be abbreviated.
            let mut text = String::new();
            for word in line.split_whitespace() {
                if !text.is_empty() && text.chars().count() + 1 + word.chars().count() > width {
                    lines.push(format!("  {text}"));
                    text.clear();
                }
                if !text.is_empty() {
                    text.push(' ');
                }
                for ch in word.chars() {
                    if text.chars().count() >= width {
                        lines.push(format!("  {text}"));
                        text.clear();
                    }
                    text.push(ch);
                }
            }
            if !text.is_empty() {
                lines.push(format!("  {text}"));
            }
        }
        let count = rows.saturating_sub(lines.len() + 3).clamp(1, 8);
        let start = cursor
            .saturating_sub(count / 2)
            .min(visible.len().saturating_sub(count));
        for (row, &index) in visible.iter().enumerate().skip(start).take(count) {
            let label = format!("{}  {}", index + 1, labels[index]);
            let item = shorten(&label, width);
            if row == cursor {
                lines.push(p.style(&format!("  › {item}"), "1;38;5;75"));
            } else {
                lines.push(format!("    {item}"));
            }
        }
        if visible.is_empty() {
            lines.push(format!(
                "    {}",
                shorten("No match · Ctrl+U clears", width)
            ));
        }
        let hint = if plain {
            "Number or Enter for selected · Ctrl+C cancels"
        } else if width < 36 {
            "↑↓  Enter  Esc"
        } else if labels.len() > 5 {
            "↑↓ Choose · Type to filter · Enter · Esc"
        } else {
            "↑↓ Choose · Enter · Esc cancel"
        };
        lines.push(p.style(&format!("  {}", shorten(hint, width)), "2"));
        if !plain && (cols < 20 || lines.len() >= rows) {
            return Err(Problem::blocked(
                "Enlarge the terminal to see the full sign-in prompt.",
            ));
        }
        p.paint(&lines)?;
        Ok(None)
    })
}

pub(super) fn field(
    title: &str,
    secret: bool,
    plain: bool,
    clock: &Clock,
) -> Result<Zeroizing<String>> {
    let limit = if secret { 16384 } else { 128 };
    let mut input = Zeroizing::new(String::with_capacity(limit));
    let mut paste = false;
    let mut marked = false;
    interact(plain, clock, |p, key| {
        match key {
            Key::Paste(on) if paste != on => paste = on,
            Key::Paste(_) => return Err(cancelled()),
            Key::Enter if paste => input.push(' '),
            Key::Enter => {
                let value = input.trim();
                if value.is_empty() {
                    return Err(cancelled());
                }
                if !value.bytes().all(|b| b.is_ascii_graphic()) {
                    return Err(Problem::blocked("Use one value on a single line."));
                }
                return Ok(Some(Zeroizing::new(value.to_owned())));
            }
            Key::Back => {
                input.pop();
            }
            Key::Clear => input.clear(),
            Key::Char(c) => input.push(c as char),
            Key::Up | Key::Down => {}
            Key::Draw => {}
        }
        if input.len() > limit {
            return Err(Problem::blocked("The value is too long."));
        }
        if paste || (!matches!(key, Key::Draw) && (plain || secret && marked == !input.is_empty()))
        {
            return Ok(None);
        }
        marked = !input.is_empty();
        let value = if secret {
            if marked {
                "••••••••"
            } else {
                "Hidden"
            }
        } else {
            input.as_str()
        };
        let room = terminal::size().0.saturating_sub(6);
        p.paint(&[
            p.style(&format!("  {}", shorten(title, room)), "1"),
            format!("  › {}", shorten(value, room)),
            p.style(
                &format!("  {}", shorten("Enter to continue · Esc cancels", room)),
                "2",
            ),
        ])?;
        Ok(None)
    })
}
