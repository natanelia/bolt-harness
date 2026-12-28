//! Turn a developer's exact file reference into an ordinary first inspect.
//! Resolve against the sealed roster only, never against the host filesystem.
use super::{Problem, Result, Scope, source};
use crate::edit::{Focus, LineRange, line_bounds};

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
    fn a_folder_search_needs_both_a_location_and_a_literal() {
        for (raw, folder, words) in [
            ("@../billing rate", "../billing", "rate"),
            (
                r#"@"/tmp/other folder" ["first","next"]"#,
                "/tmp/other folder",
                r#"["first","next"]"#,
            ),
            ("@~/a\tone\ntwo", "~/a", "one\ntwo"),
            ("@./src --literal", "./src", "--literal"),
        ] {
            assert_eq!(folder_search(raw).unwrap(), Some((folder, words)));
        }
        for literal in [
            "@org/name foo",
            "email@../foo word",
            "@deprecated",
            "--parallel []",
            r#"["@../shop rate"]"#,
        ] {
            assert!(folder_search(literal).unwrap().is_none());
        }
        for bad in [
            "@../shop",
            "@../shop  ",
            "@../shop\nrate",
            r#"@"../shop name"rate"#,
            r#"@"../shop name rate"#,
        ] {
            assert!(folder_search(bad).is_err(), "{bad}");
        }
    }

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

/// Exact line numbers mean the same thing in a local preview and a
/// first-turn reference. Keep the drive letter when the host is Windows.
fn sandbox_lines(selector: &str) -> Option<(&str, usize, usize)> {
    match selector.rsplit_once(':') {
        Some((drive, rest))
            if cfg!(windows)
                && drive.len() == 1
                && drive.as_bytes()[0].is_ascii_alphabetic()
                && rest.starts_with(['/', '\\']) =>
        {
            Some((selector, 1, 0))
        }
        Some((path, lines)) => {
            let (start, end) = line_bounds(lines)?;
            (!path.is_empty() && end >= start && end - start < 200).then_some((path, start, end))
        }
        None => Some((selector, 1, 0)),
    }
}

/// A bare literal stays a literal. Recognize only an explicit path followed
/// by a separate search term. The JSON form can still quote any literal.
pub(super) fn folder_search(arg: &str) -> Result<Option<(&str, &str)>> {
    let Some(marked) = arg.strip_prefix('@') else {
        return Ok(None);
    };
    let quoted = marked.strip_prefix('"');
    let raw = quoted.unwrap_or(marked);
    let drive = cfg!(windows)
        && raw.as_bytes().first().is_some_and(u8::is_ascii_alphabetic)
        && raw.as_bytes().get(1..3) == Some(b":/");
    if !(drive
        || raw.starts_with("./")
        || raw.starts_with("../")
        || raw.starts_with('/')
        || raw.starts_with("~/"))
    {
        return Ok(None);
    }
    let invalid =
        || Problem::blocked("Use a folder and search term, such as /find @../billing rate.");
    let (folder, tail) = if quoted.is_some() {
        raw.split_once('"').ok_or_else(invalid)?
    } else {
        raw.split_at(raw.find(char::is_whitespace).ok_or_else(invalid)?)
    };
    if !tail.starts_with([' ', '\t'])
        || tail.trim().is_empty()
        || folder.contains(['\n', '\r', '"'])
    {
        return Err(invalid());
    }
    Ok(Some((folder, tail.trim_start())))
}

/// /view accepts one name. With or without an @ sigil it stays local.
/// Do not use the prose parser here. It skips text outside the references.
pub(super) fn preview_range(name: &str) -> Result<LineRange> {
    let invalid = || {
        Problem::blocked(
            "Use /view with one file and up to 200 lines, such as /view ../lib/a.py:2-5.",
        )
    };
    let raw = name.strip_prefix('@').unwrap_or(name);
    let (path, start, end) = sandbox_lines(raw).ok_or_else(invalid)?;
    let path = match path.strip_prefix('"') {
        Some(after) => after.strip_suffix('"').ok_or_else(invalid)?,
        None => path,
    };
    if path.is_empty() || path.contains(['"', '\r', '\n']) {
        return Err(invalid());
    }
    Ok(LineRange {
        path: path.into(),
        start,
        end,
    })
}

