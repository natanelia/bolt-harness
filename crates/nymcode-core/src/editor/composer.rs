//! Optional terminal composer. The menu only completes text. It never
//! parses arguments, reads the repository, or submits a command for you.
use super::Editor;
use std::fmt::Write as _;
use unicode_width::{UnicodeWidthChar, UnicodeWidthStr};

type Entry = (&'static str, &'static str);

#[derive(Default, Clone, Copy)]
pub(super) struct Composer {
    pub(super) entries: &'static [Entry],
    pub(super) arguments: Option<(&'static str, &'static [Entry])>,
    pub color: bool,
    pub selected: usize,
    pub dismissed: bool,
    pub compact: bool,
    pub(super) small: bool,
}

#[derive(Default, Clone, Copy, PartialEq, Eq, Debug)]
pub(super) enum Panel {
    #[default]
    Idle,
    Shortcuts,
    Commands(usize),
}

impl Composer {
    pub fn enabled(self) -> bool {
        !self.entries.is_empty() && !self.compact
    }
    pub fn resize(&mut self, (cols, rows): (usize, usize)) {
        self.small = cols < 22 || rows < 6;
    }
    pub fn panel(self, draft: &str) -> Panel {
        if !self.enabled() || self.dismissed || self.small {
            return Panel::Idle;
        }
        if draft == "?" {
            return Panel::Shortcuts;
        }
        if let Some(word) = draft.strip_prefix('/')
            && word.len() <= 40
            && (word.bytes().all(|b| b.is_ascii_lowercase() || b == b'-')
                || self.argument(word).is_some())
        {
            return Panel::Commands(self.selected);
        }
        Panel::Idle
    }
    // Match one argument only. Other forms (including a second argument)
    // belong to dispatch and must never be replaced by a suggestion.
    fn argument(self, word: &str) -> Option<(&'static [Entry], &str)> {
        let (command, choices) = self.arguments?;
        let arg = word
            .strip_prefix(command)?
            .strip_prefix(' ')?
            .trim_start_matches(' ');
        let prefix = arg.strip_prefix('/').unwrap_or(arg);
        choices
            .iter()
            .any(|(name, _)| name.starts_with(prefix))
            .then_some((choices, prefix))
    }
    fn matches(self, draft: &str) -> impl Iterator<Item = &'static Entry> {
        let word = draft.strip_prefix('/').unwrap_or(draft);
        let (entries, prefix) = self.argument(word).unwrap_or((self.entries, word));
        // At the exact parent command, keep the command selected so Enter
        // opens its normal picker. Its shortcuts are already visible below.
        let shortcuts = match self.arguments {
            Some((command, rows)) if word == command => rows,
            _ => &[],
        };
        // Keep the selected row consistent with what Enter will submit.
        // A longer prefix match (e.g. /statusline) may appear first in the catalog.
        entries
            .iter()
            .find(|(name, _)| *name == prefix)
            .into_iter()
            .chain(
                entries
                    .iter()
                    .filter(move |(name, _)| name.len() > prefix.len() && name.starts_with(prefix)),
            )
            .chain(shortcuts)
    }
    pub fn prefix(self, out: &mut String, marker: &str, accent: bool) {
        if self.color {
            out.push_str(if accent { "\x1b[1;38;5;75m" } else { "\x1b[2m" });
        }
        out.push_str(marker);
        if self.color {
            out.push_str("\x1b[0m");
        }
    }
    pub fn rule(self, out: &mut String, cols: usize, top: bool) {
        let (left, right) = if top { ('╭', '╮') } else { ('╰', '╯') };
        if self.color {
            out.push_str("\x1b[2m")
        }
        out.push(left);
        for _ in 0..cols.saturating_sub(3) {
            out.push('─');
        }
        out.push(right);
        if self.color {
            out.push_str("\x1b[0m")
        }
    }
    pub fn close_row(self, out: &mut String, cols: usize) {
        let _ = write!(out, "\x1b[{}G", cols - 1);
        self.prefix(out, "│", false);
    }
    pub fn toolbar(self, out: &mut String, cols: usize) {
        self.prefix(out, "│  ", false);
        self.prefix(out, "/ Commands", false);
        if cols >= 55 {
            self.prefix(out, "    Ctrl+J New line", false);
        }
        if cols >= 34 {
            let _ = write!(out, "\x1b[{}G", cols - 12);
            self.prefix(out, "Enter ↵", true);
        }
        self.close_row(out, cols);
    }
    pub fn footer(
        self,
        out: &mut String,
        draft: &str,
        width: usize,
        available: usize,
        cells: &[String],
    ) -> usize {
        if available == 0 {
            return 0;
        }
        let columns = width.saturating_sub(1).min(160);
        match self.panel(draft) {
            Panel::Idle => {
                let line = super::status_line(cells, width, self.color);
                out.push_str(&line);
                usize::from(!line.is_empty())
            }
            Panel::Shortcuts => {
                const KEYS: &[&str] = &[
                    "Enter   send    Ctrl+J  new line",
                    "↑       recall  Ctrl+U  clear",
                    "Alt+← → move by word",
                    "Ctrl+W  delete previous word",
                    "Ctrl+C  stop    Ctrl+D  exit",
                    "Esc     close   /help   quick guide",
                ];
                const SMALL: &[&str] = &[
                    "Enter   send",
                    "Ctrl+J  new line",
                    "↑       recall",
                    "Esc     close",
                ];
                let hints = if columns >= 39 { KEYS } else { SMALL };
                let rows = hints.len().min(available);
                for (i, hint) in hints[..rows].iter().enumerate() {
                    if i > 0 {
                        out.push_str("\r\n");
                    }
                    out.push_str("  ");
                    self.prefix(out, hint, false);
                }
                rows
            }
            Panel::Commands(selected) => {
                let count = self.matches(draft).count();
                if count == 0 {
                    self.prefix(out, "  No command found", false);
                    return 1;
                }
                let tips = available > 2 && columns >= 38;
                let limit = (available - usize::from(tips)).min(5);
                let selected = selected.min(count - 1);
                let first = selected
                    .saturating_sub(limit / 2)
                    .min(count.saturating_sub(limit));
                let mut rows = 0;
                for (i, &(name, help)) in self.matches(draft).enumerate().skip(first).take(limit) {
                    if rows != 0 {
                        out.push_str("\r\n");
                    }
                    let active = i == selected;
                    if active && self.color {
                        out.push_str("\x1b[1;38;5;75m");
                    }
                    out.push_str(if active { "› /" } else { "  /" });
                    out.push_str(name);
                    if active && self.color {
                        out.push_str("\x1b[0m");
                    }
                    if columns >= 37 {
                        // The trusted catalog has ASCII command names and a
                        // bounded help column. Clip descriptions by cells.
                        let col = 18.max(name.len() + 5);
                        let _ = write!(out, "{:w$}", "", w = col - 3 - name.len());
                        let room = columns.saturating_sub(col);
                        if help.width() <= room {
                            self.prefix(out, help, false);
                        } else {
                            let mut used = 1;
                            let cut = help
                                .char_indices()
                                .find(|(_, c)| {
                                    used += c.width().unwrap_or(0);
                                    used > room
                                })
                                .map_or(help.len(), |(i, _)| i);
                            self.prefix(out, &help[..cut], false);
                            out.push('…');
                        }
                    }
                    rows += 1;
                }
                if tips {
                    out.push_str("\r\n");
                    self.prefix(out, "  ↑↓ choose   Tab fill   Esc close", false);
                    rows += 1;
                }
                rows
            }
        }
    }
}

