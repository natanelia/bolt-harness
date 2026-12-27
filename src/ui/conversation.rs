//! Native scrollback for chat. Only approved *display* repetition can be
//! suppressed. Every outcome, evidence record and request stays intact.
use super::{Receipt, Status, Ui, Value, printable, short};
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
    pub(crate) fn inline(&self) -> bool {
        matches!(self.chat, Chat::Inline | Chat::Reviewed)
    }

    /// The signed-off preview already showed the exact files, model, budget,
    /// limits and ownership boundary. Never infer this from typed input.
    pub(crate) fn previewed(&mut self, r: &Receipt) {
        if self.inline()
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

    pub(super) fn starting(&self, r: &Receipt, selection: &Value) -> String {
        let action = match r.intent.as_str() {
            "ask" => "Investigating",
            "chat" => "Working",
            _ => "Working on a private copy",
        };
        let mut out = format!(
            "  {}  {}    {}",
            self.style("●", "38;5;75"),
            self.style(action, "1"),
            self.style("Ctrl+C to stop", "2")
        );
        if let Some(boundary) = selection["sandbox"].as_str() {
            let _ = write!(out, "\n     {}", printable(boundary));
        }
        if let Some(frozen) = &r.frozen {
            let _ = write!(
                out,
                "\n     Required checks · {} · {}",
                short(&frozen.id),
                printable(frozen.plan.limitation())
            );
        }
        if let Some(s) = &r.session {
            let _ = write!(out, "\n     Session {} · turn {}", s.id, s.turn);
        }
        out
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
        if op == "decision" && self.chat == Chat::Reviewed {
            // No repeated request packet logs in the transcript. Cost and
            // actual request counts appear on the result and in /why.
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
        let (mark, ink) = match r.status {
            Status::Verified | Status::Answered => ("✓", "1;32"),
            Status::Failed | Status::Unresolved => ("×", "1;31"),
            _ => ("!", "1;33"),
        };
        let title = if r.status == Status::Partial && !r.patch.is_empty() && r.frozen.is_none() {
            "Unverified patch"
        } else {
            r.status.title()
        };
        format!(
            "\n  {}  {}   {} {}",
            self.style("◈", "38;5;75"),
            self.style("Bolt", "1"),
            self.style(mark, ink),
            self.style(title, ink)
        )
    }

    pub(super) fn economics(&self, r: &Receipt) -> String {
        let u = &r.usage;
        let mut out = format!("{:.3} s", r.elapsed_us as f64 / 1e6);
        let (n, cost) = if r.local.is_some() {
            (u.local_requests, "local compute cost unknown")
        } else {
            (u.chatgpt_requests, "ChatGPT billing unknown")
        };
        let _ = write!(out, " · {n} request{}", if n == 1 { "" } else { "s" });
        if u.reported_turns > 0 && (u.input_tokens > 0 || u.output_tokens > 0) {
            let _ = write!(
                out,
                " · {} in / {} out tokens",
                u.input_tokens, u.output_tokens
            );
        }
        if u.attempts() != u64::from(u.reported_turns) {
            let _ = write!(
                out,
                " · usage reported for {}/{}",
                u.reported_turns,
                u.attempts()
            );
        }
        let _ = write!(out, " · {cost}");
        out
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