/// Explicit live references come only from the developer's current request.
/// Avoid guessing bare names, npm packages, emails or quoted example text.
/// Parsing never opens a path. The ordinary private dispatcher resolves every
/// component and checks access again before returning any source.
pub(crate) fn sandbox_references(goal: &str) -> Result<Vec<LineRange>> {
    let invalid = || {
        Problem::blocked(
            "Use up to eight explicit sandbox files, such as @../lib/a.py or @./b.ts:2-5. No files were sent.",
        )
    };
    let mut found = Vec::new();
    if !goal.contains('@') {
        return Ok(found);
    }
    // Never pick references out of a pasted document or a later code block.
    // Consume only plain tags and @"a path with spaces":N on the request line.
    let mut line = goal.lines().next().unwrap_or_default();
    while !line.is_empty() {
        line = line.trim_start_matches(|ch: char| ch.is_ascii_whitespace());
        let end = line
            .find(|ch: char| ch.is_ascii_whitespace())
            .unwrap_or(line.len());
        let (word, rest) = line.split_at(end);
        let Some(tag) = word.strip_prefix('@') else {
            line = rest;
            continue;
        };
        let quoted;
        let raw = if let Some(after) = line.strip_prefix("@\"") {
            let (name, after) = after.split_once('"').ok_or_else(invalid)?;
            let at = after
                .find(|ch: char| ch.is_ascii_whitespace())
                .unwrap_or(after.len());
            let (suffix, rest) = after.split_at(at);
            line = rest;
            if name.contains(':') && !(cfg!(windows) && name.get(1..3) == Some(":/")) {
                return Err(invalid());
            }
            let extra = suffix.trim_end_matches(['.', ',', ';', '!', '?', ')', ']']);
            if (!extra.is_empty() && !extra.starts_with(':')) || name.ends_with(['.', ' ']) {
                return Err(invalid());
            }
            quoted = format!("{name}{extra}");
            quoted.as_str()
        } else {
            line = rest;
            tag.trim_end_matches(['.', ',', ';', '!', '?', ')', ']'])
        };
        let drive = raw.as_bytes().first().is_some_and(u8::is_ascii_alphabetic)
            && raw.as_bytes().get(1..3) == Some(b":/");
        if !(raw.starts_with("./")
            || raw.starts_with("../")
            || raw.starts_with('/')
            || raw.starts_with("~/")
            || (cfg!(windows) && drive))
        {
            continue;
        }
        let (path, start, end) = sandbox_lines(raw).ok_or_else(invalid)?;
        let tail = if drive && cfg!(windows) {
            &path[2..]
        } else {
            path
        };
        if tail.ends_with('/')
            || tail.contains("//")
            || tail.is_empty()
            || !tail
                .chars()
                .all(|c| c.is_alphanumeric() || matches!(c, '_' | '-' | '.' | '/' | '~' | ' '))
        {
            return Err(invalid());
        }
        let reference = LineRange {
            path: path.to_owned(),
            start,
            end,
        };
        if found.contains(&reference) {
            continue;
        }
        if found.len() == 8 {
            return Err(invalid());
        }
        found.push(reference);
    }
    Ok(found)
}

#[cfg(test)]
mod sandbox_tests {
    use super::{preview_range, sandbox_references as parse};

