//! Positive path filters shared by the live scanner and private selection.
//! No configuration, recursive backtracking or platform-dependent expansion.
use super::{Problem, Result, safe_text};
use serde::{Deserialize, Serialize};

#[derive(Default, Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(transparent)]
pub(crate) struct Globs(Vec<String>);

impl Globs {
    pub fn new(patterns: &[String]) -> Result<Self> {
        if patterns.len() > 8 {
            return Err(Problem::blocked("Use at most eight directory globs."));
        }
        for pattern in patterns {
            if pattern.len() > 384
                || pattern.split('/').count() > 16
                || pattern.split('/').any(|p| {
                    p.is_empty()
                        || p.len() > 255
                        || p.starts_with('.')
                        || p.ends_with([' ', '.'])
                        || p.contains("**") && p != "**"
                        || !p
                            .bytes()
                            .all(|b| b.is_ascii_alphanumeric() || b"-_. *?".contains(&b))
                })
            {
                return Err(Problem::blocked(
                    "Invalid --glob. Use a filename or project-relative pattern with *, ? or ** as a whole path component.",
                ));
            }
            safe_text(pattern)?;
        }
        let mut patterns = patterns.to_vec();
        patterns.sort_unstable();
        if patterns.windows(2).any(|pair| pair[0] == pair[1]) {
            return Err(Problem::blocked("Use distinct directory globs."));
        }
        Ok(Self(patterns))
    }

    pub fn is_empty(&self) -> bool {
        self.0.is_empty()
    }

    pub fn patterns(&self) -> &[String] {
        &self.0
    }

    /// Resolve the common parent once. A trailing ** can absorb the
    /// filename when the parent already matches. Otherwise all trailing
    /// ** components must consume zero segments for the last name to match.
    pub(super) fn directory(&self, prefix: &str) -> NameFilter<'_> {
        if self.is_empty() {
            return NameFilter::All;
        }
        let parent = if prefix == "." { "" } else { prefix };
        let mut patterns = Vec::with_capacity(self.0.len());
        for pattern in &self.0 {
            if !pattern.contains('/') {
                patterns.push(pattern.as_bytes());
                continue;
            }
            if pattern.ends_with("/**") && route(pattern, parent) {
                return NameFilter::All;
            }
            let tail = pattern.trim_end_matches("/**");
            let (dirs, filename) = tail.rsplit_once('/').unwrap_or(("", tail));
            if route(dirs, parent) {
                patterns.push(filename.as_bytes());
            }
        }
        NameFilter::Any(patterns)
    }

    pub fn includes(&self, path: &str) -> bool {
        if self.is_empty() {
            return true;
        }
        let file = path.rsplit('/').next().unwrap();
        self.0.iter().any(|pattern| {
            if pattern.contains('/') {
                route(pattern, path)
            } else {
                name(pattern.as_bytes(), file.as_bytes())
            }
        })
    }
}

pub(super) enum NameFilter<'a> {
    All,
    Any(Vec<&'a [u8]>),
}
impl NameFilter<'_> {
    pub fn includes(&self, filename: &str) -> bool {
        match self {
            Self::All => true,
            Self::Any(patterns) => patterns.iter().any(|p| name(p, filename.as_bytes())),
        }
    }
}

// Approved source names use a portable ASCII alphabet. Remember only the
// latest wildcard. A retry must consume another byte (or directory below).
fn name(mut pattern: &[u8], mut file: &[u8]) -> bool {
    let mut retry = None;
    while let Some((&byte, suffix)) = file.split_first() {
        match pattern.split_first() {
            Some((b'*', rest)) => {
                pattern = rest;
                retry = Some((rest, file));
            }
            Some((&c, rest)) if c == b'?' || c == byte => {
                pattern = rest;
                file = suffix;
            }
            _ => match retry {
                Some((after, [_, remaining @ ..])) => {
                    pattern = after;
                    file = remaining;
                    retry = Some((after, remaining));
                }
                _ => return false,
            },
        }
    }
    pattern.iter().all(|&b| b == b'*')
}

fn head(path: &str) -> (&str, &str) {
    path.split_once('/').unwrap_or((path, ""))
}

