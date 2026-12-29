//! First paint is local. A route label describes configuration, never a
//! successful login. No credential lookup or repository walk on startup.
use super::{Route, Session, terminal};
use std::{fmt::Write, path::Path};

const VERSION: &str = env!("CARGO_PKG_VERSION");

pub(super) fn label(value: &str, room: usize) -> String {
    if value.contains(['\r', '\n', '\t', '\u{2028}', '\u{2029}'])
        || nymcode_core::safe_text(value).is_err()
    {
        return "…".into();
    }
    let mut left = room;
    for (pos, c) in value.char_indices() {
        // Only the compact label is elided. Reserve two columns for each
        // non-ASCII scalar. /show and the approval carry the full identity.
        let width = if c.is_ascii() { 1 } else { 2 };
        if width >= left && pos + c.len_utf8() < value.len() || width > left {
            return format!("{}…", &value[..pos]);
        }
        left -= width;
    }
    value.into()
}

pub(super) fn project(base: &Path, width: usize) -> String {
    let cwd = if base == Path::new(".") {
        std::env::current_dir().ok()
    } else {
        None
    };
    let base = cwd.as_deref().unwrap_or(base);
    let name = base.file_name().unwrap_or(base.as_os_str());
    label(&name.to_string_lossy(), width)
}

impl Session {
    pub(super) fn welcome(&self, color: bool, profile: Option<&str>) {
        let (width, height) = terminal::size();
        let (blue, bold, dim, end) = if color {
            ("\x1b[1;38;5;75m", "\x1b[1m", "\x1b[2m", "\x1b[0m")
        } else {
            ("", "", "", "")
        };
        let setup = &self.setup;
        let fresh = self.offer_preview("");
        let width = width.min(113);
        let mut out = String::with_capacity(300);
        let title = if setup.session.is_some() {
            "Session"
        } else {
            "New chat"
        };
        if width >= 27 && height >= 9 {
            let _ = write!(
                out,
                "\n  {blue}◈{end} {bold}NymCode{end}  {dim}/  {title}{end}"
            );
            if width >= 55 {
                let gap = width.saturating_sub(12 + "NymCode".len() + title.len() + VERSION.len());
                let _ = write!(out, "{dim}{:gap$}v{VERSION}{end}", "");
            }
            out.push('\n');
            if fresh && setup.session.is_none() && height >= 12 {
                let prompt = if width >= 33 {
                    "What should we build?"
                } else {
                    "Start a task"
                };
                let left = width.saturating_sub(prompt.len()) / 2;
                let _ = writeln!(out, "\n{bold}{:left$}{prompt}{end}", "");
                let hint = if matches!(setup.provider, Route::ChatGpt)
                    && self.limits.bare
                    && setup.account.is_none()
                {
                    "/show  Select a profile"
                } else if matches!(setup.provider, Route::ChatGpt) && width >= 48 {
                    "/login  ChatGPT or Bedrock    /help  Guide"
                } else if matches!(setup.provider, Route::ChatGpt) {
                    "/login  Sign in"
                } else {
                    "/help  Quick guide"
                };
                let left = width.saturating_sub(hint.len()) / 2;
                let _ = writeln!(out, "{dim}{:left$}{hint}{end}\n", "");
            }
        } else {
            let _ = writeln!(out, " {bold}NymCode{end}");
        }
        print!("{out}");
        if let Some(profile) = profile {
            println!("{profile}");
        }
        // Explicit access, execution and spending choices stay visible.
        if !fresh
            || setup.session.is_some()
            || self.limits.policy_id.is_some()
            || setup.allow_metered
            || setup.bedrock_budget.is_some()
            || self.limits.fail_fast
            || setup.addons.summary().is_some()
        {
            self.show();
        }
    }

    pub(super) fn quick_help(&self) {
        let color = std::env::var_os("NO_COLOR").is_none();
        let (accent, bold, end) = if color {
            ("\x1b[1;38;5;75m", "\x1b[1m", "\x1b[0m")
        } else {
            ("", "", "")
        };
        let narrow = terminal::size().0 < 57;
        let mut text = format!("\n  {bold}Working with NymCode{end}\n");
        if self.offer_preview("") {
            if narrow {
                text.push_str("  Start with a question or a task.\n");
            } else {
                text.push_str(
                    "  Describe what you need. Trust this project once to keep chatting.\n",
                );
                text.push_str("  Try “Fix the duplicate email on retry.”\n");
            }
        } else {
            text.push_str("  Describe what you need from the selected files.\n");
        }
        text.push('\n');
        let mut row = |name: &str, hint: &str, compact: &str| {
            let _ = writeln!(
                text,
                "  {accent}{name:<16}{end}{}",
                if narrow { compact } else { hint }
            );
        };
        if matches!(self.setup.provider, Route::ChatGpt | Route::Bedrock) {
            row("/login", "ChatGPT or Amazon Bedrock", "Sign in");
            row("/bedrock", "AWS profile or Bedrock API key", "AWS");
            row("/openai", "Sign in with your ChatGPT plan", "ChatGPT");
        }
        row("/permissions", "Change access for this chat", "Permissions");
        row("/untrust", "Forget project trust", "Forget trust");
        row(
            "/review",
            "Inspect the diff and test results",
            "Diff and tests",
        );
        row("/sessions", "Browse saved sessions", "Saved sessions");
        row("/edit", "Recall your previous request", "Recall request");
        row(
            "/show",
            "Check access, model and limits",
            "Access and limits",
        );
        row(
            "/help all",
            "Show every command and its arguments",
            "All commands",
        );
        row("/tools", "Inspect add-ons and available tools", "Add-ons");
        row("/statusline", "Customize the bottom bar", "Bottom bar");
        row("/status", "View usage and limits", "Usage");
        row("/exit", "Leave NymCode", "Quit");
        println!("{text}");
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn labels_fit_and_cannot_reposition_the_terminal() {
        assert_eq!(label("drawer", 6), "drawer");
        assert_eq!(label("drawer", 5), "draw…");
        assert_eq!(label("名字", 3), "名…");
        assert_eq!(label("a界", 2), "a…");
        for s in [
            "a\nb",
            "a\tb",
            "a\u{2028}b",
            "a\u{1b}[K",
            "sk-aaaaaaaaaaaaaaaaaaaaaaa",
        ] {
            assert_eq!(label(s, 34), "…");
        }
        assert_eq!(project(Path::new("src/sketch"), 6), "sketch");
    }
}
