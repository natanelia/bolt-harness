//! Bounded views of a sealed selection. No live walk, index, content reads,
//! fuzzy edit matching or authority decisions. Exact search still sees every
//! approved path, including those outside the initial model window.
use super::{Files, Scope};
use crate::problem::{Problem, Result};
use serde_json::{Value, json};

const ROWS: usize = 24;
const NAME_BYTES: usize = 2048;
const TERMS: usize = 24;

/// Reused across one task's projections. Retain names only. File size,
/// deletion and creation state always come from the current private view.
pub(crate) struct Catalog {
    first: Vec<String>,
}

fn priority(path: &str, terms: &[&str]) -> usize {
    let file = path.rsplit('/').next().unwrap_or(path);
    let stem = file.split_once('.').map_or(file, |(stem, _)| stem);
    if terms.contains(&path) {
        0
    } else if terms.iter().any(|t| t.eq_ignore_ascii_case(file)) {
        1
    } else if terms.iter().any(|t| t.eq_ignore_ascii_case(stem)) {
        2
    } else {
        3
    }
}

fn shortlist<'a>(paths: impl Iterator<Item = &'a str>, goal: &str) -> Vec<String> {
    let terms: Vec<_> = goal
        .split(|c: char| !(c.is_alphanumeric() || "_-/.".contains(c)))
        .map(|word| word.trim_matches('.').trim_start_matches('/'))
        .filter(|word| word.len() >= 2)
        .take(TERMS)
        .collect();
    let mut groups: [Vec<&str>; 4] = Default::default();
    for path in paths {
        let group = &mut groups[priority(path, &terms)];
        if group.len() < ROWS {
            group.push(path);
        }
    }
    let mut left = NAME_BYTES;
    groups
        .into_iter()
        .flatten()
        .take(ROWS)
        .take_while(|path| {
            if path.len() > left {
                return false;
            }
            left -= path.len();
            true
        })
        .map(str::to_owned)
        .collect()
}

impl Catalog {
    pub(crate) fn new(scope: &Scope, goal: &str) -> Option<Self> {
        let n = scope.entries.len();
        if n <= ROWS && scope.entries.keys().map(String::len).sum::<usize>() <= NAME_BYTES {
            return None;
        }
        Some(Self {
            first: shortlist(scope.entries.keys().map(String::as_str), goal),
        })
    }

    pub(crate) fn initial(&self, scope: &Scope, files: &Files) -> Vec<Value> {
        self.first
            .iter()
            .map(|path| Scope::describe_entry(path, &scope.entries[path], Some(files)))
            .collect()
    }

    pub(crate) fn summary(&self, scope: &Scope) -> Value {
        json!({"total":scope.entries.len(),"listed":self.first.len(),"partial":true,
               "more":"Shortlist only. Use inspect with path_contains (case-sensitive, empty for all) and offset 0, then next. Literal source search includes all selected files."})
    }

    pub(crate) fn page(scope: &Scope, files: &Files, filter: &str, offset: usize) -> Result<Value> {
        if filter.len() > 384
            || filter.chars().any(char::is_control)
            || offset > scope.entries.len()
        {
            return Err(Problem::partial(
                "Use a path substring up to 384 bytes and the returned offset, starting at zero.",
            ));
        }
        let mut count = 0;
        let mut remaining = NAME_BYTES;
        let mut rows = Vec::new();
        let mut full = false;
        for (path, entry) in &scope.entries {
            if !filter.is_empty() && !path.contains(filter) {
                continue;
            }
            if count >= offset && !full {
                if rows.len() == ROWS || path.len() > remaining {
                    full = true
                } else {
                    remaining -= path.len();
                    rows.push(Scope::describe_entry(path, entry, Some(files)));
                }
            }
            count += 1;
        }
        if offset > count {
            return Err(Problem::partial(
                "The offset must refer to a matching page. Start at zero.",
            ));
        }
        let next = full.then_some(offset + rows.len());
        Ok(
            json!({"paths":rows,"path_contains":filter,"offset":offset,"next":next,"matches":count,
                  "selected":scope.entries.len(),"omitted":scope.inventory.omitted}),
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exact_names_and_stems_surface_even_after_a_long_lexical_prefix() {
        let mut names: Vec<String> = (0..8192).map(|i| format!("f{i:05}.py")).collect();
        names.extend([
            "src/label.test.ts".into(),
            "src/label.ts".into(),
            "z/cart.py".into(),
        ]);
        let first = shortlist(
            names.iter().map(String::as_str),
            "In z/cart.py, compare label with the definition in label.ts.",
        );
        assert_eq!(
            &first[..3],
            &["z/cart.py", "src/label.ts", "src/label.test.ts"]
        );
        assert_eq!(first.len(), ROWS);
        let long = shortlist(std::iter::repeat_n("x".repeat(380).as_str(), 200), "");
        assert_eq!(long.len(), 5);
        assert!(long.iter().map(String::len).sum::<usize>() <= NAME_BYTES);
    }
}