fn route(mut pattern: &str, mut path: &str) -> bool {
    let mut retry = None;
    while !path.is_empty() {
        let (part, rest) = head(pattern);
        let (file, suffix) = head(path);
        if part == "**" {
            retry = Some((rest, path));
            pattern = rest;
        } else if name(part.as_bytes(), file.as_bytes()) {
            pattern = rest;
            path = suffix;
        } else if let Some((after, remaining)) = retry
            && !remaining.is_empty()
        {
            pattern = after;
            path = head(remaining).1;
            retry = Some((after, path));
        } else {
            return false;
        }
    }
    pattern.is_empty() || pattern.split('/').all(|s| s == "**")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn literal_roots_and_distinct_positive_patterns_only() {
        for raw in [
            "",
            "..",
            "/x",
            "a//b",
            "**/.env",
            "../x",
            "[ab]",
            "a|b",
            r"x\y",
            "a**",
            "***",
            "!a",
            "a\rb",
            "a\u{202e}",
            "a/\t",
        ] {
            assert!(Globs::new(&[raw.to_string()]).is_err(), "{raw:?}");
        }
        assert!(Globs::new(&["a".into(), "a".into()]).is_err());
        assert!(Globs::new(&(0..9).map(|i| i.to_string()).collect::<Vec<_>>()).is_err());
        let globs = Globs::new(&["src/**/file?.ts".into(), "*.py".into()]).unwrap();
        for path in ["src/file1.ts", "src/a/b/file2.ts", "x.py", "src/n/y.py"] {
            assert!(globs.includes(path), "{path}");
        }
        for path in [
            "src/file.ts",
            "src/file10.ts",
            "src/file2.TS",
            "a/src/file1.ts",
        ] {
            assert!(!globs.includes(path), "{path}");
        }
    }

    #[test]
    fn directory_and_full_path_match_with_mixed_patterns() {
        for patterns in [
            vec![],
            vec!["**"],
            vec!["src/**", "other/*.rs", "*.js"],
            vec!["**/src/**/**", "*.py"],
            vec!["**/*x*", "*/*/**/x.rs"],
            vec!["a/b/**/c/*.py", "**/x*/**", "a/b/**/**/**"],
            vec!["dir/**/y.py", "**/*.ts", "dir/*/a/**/z.rs"],
        ] {
            let globs =
                Globs::new(&patterns.iter().map(|s| s.to_string()).collect::<Vec<_>>()).unwrap();
            for prefix in [
                ".",
                "src",
                "other",
                "a/b",
                "a/b/c",
                "a/b/w/c",
                "x/a",
                "a/dir",
                "dir",
                "dir/b/a/k",
            ] {
                let filter = globs.directory(prefix);
                for file in [
                    "x.rs", "a.js", "x.py", "y.py", "src", "foo.ts", "z.rs", "xyz.md",
                ] {
                    let path = if prefix == "." {
                        file.to_owned()
                    } else {
                        format!("{prefix}/{file}")
                    };
                    assert_eq!(
                        filter.includes(file),
                        globs.includes(&path),
                        "{patterns:?} {path}"
                    );
                }
            }
        }
    }

    #[test]
    fn greedy_matches_agree_with_an_independent_exhaustive_matcher() {
        fn bytes(p: &[u8], s: &[u8]) -> bool {
            match p {
                [] => s.is_empty(),
                [b'*', rest @ ..] => (0..=s.len()).any(|i| bytes(rest, &s[i..])),
                [b, rest @ ..] => {
                    !s.is_empty() && (*b == b'?' || *b == s[0]) && bytes(rest, &s[1..])
                }
            }
        }
        fn parts(p: &[&str], s: &[&str]) -> bool {
            match p {
                [] => s.is_empty(),
                ["**", rest @ ..] => (0..=s.len()).any(|i| parts(rest, &s[i..])),
                [a, rest @ ..] => {
                    !s.is_empty() && bytes(a.as_bytes(), s[0].as_bytes()) && parts(rest, &s[1..])
                }
            }
        }
        let tokens = ["a", "b", "?", "a*", "*a", "*a*", "*", "**"];
        let names = ["a", "b", "ba", "aaba", "ababc"];
        for a in tokens {
            for b in tokens {
                for c in tokens {
                    let pattern = [a, b, c];
                    let raw = pattern.join("/");
                    let globs = Globs(vec![raw.clone()]);
                    for x in names {
                        for y in names {
                            for file in [&[x][..], &[x, y], &[x, y, x], &[x, y, y, x]] {
                                let (leaf, parents) = file.split_last().unwrap();
                                let prefix = parents.join("/");
                                let filter =
                                    globs.directory(if prefix.is_empty() { "." } else { &prefix });
                                assert_eq!(
                                    filter.includes(leaf),
                                    parts(&pattern, file),
                                    "specialized {pattern:?} {file:?}"
                                );
                                assert_eq!(
                                    route(&raw, &file.join("/")),
                                    parts(&pattern, file),
                                    "{pattern:?} {file:?}"
                                );
                            }
                        }
                    }
                }
            }
        }
    }
}
