//! Advisory choices for an interactive repair. Use a fresh private seal of
//! the user's approved selection. This code has no I/O or authority to run.
use crate::source::{Original, Scope};

#[derive(Debug, Default, PartialEq, Eq)]
pub(super) struct Proposal<'a> {
    /// A possible opening file. Keep the rest of the approved scope intact.
    pub(super) source: Option<&'a str>,
    /// Confirmation is still required for the test and its exact inputs.
    pub(super) test: Option<&'a str>,
    pub(super) test_count: usize,
}

fn module(path: &str) -> &str {
    let name = path.rsplit('/').next().unwrap_or(path);
    let stem = name.rsplit_once('.').map_or(name, |(p, _)| p);
    stem.strip_prefix("test_")
        .or_else(|| stem.strip_suffix("_test"))
        .or_else(|| stem.strip_suffix(".test"))
        .or_else(|| stem.strip_suffix(".spec"))
        .unwrap_or(stem)
}

fn script(path: &str) -> bool {
    matches!(
        path.rsplit_once('.').map(|(_, ext)| ext),
        Some("py" | "js" | "ts" | "jsx" | "tsx" | "mjs" | "cjs" | "mts" | "cts")
    )
}

fn words(goal: &str) -> impl Iterator<Item = &str> {
    goal.split(|c: char| !c.is_alphanumeric() && !"-_/.".contains(c))
        .map(|w| w.trim_end_matches('.').trim_start_matches("./"))
}

// A prompt can prioritize a path in the pool. It cannot add a new path.
fn mention(goal: &str, path: &str, match_topic: bool) -> u8 {
    let name = path.rsplit('/').next().unwrap_or(path);
    let topic = module(path);
    let mut rank = 0;
    for word in words(goal) {
        if word == path {
            return 5;
        }
        if word == name {
            rank = 4;
        } else if match_topic && topic.len() >= 3 && word.eq_ignore_ascii_case(topic) {
            rank = rank.max(1);
        }
    }
    rank
}

// Tied first places remain unresolved, regardless of enumeration order.
fn choose<'a>(
    pool: impl Iterator<Item = &'a str>,
    rank: impl Fn(&str) -> u8,
) -> (usize, Option<&'a str>) {
    let (mut count, mut best, mut selected) = (0, 0, None);
    for path in pool {
        let score = rank(path);
        if count == 0 || score > best {
            best = score;
            selected = Some(path);
        } else if score == best {
            selected = None;
        }
        count += 1;
    }
    (count, selected)
}

// A bounded lexical hint only. Do not resolve imports, load config or infer
// test success. The actual guest adapter checks the inventory and baseline.
fn imports(text: &str, python: bool) -> impl Iterator<Item = &str> {
    text[..text.floor_char_boundary(4096)]
        .lines()
        .filter_map(move |line| {
            let line = line.trim_start();
            if python {
                let mut words = line.split_ascii_whitespace();
                return match words.next()? {
                    "import" | "from" => words.next(),
                    _ => None,
                };
            }
            let dep = line.strip_prefix("import ").or_else(|| {
                let call = match line.split_ascii_whitespace().next()? {
                    "const" | "let" | "var" => line.split_once('=')?.1.trim_start(),
                    _ => line,
                };
                call.strip_prefix("require(")
            })?;
            dep.split(['"', '\'']).nth(1)
        })
}

fn relation(source: &str, test: &str, body: &str) -> u8 {
    let python = source.ends_with(".py");
    if imports(body, python).any(|dep| {
        if let Some(path) = source.strip_suffix(".py") {
            dep.split('.').eq(path.split('/'))
        } else {
            dep.starts_with('.') && dep.rsplit('/').next() == source.rsplit('/').next()
        }
    }) {
        3
    } else if module(source) == module(test) {
        2
    } else {
        0
    }
}

fn plausible_test(path: &str, text: &str) -> bool {
    if path.split('/').any(|p| {
        [
            "fixtures",
            "__snapshots__",
            "generated",
            "conftest.py",
            "__init__.py",
        ]
        .iter()
        .any(|name| p.eq_ignore_ascii_case(name))
    }) || path.contains(".generated.")
        || path.contains(".config.")
        || crate::source::protected_role(path) != Some("test_or_fixture")
        || crate::contract::test_name(path).is_err()
    {
        return false;
    }
    let python = path.ends_with(".py");
    let runner = if python { "unittest" } else { "node:test" };
    imports(text, python).any(|dep| dep == runner)
}

pub(super) fn suggest<'a>(scope: &'a Scope, original: &Original, goal: &str) -> Proposal<'a> {
    if goal.len() > 4096 || goal.trim().is_empty() {
        return Proposal::default();
    }
    // Explicit files outside the selected set need a new user decision.
    if words(goal).any(|w| {
        script(w)
            && !scope
                .entries
                .keys()
                .any(|p| w == p || Some(w) == p.rsplit('/').next())
    }) {
        return Proposal::default();
    }
    let sources = || {
        scope.entries.iter().filter_map(|(path, entry)| {
            (entry.editable() && entry.manifest.present && script(path)).then_some(path.as_str())
        })
    };
    let (count, source) = choose(sources(), |path| mention(goal, path, false));
    if count == 0 {
        return Proposal::default();
    }
    let tests = scope.entries.iter().filter_map(|(path, entry)| {
        if entry.writable || !entry.manifest.present || !plausible_test(path, original.get(path)?) {
            return None;
        }
        let compatible = |p: &str| p.ends_with(".py") == path.ends_with(".py");
        source
            .map_or_else(|| sources().any(compatible), compatible)
            .then_some(path.as_str())
    });
    let score = |path: &str| {
        let related = source.map_or(0, |p| relation(p, path, &original[path]));
        mention(goal, path, true).max(related)
    };
    let (test_count, test) = choose(tests, score);
    // A single test for a different module is not a reproducer for the
    // file the user named. Leave it out of the proposed check.
    let test = test.filter(|path| source.is_none() || score(path) != 0);
    let source = source.or_else(|| {
        let check = test?;
        choose(
            sources().filter(|p| p.ends_with(".py") == check.ends_with(".py")),
            |p| relation(p, check, &original[check]),
        )
        .1
    });
    Proposal {
        source,
        test,
        test_count,
    }
}

#[cfg(test)]
mod tests;
