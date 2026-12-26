//! First paint is local. A route label describes configuration, never a
//! successful login. No credential lookup or repository walk on startup.
use super::{Route, Session, chatgpt, terminal};
use std::{fmt::Write, path::Path};

const VERSION: &str = env!("CARGO_PKG_VERSION");

fn label(value: &str, room: usize) -> String {
    if value.contains(['\r', '\n', '\t', '\u{2028}', '\u{2029}'])
        || bolt_core::safe_text(value).is_err()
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

fn project(base: &Path, width: usize) -> String {
    let cwd = if base == Path::new(".") {
        std::env::current_dir().ok()
    } else {
        None
    };
    let base = cwd.as_deref().unwrap_or(base);
    let name = base.file_name().unwrap_or_else(|| base.as_os_str());
    label(&name.to_string_lossy(), width)
}

impl Session {
    pub(super) fn welcome(&self, color: bool, profile: Option<&str>) {
        let (width, height) = terminal::size();
        let (accent, light, strong, dim, end) = if color {
            (
                "\x1b[1;38;5;209m",
                "\x1b[38;5;216m",
                "\x1b[1m",
                "\x1b[2m",
                "\x1b[0m",
            )
        } else {
            ("", "", "", "", "")
        };
        let setup = &self.setup;
        let chat = matches!(setup.provider, Route::ChatGpt);
        let provider = match setup.provider {
            Route::ChatGpt => "ChatGPT",
            Route::Local => "Local model",
            Route::Codex => "Codex CLI",
            Route::Bedrock => "Amazon Bedrock",
            Route::Session => "Session",
        };
        let model = setup.model.as_deref().unwrap_or(if chat {
            chatgpt::DEFAULT_MODEL
        } else {
            "default"
        });
        let fresh = self.offer_preview("");
        let mut out = String::with_capacity(440);
        if height < 9 || width < 26 {
            let _ = writeln!(out, " {accent}Bolt{end}  {dim}{provider}{end}");
        } else {
            let available = width.saturating_sub(11).min(100);
            let mut route = provider.to_owned();
            if available > provider.len() + 6 {
                route.push_str(" · ");
                route.push_str(&label(model, available - provider.len() - 3));
            }
            let scope = if available > 40 && fresh {
                "  ·  private patches"
            } else {
                ""
            };
            let folder = project(&setup.scope.base, available - scope.chars().count());
            if height >= 14 {
                out.push('\n');
            }
            let _ = write!(out, "  {light} ▗▄█▀{end}   {strong}Bolt{end}");
            if available >= VERSION.len() + 7 {
                let _ = write!(out, "  {dim}v{VERSION}{end}");
            }
            let _ = write!(
                out,
                "\n  {accent}▟██▛ {end}   {route}\n  {accent} ▝▛  {end}   {dim}{folder}{scope}{end}\n"
            );
            if height >= 12 && fresh {
                if height >= 14 {
                    out.push('\n');
                }
                if chat && self.limits.bare && setup.account.is_none() {
                    let _ = writeln!(out, "  {dim}No profile  ·  /show{end}");
                } else if chat {
                    let _ = write!(out, "  {light}/login{end} {dim}sign in{end}");
                    if width >= 39 {
                        let _ = write!(out, "    {light}/help{end} {dim}get started{end}");
                    }
                    out.push('\n');
                } else {
                    let _ = writeln!(out, "  {light}/help{end} {dim}get started{end}");
                }
            }
        }
        print!("{out}");
        if let Some(profile) = profile {
            println!("{profile}");
        }
        // Explicit access, execution and spending choices stay visible.
        if !fresh
            || self.limits.policy_id.is_some()
            || setup.allow_metered
            || setup.local_profile.is_some()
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
            ("\x1b[1;38;5;209m", "\x1b[1m", "\x1b[0m")
        } else {
            ("", "", "")
        };
        let narrow = terminal::size().0 < 57;
        let mut text = format!("\n  {bold}Working with Bolt{end}\n");
        if self.offer_preview("") {
            if narrow {
                text.push_str("  Start with a question or a task.\n");
            } else {
                text.push_str("  Describe the outcome. Review the files before Bolt starts.\n");
                text.push_str("  Try “Fix the duplicate email on retry.”\n");
            }
        } else {
            text.push_str("  Ask about your selected files.\n");
        }
        text.push('\n');
        let mut row = |name: &str, hint: &str, compact: &str| {
            let _ = writeln!(
                text,
                "  {accent}{name:<12}{end}{}",
                if narrow { compact } else { hint }
            );
        };
        if matches!(self.setup.provider, Route::ChatGpt) {
            row("/login", "Sign in with ChatGPT", "Sign in");
        }
        row(
            "/ask",
            "Investigate with read-only access",
            "Ask a question",
        );
        row("/fix", "Work on a private patch", "Private patch");
        row(
            "/review",
            "Inspect the diff and test results",
            "Diff and tests",
        );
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
        row("/exit", "Leave Bolt", "Quit");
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
