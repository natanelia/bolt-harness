//! Optional observation for guided help or one recovery after a failed lookup.
//! This is a lexical hint. Never infer intent, a value or a change from it.
use crate::{edit::LineRange, source::Files, store::Receipt};
use memchr::{memchr_iter, memmem::Finder};

pub(crate) fn requested(r: &Receipt, goal: &str, contextual: bool) -> Option<String> {
    if contextual || r.limits.help_level != super::Level::Guided {
        return None;
    }
    eligible(r, goal).map(str::to_owned)
}

/// This is considered only if a subsequent decision already fits the
/// request. Use the developer's current request, never a model query.
pub(crate) fn recovery<'a>(r: &Receipt, goal: &'a str) -> Option<&'a str> {
    if !r.limits.help_level.auto()
        || r.usage.edits != 0
        || r.usage.coaching.is_some()
        || r.revision != r.scope.revision
        || !r.usage.help.last().is_some_and(|note| {
            note.decision == r.usage.decisions
                && note.revision == r.revision
                && note.action == super::Action::NoNextRequest
                && matches!(
                    note.reason,
                    super::Reason::InvalidRequest | super::Reason::RepeatedLookup
                )
        })
    {
        return None;
    }
    eligible(r, goal)
}

fn eligible<'a>(r: &Receipt, goal: &'a str) -> Option<&'a str> {
    if !super::adaptive(r)
        || !r.scope.inventory.project
        || !matches!(r.intent.as_str(), "ask" | "chat")
        || !r.pins.is_empty()
        || r.recipe.is_some()
        || r.parent.is_some()
        || r.session.is_some()
        || r.follow.is_some()
    {
        return None;
    }
    identifier(goal)
}

fn identifier(goal: &str) -> Option<&str> {
    // An explicit backtick pair is preferable to guessing. Skip compound
    // code, paths, escaped markup and multiple independent mentions.
    if goal.contains(['/', '\\', '@']) {
        return None;
    }
    let valid = |s: &str| {
        (1..=64).contains(&s.len())
            && s.as_bytes()[0].is_ascii_alphabetic()
            && s.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')
    };
    if let Some((_, tail)) = goal.split_once('`') {
        let (name, rest) = tail.split_once('`')?;
        return (valid(name) && !rest.contains('`')).then_some(name);
    }
    let mut selected = None;
    for name in goal.split(|c: char| c != '_' && !c.is_alphanumeric()) {
        if name.len() < 3 || !valid(name) {
            continue;
        }
        let letters = name.as_bytes();
        let looks_like_code = name.contains('_')
            || letters.iter().all(u8::is_ascii_uppercase)
            || letters
                .windows(2)
                .any(|pair| pair[0].is_ascii_lowercase() && pair[1].is_ascii_uppercase());
        if looks_like_code && selected.replace(name).is_some_and(|old| old != name) {
            return None;
        }
    }
    selected
}

// A complete line that resembles a definition. This is intentionally much
// narrower than a language parser. The normal tools handle everything else.
fn resembles_definition(prefix: &str, suffix: &str) -> bool {
    if !prefix.is_empty() && !prefix.ends_with(char::is_whitespace) {
        return false;
    }
    let tail = suffix.trim_start();
    match prefix.trim() {
        "" | "let" | "const" | "var" | "export const" | "export let" | "export var" | "type"
        | "export type" => {
            tail.starts_with('=') && !tail.starts_with("==") && !tail.starts_with("=>")
        }
        "def"
        | "async def"
        | "function"
        | "export function"
        | "async function"
        | "export async function" => tail.starts_with('('),
        "class" | "export class" | "interface" | "export interface" => {
            tail.starts_with([':', '(', '{'])
        }
        _ => false,
    }
}

pub(crate) fn locate(files: &Files, name: &str) -> Option<LineRange> {
    if name.is_empty() || !name.is_ascii() {
        return None;
    }
    let pattern = Finder::new(name.as_bytes());
    let mut hit = None;
    for (path, text) in files {
        let Some(index) = pattern.find(text.as_bytes()) else {
            continue;
        };
        // Count overlapping matches and references in other languages too.
        // Discard an ambiguous hint before allocating a span or observation.
        if hit.is_some() || pattern.find(&text.as_bytes()[index + 1..]).is_some() {
            return None;
        }
        hit = Some((path, text, index));
    }
    let (path, text, index) = hit?;
    if path.len() > 256
        || !matches!(
            path.rsplit_once('.')?.1,
            "py" | "pyi" | "ts" | "tsx" | "cts" | "mts" | "js" | "jsx" | "cjs" | "mjs"
        )
    {
        return None;
    }
    let from = text[..index].rfind('\n').map_or(0, |p| p + 1);
    let end = text[index..]
        .find('\n')
        .map_or(text.len(), |p| index + p + 1);
    if end - from > 1024
        || !resembles_definition(&text[from..index], &text[index + name.len()..end])
    {
        return None;
    }
    let line = 1 + memchr_iter(b'\n', &text.as_bytes()[..from]).count();
    Some(LineRange {
        path: path.clone(),
        start: line,
        end: line,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_one_code_like_name() {
        for (goal, expected) in [
            ("Where is `size`?", "size"),
            ("Set LOADER to 32", "LOADER"),
            ("What is min_rows? Cite min_rows.", "min_rows"),
            ("Change the retryDelay from 1 to 5", "retryDelay"),
        ] {
            assert_eq!(identifier(goal), Some(expected));
        }
        for goal in [
            "",
            "Set it to 99",
            "`x` and `y`",
            "`beta",
            "`α`",
            "a_b and a_c",
            "@a_b",
            "Explain my/FILE",
            "`with spaces`",
            "αLOADER",
            "GET and POST",
            "R2",
            "``",
        ] {
            assert_eq!(identifier(goal), None, "{goal}");
        }
    }

    #[test]
    fn exact_line_without_granting_a_span_on_a_miss() {
        let files = |body: &str| Files::from([("path.py".into(), body.into())]);
        for body in [
            "# π\r\n\r\nBUDGET = 64\r\n",
            "\n\nasync def BUDGET():",
            "\n\nclass BUDGET:",
        ] {
            let got = locate(&files(body), "BUDGET").unwrap();
            assert_eq!((got.path.as_str(), got.start, got.end), ("path.py", 3, 3));
        }
        for body in [
            "other = 1",
            "BUDGET=0\nBUDGET=1",
            "# BUDGET=0",
            "x = 'BUDGET'",
            "if BUDGET == 0:",
            "BUDGET == 0",
            "constBUDGET=4",
            "BUDGET_SIZE=3",
            "MY_BUDGET=23",
            "BUDGET => 5",
        ] {
            assert!(locate(&files(body), "BUDGET").is_none(), "{body}");
        }
        assert!(locate(&files("aaaa=1"), "aaa").is_none());
        assert!(locate(&files(&format!("BUDGET={}", "0".repeat(1018))), "BUDGET").is_none());
        let mut project = Files::from([("api.ts".into(), "export const retryDelay=3;".into())]);
        assert!(locate(&project, "retryDelay").is_some());
        project.insert("context.md".into(), "Uses retryDelay".into());
        assert!(locate(&project, "retryDelay").is_none());
        project.remove("api.ts");
        project.insert("context.md".into(), "retryDelay = 3".into());
        assert!(locate(&project, "retryDelay").is_none());
    }
}
