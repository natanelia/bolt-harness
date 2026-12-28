//! Only the last successful live tree lookup can offer its locations for
//! /pick matches. Keep no excerpts or query text after the lookup.
use super::*;

#[derive(Clone, Copy)]
pub(super) enum Input<'a> {
    Live,
    Folder(&'a folder::Search<'a>),
    // Existing pins must be proved entirely by the selected private input.
    Sealed(&'a Scope, &'a Original),
    // Recheck the previous tree *before* dropping its grant. Selected files
    // contribute the actual sealed bytes that will supply the focused view.
    Narrowing(&'a Scope, &'a Original),
}

impl<'a> Input<'a> {
    pub(super) fn live(self) -> bool {
        matches!(self, Self::Live)
    }

    pub(super) fn sealed_file(self, path: &str) -> Option<(&'a Scope, &'a Original)> {
        match self {
            Self::Live | Self::Folder(_) => None,
            Self::Narrowing(scope, _) if !scope.entries.contains_key(path) => None,
            Self::Sealed(scope, original) | Self::Narrowing(scope, original) => {
                Some((scope, original))
            }
        }
    }

    pub(super) fn check_root(self, meta: &Metadata) -> Result<()> {
        if let Self::Sealed(scope, _) | Self::Narrowing(scope, _) = self
            && scope.root_id != identity(meta)
        {
            return Err(stale_source());
        }
        Ok(())
    }
}

pub(super) fn lines(patterns: &[Pattern<'_>]) -> Option<String> {
    let mut ranges = Vec::new();
    for pattern in patterns {
        if pattern.matches == 0 || pattern.matches != pattern.hits.len() as u64 {
            return None;
        }
        for hit in &pattern.hits {
            let range = (hit["path"].as_str()?, hit["line"].as_u64()?);
            if !ranges.contains(&range) {
                if ranges.len() == HITS {
                    return None;
                }
                ranges.push(range);
            }
        }
    }
    if ranges.is_empty() {
        return None;
    }
    use std::fmt::Write;
    let mut spec = String::new();
    for (path, line) in ranges {
        if !spec.is_empty() {
            spec.push(',');
        }
        write!(spec, "{path}:{line}").ok()?;
    }
    Some(spec)
}

impl Observation {
    pub(crate) fn selection(&self) -> Result<&str> {
        self.lines.as_deref().ok_or_else(|| Problem::blocked(
            "Use /find on one directory. Every term must match, with no truncation and at most eight distinct lines. Use /pick PATH:LINE for a subset.",
        ))
    }

    pub(crate) fn check_selection(
        &self,
        grant: &Approval,
        scope: &Scope,
        original: &Original,
        clock: &Clock,
    ) -> Result<()> {
        self.selection()?;
        let grants = grant.summary();
        let [("read tree" | "edit tree", root)] = grants.as_slice() else {
            return Err(Problem::blocked(
                "Repeat /find with one live tree selected.",
            ));
        };
        if !self.pin.directory || self.pin.path != *root || self.policy != clock.limits.policy_id {
            return Err(Problem::stale(
                "The selection or policy changed. Repeat /find.",
            ));
        }
        clock.guard()?;
        clock
            .limits
            .permit(Some(&scope.root), &[crate::policy::Right::Read])?;
        let mut scan = scanner(clock, &[], None)?;
        scan.globs = Globs::new(&grant.globs)?;
        scan.input = Input::Narrowing(scope, original);
        scan.verify = true;
        if scan.verify_tree(&scope.root, root)? != self.pin.revision {
            return Err(Problem::stale(
                "The searched tree changed. Repeat /find before selecting matches.",
            ));
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime::Limits;
    use std::{
        fs,
        sync::{Arc, atomic::AtomicBool},
    };

    fn clock() -> Clock {
        Clock::new(Limits::new(10, 1024), Arc::new(AtomicBool::new(false)))
    }

    #[test]
    fn match_lines_are_complete_in_term_order_and_merged_only_on_the_same_line() {
        let clock = clock();
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path();
        fs::write(path.join("a.py"), "rate rate\nrate\n\nfee rate\n").unwrap();
        fs::write(path.join("b.ts"), "fee\n").unwrap();
        let terms = ["fee".into(), "rate".into()];
        let locate = || {
            let mut scan = scanner(&clock, &terms, None).unwrap();
            scan.pass(path, ".", true).unwrap();
            lines(&scan.patterns)
        };
        assert_eq!(locate().as_deref(), Some("a.py:4,b.ts:1,a.py:1,a.py:2"));
        fs::write(path.join("b.ts"), "fee\n".repeat(5)).unwrap();
        assert!(locate().is_some());
        fs::write(path.join("b.ts"), "fee\n".repeat(6)).unwrap();
        assert!(locate().is_none());
        fs::write(path.join("b.ts"), "fee ".repeat(8)).unwrap();
        assert!(locate().is_none());
        fs::write(path.join("b.ts"), "").unwrap();
        fs::write(path.join("a.py"), "rate rate\n").unwrap();
        assert!(locate().is_none());
    }

    #[test]
    fn rechecking_a_subset_never_extends_a_sealed_read_or_a_changed_grant() {
        let mut clock = clock();
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path();
        let mut grant = Approval::default();
        grant.add("context", ".").unwrap();
        let subset = grant.narrow(&["chosen.py"], |_| false).unwrap();
        fs::write(path.join("chosen.py"), "needle\n").unwrap();
        fs::write(path.join("other.ts"), "preserve").unwrap();
        let observed = {
            let terms = ["needle".into()];
            let mut scan = scanner(&clock, &terms, None).unwrap();
            let revision = scan.pass(path, ".", true).unwrap();
            Observation {
                tree: None,
                lines: lines(&scan.patterns),
                policy: None,
                pin: Pin {
                    path: ".".into(),
                    directory: true,
                    revision,
                },
            }
        };
        let (scope, original) = Scope::seal(path, &subset).unwrap();
        {
            let mut strict = scanner(&clock, &[], None).unwrap();
            strict.verify = true;
            strict.input = Input::Sealed(&scope, &original);
            assert!(strict.pass(path, ".", true).is_err());
        }
        let check = |grant: &Approval, clock: &Clock| {
            observed.check_selection(grant, &scope, &original, clock)
        };
        assert!(check(&grant, &clock).is_ok());
        assert!(check(&subset, &clock).is_err());
        let mut changed = grant.clone();
        changed.add("glob", "*.py").unwrap();
        assert!(check(&changed, &clock).is_err());
        clock.limits.policy_id = Some("different policy".into());
        assert!(check(&grant, &clock).is_err());
        clock.limits.policy_id = None;
        fs::write(path.join("other.ts"), "modified").unwrap();
        assert!(check(&grant, &clock).is_err());
    }
}
