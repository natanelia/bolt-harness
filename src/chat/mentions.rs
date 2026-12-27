//! Turn a developer's exact file reference into an ordinary first inspect.
//! Resolve against the sealed roster only, never against the host filesystem.
use super::{Problem, Result, Scope, source};
use crate::edit::Focus;

fn reference(word: &str) -> &str {
    word.trim_end_matches(['.', ',', ';', '!', '?', ')', ']'])
        .trim_matches(['\u{60}', '\'', '"'])
}

fn wants_file(goal: &str) -> Option<&str> {
    let mut words = goal.split_ascii_whitespace();
    let mut verb = words.next()?;
    if verb.eq_ignore_ascii_case("please") {
        verb = words.next()?;
    }
    if !verb.eq_ignore_ascii_case("read") && !verb.eq_ignore_ascii_case("inspect") {
        return None;
    }
    Some(reference(words.next()?))
}

/// A short explicit instruction can skip choosing which file to open. For
/// a longer file, allow selection of an excerpt by the model as usual.
fn read_first(scope: &Scope, goal: &str) -> Option<String> {
    let name = wants_file(goal)?;
    let relative = name.strip_prefix("./").unwrap_or(name);
    let path = if relative.starts_with('/') {
        relative
            .strip_prefix(scope.root.to_str()?)?
            .strip_prefix('/')?
    } else {
        relative
    };
    let entry = scope.entries.get(path)?;
    (entry.manifest.present && entry.manifest.bytes <= 4096 && !path.contains(','))
        .then(|| path.to_owned())
}

/// A bare @scope/package, handle or email is ordinary text. Unknown names
/// are never guessed. An explicit @./ prefix requires an exact match.
pub(super) fn selected(scope: &Scope, goal: &str) -> Result<Option<String>> {
    let mut names = Vec::new();
    for word in goal.split_ascii_whitespace() {
        let Some(target) = reference(word).strip_prefix('@') else {
            continue;
        };
        let raw = target.strip_prefix("./").unwrap_or(target);
        let name = raw.split_once(':').map_or(raw, |(path, _)| path);
        if !scope.entries.contains_key(name) {
            if target.starts_with("./") || target.starts_with("../") || target.starts_with('/') {
                return Err(Problem::blocked(
                    "Use @./ followed by an exact approved project file. Nothing was sent.",
                ));
            }
            continue;
        }
        if !names.contains(&raw) {
            if names.len() == 8 {
                return Err(Problem::blocked(
                    "Choose up to eight exact references per message.",
                ));
            }
            names.push(raw);
        }
    }
    if names.is_empty() {
        return Ok(read_first(scope, goal));
    }
    let raw = names.join(",");
    source::safe_text(&raw)?;
    let selection = Focus::parse(&raw)?;
    if !selection.approved(scope) {
        return Err(Problem::blocked(
            "Every file reference must be in the approved project.",
        ));
    }
    Ok(Some(raw))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    #[test]
    fn first_view_never_expands_the_sealed_selection_or_guesses_by_suffix() {
        let dir = tempfile::tempdir().unwrap();
        let root = dir.path();
        fs::create_dir(root.join("lib")).unwrap();
        fs::write(root.join("lib/a.py"), "print(1)\nprint(2)\n").unwrap();
        fs::write(root.join("lib/b.py"), "print(2)\n").unwrap();
        fs::write(root.join("long.py"), "x".repeat(4097)).unwrap();
        let mut files = source::Approval::default();
        files.add("context", ".").unwrap();
        let (scope, _) = Scope::seal(root, &files).unwrap();
        let view = |text| selected(&scope, text).unwrap();
        for plain in [
            "Read a.py",
            "Read /lib/a.py",
            "Read ./lib/../lib/a.py",
            "Read long.py",
            "Do not read lib/a.py",
            "Explain package @npm/name",
            "user@lib/a.py",
            "Inspect lib/a.pyx",
            "Inspect LIB/a.py",
        ] {
            assert_eq!(view(plain), None);
        }
        for explicit in [
            "read lib/a.py.",
            "Please inspect ./lib/a.py",
            "read 'lib/a.py' and explain it",
            "Where is @lib/a.py?",
            "Use @./lib/a.py and @lib/a.py",
        ] {
            assert_eq!(view(explicit).as_deref(), Some("lib/a.py"));
        }
        let absolute = format!("Read {}/lib/a.py", scope.root.display());
        assert_eq!(view(&absolute).as_deref(), Some("lib/a.py"));
        assert_eq!(
            view("@lib/b.py @lib/a.py").as_deref(),
            Some("lib/b.py,lib/a.py")
        );
        assert_eq!(view("Why @lib/a.py:2?").as_deref(), Some("lib/a.py:2"));
        for bad in [
            "@../a.py",
            "@./absent.py",
            "@/etc/hosts",
            "@lib/a.py:0",
            "@lib/a.py:2 @lib/b.py",
        ] {
            assert!(selected(&scope, bad).is_err(), "{bad}");
        }
    }
}
