//! Slash command discovery. Display order is the ranking. The editor may
//! borrow and prefix-filter these rows. Only chat dispatch interprets input.
pub(super) static PROVIDERS: &[(&str, &str)] = &[
    ("bedrock", "Amazon Bedrock · AWS profile or API key"),
    ("openai", "OpenAI · ChatGPT plan"),
];

pub(super) static COMMANDS: &[(&str, &str)] = &[
    ("login", "Sign in with ChatGPT or Amazon Bedrock"),
    ("help", "Show commands and examples"),
    ("fix", "Request a change"),
    ("review", "Inspect changes and test results"),
    ("clear", "Reset file access, checks and add-ons"),
    ("bedrock", "Sign in to Amazon Bedrock"),
    ("openai", "Sign in to OpenAI with ChatGPT"),
    #[cfg(target_os = "macos")]
    ("update", "Check for a Mac update · on, off or install"),
    ("statusline", "Customize the bottom bar"),
    ("status", "See model, access, limits and usage"),
    ("ask", "Ask a read-only question"),
    ("edit", "Recall your previous request"),
    ("show", "See permissions, model and limits"),
    ("find", "Search selected code for text"),
    ("view", "Read a file or specific lines"),
    ("files", "List files in a selected folder"),
    ("more", "Show the next page"),
    ("read", "Allow reading one file"),
    ("file", "Allow private edits to one file"),
    ("context", "Allow reading a folder"),
    ("scope", "Allow private edits in a folder"),
    ("pick", "Narrow a folder to specific files"),
    ("glob", "Filter a folder by path or name"),
    ("focus", "Choose which lines NymCode reads first"),
    ("focus-query", "Search first on the next request"),
    ("find-all", "Search for up to four terms"),
    ("follow", "Reopen cited code on the next turn"),
    ("require", "Pin the latest local scan"),
    ("create", "Allow a new file in the private copy"),
    ("delete", "Allow removal in the private copy"),
    ("test", "Select a failing test for the fix"),
    ("checks", "Show or clear selected checks"),
    ("regression", "Add a test that must keep passing"),
    ("contract", "Select a JSON file of expected cases"),
    ("witness", "See which outcome needs your input"),
    ("expect", "Give the expected outcome as JSON"),
    ("fail-fast", "Set when to stop a failing test run"),
    ("why", "See the evidence and time spent"),
    ("learning", "Manage routines for repeated questions"),
    ("cache", "See prompt reuse and cache writes"),
    ("preview", "See what applying a patch would do"),
    ("accept", "Record approval without applying"),
    ("revise", "Record that a patch needs changes"),
    ("reject", "Record a rejected patch"),
    ("export", "Save a verified patch and its inverse"),
    ("tasks", "List recent tasks"),
    ("resume", "Select unfinished work to continue"),
    ("history", "List saved private revisions"),
    ("rewind", "Select an earlier private revision"),
    ("fork", "Start from a saved private patch"),
    ("base", "Select working files for the next fix"),
    ("session", "Inspect, start or open a saved session"),
    ("sessions", "List sessions for this project"),
    ("tools", "List add-ons and extension tools"),
    ("addons", "Show or clear all add-ons"),
    ("skill", "Add guidance from a SKILL.md file"),
    ("skills", "Show or clear selected skills"),
    ("extension", "Add a read-only tool pack"),
    ("extensions", "Show or clear selected tool packs"),
    ("mcp", "Show or remove the selected MCP tool"),
    ("code-mode", "Turn read-only programs on or off"),
    ("suggest", "Show a reviewed suggestion"),
    ("permissions", "Change access for this chat"),
    ("project", "Change the working folder"),
    ("logout", "Remove the Bedrock sign-in"),
    ("untrust", "Forget project trust"),
    ("forget", "Clear prompts or revoke a suggestion"),
    ("doctor", "Check local setup without going online"),
    ("help-level", "Choose how much guidance to show"),
    ("stop", "Cancel active work"),
    ("exit", "Leave NymCode"),
    ("explain", "Show task evidence and timing"),
    ("quit", "Leave NymCode"),
];

#[cfg(test)]
mod tests {
    use super::{COMMANDS, PROVIDERS};
    use crate::chat::{GUIDE, split};
    use std::collections::BTreeSet;

    #[test]
    fn provider_suggestions_are_also_commands() {
        for &(name, _) in PROVIDERS {
            assert!(COMMANDS.iter().any(|row| row.0 == name));
            assert!(crate::chat::login::Request::parse(name).is_ok());
        }
    }

    #[test]
    fn rows_are_unique_displayable_command_tokens() {
        let mut seen = BTreeSet::new();
        for &(name, hint) in COMMANDS {
            assert!(seen.insert(name), "duplicate /{name}");
            assert!((1..=12).contains(&name.len()));
            assert!(
                name.split('-').all(|word| {
                    !word.is_empty() && word.bytes().all(|b| b.is_ascii_lowercase())
                })
            );
            assert!((1..=40).contains(&hint.len()) && hint.trim() == hint);
            assert!(hint.bytes().all(|b| b.is_ascii_graphic() || b == b' '));
            assert_eq!(split(&format!("/{name}")), (name, ""));
        }
    }

    #[test]
    fn names_match_help_and_supported_shortcuts_exactly() {
        let mut names: BTreeSet<_> = GUIDE
            .split_whitespace()
            .filter_map(|word| word.strip_prefix('/'))
            .collect();
        // The guide omits its own command, local diagnostics and two aliases.
        names.extend(["help", "doctor", "explain", "quit"]);
        assert_eq!(
            COMMANDS.iter().map(|row| row.0).collect::<BTreeSet<_>>(),
            names
        );
        assert!(
            COMMANDS
                .iter()
                .take(5)
                .map(|row| row.0)
                .eq(["login", "help", "fix", "review", "clear"])
        );
    }
}