    #[test]
    fn local_view_and_explicit_references_use_the_same_line_numbers() {
        for raw in [
            "../lib/tax.py",
            "./shop.ts:1",
            "/home/data/app.rs:2-201",
            "\"../Cart Library/fees.mjs\":13-27",
            "~/src/main.py:12-12",
        ] {
            let spec = format!("@{raw}");
            let request = parse(&spec).unwrap();
            assert_eq!(request, [preview_range(raw).unwrap()]);
            assert_eq!(request, [preview_range(&spec).unwrap()]);
        }
        let quoted = preview_range("../Cart Library/fees.mjs:13-27").unwrap();
        assert_eq!(quoted.path, "../Cart Library/fees.mjs");
        assert_eq!((quoted.start, quoted.end), (13, 27));
        for raw in [
            "@",
            ":1",
            "a.py:0",
            "a.py:01",
            "a.py:2-1",
            "a.py:2-202",
            "a.py:1-2,3",
            "a.py:3 b.py:2-1",
            "\"a.py:2\"",
            "\"\":2",
            "@\"a.py\":2 @../b.py",
            "a.py\nb.py",
        ] {
            assert!(preview_range(raw).is_err(), "{raw}");
        }
        if cfg!(windows) {
            for raw in ["C:/proj/a.py", r"D:\proj\a.py"] {
                assert_eq!(preview_range(raw).unwrap().path, raw);
                let v = preview_range(&format!("{raw}:2-3")).unwrap();
                assert_eq!((v.path.as_str(), v.start, v.end), (raw, 2, 3));
            }
        }
    }

    #[test]
    fn only_the_developers_explicit_targets_are_inspected() {
        for plain in [
            "email person@../a.py",
            "install @scope/package",
            "Compare a.py with ../a.py",
            "Explain @someone and @task.py",
            "Discuss '@../x.py' and \u{60}@/tmp/example.py\u{60}",
            "Compare @.folder/x.py with @foo/bar.ts",
            "Read ./x.py",
        ] {
            assert!(parse(plain).unwrap().is_empty(), "{plain}");
        }
        assert_eq!(
            parse(r#"Read @"../Cart  Library/a.js":2-3 and @./b.ts"#).unwrap()[0],
            crate::edit::LineRange {
                path: "../Cart  Library/a.js".into(),
                start: 2,
                end: 3
            }
        );
        assert!(parse("Example:\n@../do_not_open.py").unwrap().is_empty());
        let names =
            parse("Compare @../billing/fees.py:12-18, @./tax.ts and @/tmp/č.js:4. See @./tax.ts?")
                .unwrap();
        assert_eq!(names.len(), 3);
        assert_eq!(names[0].path, "../billing/fees.py");
        assert_eq!((names[0].start, names[0].end), (12, 18));
        assert_eq!(names[1].path, "./tax.ts");
        assert_eq!((names[1].start, names[1].end), (1, 0));
        assert_eq!(names[2].path, "/tmp/č.js");
        assert_eq!((names[2].start, names[2].end), (4, 4));
        assert_eq!(
            parse("@~/src/entry.mjs!").unwrap()[0].path,
            "~/src/entry.mjs"
        );
        if cfg!(windows) {
            assert_eq!(
                parse("@C:/work/entry.mjs:2").unwrap()[0].path,
                "C:/work/entry.mjs"
            );
        }
    }

    #[test]
    fn malformed_ranges_routes_and_overflow_stop_the_entire_request() {
        for bad in [
            r#"@"../test file/a.py"#,
            r#"@"../test file/a.py:2""#,
            r#"@"../test file/a.py"b"#,
            "@./a.py:0",
            "@../a.py:2-1",
            "@./a.py:2-202",
            "@./a.py:01",
            "@./a.py:1:1",
            "@./a.py:1-",
            "@./a.py:",
            "@../x:184467440737095516160",
            "@./a.py,../b.py",
            "@./a.py#L2",
            "@../folder/",
            "@//server/a.py",
            "@./a/*.js",
            "@./1 @./2 @./3 @./4 @./5 @./6 @./7 @./8 @./9",
        ] {
            assert!(parse(&format!("See @./ok.ts and {bad}")).is_err(), "{bad}");
        }
        assert_eq!(parse("@./a.py:1-200").unwrap()[0].end, 200);
    }
}
