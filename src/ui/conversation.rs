//! Native scrollback for chat. Only approved *display* repetition can be
//! suppressed. Every outcome, evidence record and request stays intact.
use super::{Receipt, Status, Ui, Value, printable};
use std::fmt::Write;

#[derive(PartialEq, Eq, Clone, Copy)]
pub(super) enum Chat {
    Off,
    Plain,
    Inline,
    Reviewed,
}

/// Only collapse identical canonical old/new paths in a one-file preview.
/// A rename, creation, deletion or unfamiliar header keeps both lines.
pub(super) fn same_file_header(patch: &str) -> Option<(&str, &str)> {
    let (old, tail) = patch.strip_prefix("--- a/")?.split_once('\n')?;
    let (new, rest) = tail.strip_prefix("+++ b/")?.split_once('\n')?;
    (old == new
        && !old.is_empty()
        && old.len() <= 120
        && rest.starts_with("@@ ")
        && !rest.contains("\n--- "))
    .then_some((old, rest))
}

impl Ui {
    pub(crate) fn in_chat(&self) -> bool {
        self.chat != Chat::Off
    }

    pub(crate) fn inline(&self) -> bool {
        matches!(self.chat, Chat::Inline | Chat::Reviewed)
    }

    /// Only use the compact transcript for a reviewed request or a checked
    /// project grant. Explicit integrations retain their full disclosure.
    pub(crate) fn previewed(&mut self, r: &Receipt, project: bool) {
        if (self.inline() || (project && self.chat == Chat::Plain))
            && (r.local.is_some() || r.chatgpt.is_some())
            && r.addons.is_none()
            && r.parent.is_none()
            && r.recipe.is_none()
            && !r.limits.no_history
            && !r.limits.group_launcher
            && !r.limits.task_launcher
            && !r.limits.fail_fast
            && !r.explain_change
            && r.limits.pool_mib.is_none()
        {
            self.chat = Chat::Reviewed;
        }
    }

    pub(super) fn starting(&self) -> String {
        format!(
            "\n  {}  {}    {}",
            self.style("●", "38;5;75"),
            self.style("Working", "1"),
            self.style("Ctrl+C to stop", "2")
        )
    }

    pub(crate) fn activity(&self, op: &str, payload: &Value) -> String {
        if let Some(reason) = payload.get("rejected") {
            let msg = reason
                .as_str()
                .map_or_else(|| reason.to_string(), str::to_owned);
            return format!(
                "  {}  {} · {}",
                self.style("!", "1;33"),
                printable(op),
                printable(&msg)
            );
        }
        if op == "change" {
            // seal() emitted the exact private revision and patch size.
            return String::new();
        }
        let name = match op {
            "inspect" if payload["path"].is_string() => "Read",
            "inspect" => "Inspected source",
            "discover" => "Looked up a tool",
            "run" if payload["sandboxed"] == true => {
                return format!(
                    "  {}  Guest exited  {}  ·  unverified",
                    self.style("•", "38;5;75"),
                    payload["code"]
                );
            }
            "run" if payload["host"] == true => {
                if payload["success"] == true {
                    "Command finished"
                } else {
                    "Command failed"
                }
            }
            "run" => "Check result",
            _ => op,
        };
        let mut line = format!(
            "  {}  {}",
            self.style("•", "38;5;75"),
            self.style(name, "1")
        );
        if let Some(path) = payload["path"].as_str() {
            let _ = write!(line, "  {}", printable(path));
        }
        line
    }

    pub(super) fn progress_line(&self, op: &str, meta: &Value, text: &str) -> String {
        if matches!(op, "sandbox_restore" | "private_edit" | "sandbox_review") {
            return printable(text);
        }
        if matches!(op, "decision" | "change") && self.chat == Chat::Reviewed {
            // No repeated request packet logs in the transcript. Cost and
            // actual request counts appear in /why.
            return String::new();
        }
        if op == "change"
            && let Some(bytes) = meta["patch_bytes"].as_u64()
        {
            return format!(
                "  {}  {}  {bytes} bytes",
                self.style("•", "38;5;75"),
                self.style("Edited private copy", "1")
            );
        }
        let name = match op {
            "decision" => "Model",
            "baseline" => "Reproducing",
            "required" => "Testing",
            "evidence" => "Result",
            "retained" => "Saved",
            "behavior" => "Behavior",
            _ => op,
        };
        format!(
            "  {}  {}  {}",
            self.style("•", "38;5;75"),
            self.style(name, "1"),
            printable(text)
        )
    }

    pub(super) fn outcome_heading(&self, r: &Receipt) -> String {
        if r.status == Status::Answered {
            return format!(
                "\n  {}  {}",
                self.style("◈", "38;5;75"),
                self.style("NymCode", "1")
            );
        }
        let (mark, ink) = match r.status {
            Status::Verified | Status::Answered => ("✓", "1;32"),
            Status::Failed | Status::Unresolved => ("×", "1;31"),
            _ => ("!", "1;33"),
        };
        let title = if r.status == Status::Partial && r.sandbox.is_some() {
            "Sandboxed · unverified"
        } else if r.status == Status::Partial && r.host_commands.is_some_and(|n| n > 0) {
            "Host commands · unchecked"
        } else if r.status == Status::Partial && !r.patch.is_empty() && r.frozen.is_none() {
            "Unverified patch"
        } else {
            r.status.title()
        };
        format!(
            "\n  {}  {}   {} {}",
            self.style("◈", "38;5;75"),
            self.style("NymCode", "1"),
            self.style(mark, ink),
            self.style(title, ink)
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn a_compact_preview_must_not_hide_a_path_change() {
        let body = "@@ -1 +1 @@\n-a\n+b\n";
        let patch = format!("--- a/test.py\n+++ b/test.py\n{body}");
        assert_eq!(same_file_header(&patch), Some(("test.py", body)));
        for bad in [
            patch.replacen("test.py", "old.py", 1),
            patch.replacen("a/test.py", "/dev/null", 1),
            patch.repeat(2),
        ] {
            assert_eq!(same_file_header(&bad), None);
        }
    }

    #[test]
    fn inline_history_has_one_edit_record_but_always_shows_rejections() {
        let ui = Ui::chat(false, None);
        assert!(ui.inline());
        assert_eq!(ui.activity("change", &json!({})), "");
        assert!(
            ui.activity("change", &json!({"rejected":"stale"}))
                .contains("stale")
        );
        assert!(
            ui.progress_line("change", &json!({"patch_bytes":27}), "")
                .contains("27 bytes")
        );
        assert!(
            !ui.activity("inspect", &json!({"path":"bad\u{1b}[J"}))
                .contains("\x1b[J")
        );
        assert!(!Ui::chat(true, None).inline());
        assert!(!Ui::new(false, false).inline());
    }
}