impl Editor {
    /// Show standalone shortcuts below their parent and complete them as
    /// arguments after a space. Both catalogs are static and display-only.
    pub fn with_arguments(mut self, command: &'static str, choices: &'static [Entry]) -> Self {
        self.composer.arguments = Some((command, choices));
        self
    }

    /// Commands are a static, trusted display catalog supplied by the CLI.
    pub fn interactive(entries: &'static [Entry], color: bool) -> Self {
        Self {
            composer: Composer {
                entries,
                color,
                ..Default::default()
            },
            ..Self::default()
        }
    }

    pub(super) fn dismiss_panel(&mut self) -> bool {
        if self.cancel_names() {
            return true;
        }
        match self.composer.panel(&self.draft) {
            Panel::Commands(_) => self.composer.dismissed = true,
            Panel::Shortcuts => self.reset(),
            Panel::Idle => return false,
        }
        true
    }

    pub(super) fn navigate(&mut self, down: bool) -> bool {
        if let Panel::Commands(selected) = self.composer.panel(&self.draft) {
            let count = self.composer.matches(&self.draft).count();
            if count > 0 {
                self.composer.selected = if down {
                    (selected + 1) % count
                } else {
                    (selected + count - 1) % count
                };
                return true;
            }
        }
        false
    }

    pub(super) fn complete(&mut self, tab: bool) -> bool {
        if self.cursor != self.draft.len() || self.overflow || !self.utf8.is_empty() {
            return false;
        }
        match self.composer.panel(&self.draft) {
            Panel::Shortcuts => self.reset(),
            Panel::Commands(i) => {
                let Some(&(name, _)) = self.composer.matches(&self.draft).nth(i) else {
                    return false;
                };
                let word = &self.draft[1..];
                let prefix = self.composer.argument(word).map_or(word, |(_, p)| p);
                if !tab && prefix == name {
                    return false;
                }
                // First Enter on a partial name only fills it. Require a
                // separate submission, including for /login or /export.
                self.draft.truncate(self.draft.len() - prefix.len());
                self.draft.push_str(name);
                self.draft.push(' ');
                self.cursor = self.draft.len();
                self.composer.selected = 0;
            }
            Panel::Idle => return false,
        }
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::editor::{Input, frame::Frame};

    const COMMANDS: &[Entry] = &[
        ("login", "Sign in"),
        ("review", "Inspect a patch"),
        ("reset", "Reset a test"),
    ];
    const PROVIDERS: &[Entry] = &[("bedrock", "AWS profile"), ("openai", "ChatGPT plan")];

    fn keys(e: &mut Editor, bytes: &[u8]) -> Option<Input> {
        bytes.iter().find_map(|&b| e.key(b))
    }

    #[test]
    fn provider_suggestions_follow_the_draft_and_preserve_enter_on_login() {
        let mut e = Editor::interactive(COMMANDS, false).with_arguments("login", PROVIDERS);
        let names = |draft| e.composer.matches(draft).map(|r| r.0).collect::<Vec<_>>();
        assert_eq!(names("/lo"), ["login"]);
        assert_eq!(names("/login"), ["login", "bedrock", "openai"]);
        assert_eq!(names("/login "), ["bedrock", "openai"]);
        assert_eq!(names("/login /"), ["bedrock", "openai"]);
        assert_eq!(names("/login op"), ["openai"]);
        assert_eq!(
            keys(&mut e, b"/login\r"),
            Some(Input::Submit("/login".into()))
        );
        assert_eq!(keys(&mut e, b"/login\x1b[B\t"), None);
        assert_eq!(e.draft, "/bedrock ");
        e.forget();
        assert_eq!(keys(&mut e, b"/lo\t\x1b[B\t"), None);
        assert_eq!(e.draft, "/login openai ");
        assert_eq!(
            keys(&mut e, b"\r"),
            Some(Input::Submit("/login openai ".into()))
        );
        assert_eq!(keys(&mut e, b"/login /be\r"), None);
        assert_eq!(e.draft, "/login /bedrock ");
    }

    #[test]
    fn argument_menu_never_overwrites_other_arguments_or_runs_a_partial_command() {
        let mut e = Editor::interactive(COMMANDS, false).with_arguments("login", PROVIDERS);
        for text in [
            "/login status",
            "/login chatgpt",
            "/login bedrock other",
            "/login openai\n/exit",
            "/login //b",
            "/review b",
        ] {
            assert_eq!(keys(&mut e, text.as_bytes()), None);
            assert_eq!(e.composer.panel(&e.draft), Panel::Idle);
            assert!(!e.complete(true));
            assert_eq!(keys(&mut e, b"\r"), Some(Input::Submit(text.to_owned())));
        }
        assert_eq!(keys(&mut e, b"/login be"), None);
        assert!(e.dismiss_panel());
        assert!(!e.complete(true));
        assert_eq!(keys(&mut e, b"\r"), Some(Input::Submit("/login be".into())));
        assert_eq!(
            keys(&mut e, b"/login openai\r"),
            Some(Input::Submit("/login openai".into()))
        );
    }

    #[test]
    fn partial_enter_inserts_a_name_and_requires_separate_submission() {
        let mut e = Editor::interactive(COMMANDS, false);
        assert_eq!(keys(&mut e, b"/r\x1b[B\r"), None);
        assert_eq!(e.draft, "/reset ");
        assert_eq!(keys(&mut e, b"\r"), Some(Input::Submit("/reset ".into())));
        assert_eq!(
            keys(&mut e, b"/login\r"),
            Some(Input::Submit("/login".into()))
        );
        assert_eq!(keys(&mut e, b"/l\t"), None);
        assert_eq!(e.draft, "/login ");
        e.forget();
        assert!(e.draft.is_empty());
        assert!(e.composer.enabled());
        assert!(!e.composer.color);
        assert_eq!(
            keys(&mut e, b"/typo\r"),
            Some(Input::Submit("/typo".into()))
        );
    }

    #[test]
    fn exact_name_wins_over_longer_prefixes_until_navigation() {
        let mut e = Editor::interactive(&[("statusline", "Customize"), ("status", "Show")], false);
        assert_eq!(
            keys(&mut e, b"/status\r"),
            Some(Input::Submit("/status".into()))
        );
        assert_eq!(keys(&mut e, b"/status\x1b[B\r"), None);
        assert_eq!(e.draft, "/statusline ");
    }

    #[test]
    fn navigation_is_only_active_in_a_visible_menu() {
        let mut e = Editor::interactive(COMMANDS, true);
        keys(&mut e, b"/r");
        assert!(e.navigate(false));
        assert_eq!(e.composer.selected, 1);
        keys(&mut e, b"e");
        assert_eq!(e.composer.selected, 0);
        assert!(e.dismiss_panel());
        assert!(!e.navigate(true));
        assert_eq!(keys(&mut e, b"\r"), Some(Input::Submit("/re".into())));
        keys(&mut e, b"?");
        assert!(e.dismiss_panel());
        assert!(e.draft.is_empty());
        e.composer.resize((19, 5));
        keys(&mut e, b"/r\t");
        assert_eq!(e.draft, "/r");
        assert!(!e.navigate(true));
        e.composer.resize((80, 24));
        assert!(e.navigate(true));
        assert!(e.complete(true));
        assert_eq!(e.draft, "/reset ");
    }

    #[test]
    fn paste_does_not_interpret_menu_keys() {
        let mut e = Editor::interactive(COMMANDS, true);
        let input = b"\x1b[200~/r\t\n/logout\r\x1b[201~";
        for part in input.chunks(2) {
            assert_eq!(keys(&mut e, part), None);
        }
        assert_eq!(e.draft, "/r \n/logout\n");
        assert_eq!(e.composer.panel(&e.draft), Panel::Idle);
    }

    #[test]
    fn first_edit_removes_ghost_without_repainting_rails() {
        let mut e = Editor::interactive(COMMANDS, true);
        let mut frame = Frame::default();
        let size = (80, 24);
        let opening = e.render("ask", size, &mut frame);
        assert!(opening.ends_with("\r\x1b[3C"));
        assert_eq!(opening.matches('─').count(), 154);
        assert!(e.incremental(b"B", size, &mut frame).is_none());
        e.key(b'B');
        let first = e.render("ask", size, &mut frame);
        assert!(first.contains("B\x1b[K"));
        assert!(!first.contains(['─', '\n']));
        assert_eq!(e.incremental(b"uild", size, &mut frame), Some(&b"uild"[..]));
        assert_eq!(
            e.incremental(b"\x7f", size, &mut frame),
            Some(&b"\x1b[D \x1b[D"[..])
        );
        assert_eq!(e.render("ask", size, &mut frame), "");
        e.key(21);
        assert!(e.render("ask", size, &mut frame).contains("Ask NymCode"));
        assert_eq!(frame.erase(), "\r\x1b[1A\x1b[J");
    }

    #[test]
    fn picker_width_and_height_always_fit_the_available_space() {
        let e = Editor::interactive(COMMANDS, false).with_arguments("login", PROVIDERS);
        for cols in 22..=110 {
            for height in 1..=7 {
                for input in [
                    "",
                    "?",
                    "/",
                    "/re",
                    "/none",
                    "/login",
                    "/login ",
                    "/login /o",
                ] {
                    let mut dest = String::new();
                    let n =
                        e.composer
                            .footer(&mut dest, input, cols, height, &["model".to_string()]);
                    assert_eq!(dest.lines().count(), n);
                    assert!(n <= height && dest.lines().all(|row| row.width() < cols));
                    assert!(!dest.contains('\x1b'));
                }
            }
        }
    }
}
