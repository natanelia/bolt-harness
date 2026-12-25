//! User-selected acceptance inputs for future repairs. No reads, inference
//! or project execution while selecting a path. The task freezes inputs.
use super::*;
use crate::Selection;

impl Selection {
    pub(super) fn clear_checks(&mut self) {
        self.contract = None;
        self.expect = None;
        self.test = None;
        self.regressions.clear();
    }

    pub(super) fn pinned(&self) -> Result<source::Approval> {
        let mut approved = self.grant.clone();
        for path in self.test.iter().chain(&self.regressions) {
            approved.pin_test(path)?;
        }
        Ok(approved)
    }

    /// Mutate a copy so an invalid selection cannot clear a required check.
    pub(super) fn configure(&mut self, op: &str, arg: &str) -> Result<()> {
        if arg.is_empty() || arg.contains(['\n', '\r', '\t']) {
            return Err(Problem::blocked(
                "Provide one path. Spaces inside the path are allowed.",
            ));
        }
        let mut next = self.clone();
        let conflict = || {
            Problem::blocked(
                "An acceptance source is already selected. Use /regression to add a required test or /checks clear to start a new check set.",
            )
        };
        if op == "contract" {
            if self.test.is_some()
                || self
                    .contract
                    .as_deref()
                    .is_some_and(|p| p != std::path::Path::new(arg))
            {
                return Err(conflict());
            }
            next.contract = Some(PathBuf::from(arg));
        } else {
            if self.contract.is_some() {
                return Err(conflict());
            }
            source::valid_path(arg)?;
            crate::contract::test_name(arg)?;
            match op {
                "test" => {
                    if self.test.as_ref().is_some_and(|p| p != arg) {
                        return Err(conflict());
                    }
                    next.test = Some(arg.into());
                }
                "regression" => {
                    let test = self.test.as_deref().ok_or_else(|| {
                        Problem::blocked(
                            "Select the failing test with /test PATH before adding a regression.",
                        )
                    })?;
                    if self.regressions.iter().any(|p| p == arg) {
                        return Ok(());
                    }
                    if self.regressions.len() >= 3
                        || std::iter::once(test)
                            .chain(self.regressions.iter().map(String::as_str))
                            .any(|p| p.eq_ignore_ascii_case(arg))
                    {
                        return Err(Problem::blocked(
                            "Choose up to three distinct regressions, separate from the failing test.",
                        ));
                    }
                    next.regressions.push(arg.into());
                }
                _ => return Err(Problem::blocked("Unknown acceptance selection.")),
            }
        }
        next.pinned()?;
        *self = next;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn empty() -> Selection {
        Selection {
            base: ".".into(),
            grant: Default::default(),
            pins: Default::default(),
            contract: None,
            expect: None,
            test: None,
            regressions: vec![],
            from: None,
            fork: None,
            at: None,
        }
    }

    #[test]
    fn check_selection_cannot_drop_or_duplicate_a_required_case() {
        let mut scope = empty();
        assert!(scope.configure("regression", "ok.py").is_err());
        scope.configure("test", "focused.py").unwrap();
        scope.configure("regression", "checks/test one.py").unwrap();
        scope.configure("regression", "checks/test one.py").unwrap();
        scope.configure("regression", "two.js").unwrap();
        scope.configure("regression", "three.ts").unwrap();
        for (op, arg) in [
            ("regression", "four.py"),
            ("test", "new.py"),
            ("contract", "a.json"),
        ] {
            assert!(scope.configure(op, arg).is_err());
        }
        assert_eq!(scope.test.as_deref(), Some("focused.py"));
        assert_eq!(
            scope.regressions,
            ["checks/test one.py", "two.js", "three.ts"]
        );
        assert_eq!(scope.pinned().unwrap().summary().len(), 4);
        assert!(scope.grant.summary().is_empty());
        scope.clear_checks();
        assert!(scope.pinned().unwrap().summary().is_empty());
        scope
            .configure("contract", "../acceptance rules.json")
            .unwrap();
        assert!(scope.configure("test", "focused.py").is_err());
        assert!(scope.configure("contract", "other.json").is_err());
        assert_eq!(
            scope.contract.unwrap(),
            PathBuf::from("../acceptance rules.json")
        );
    }

    #[test]
    fn never_treat_an_editable_path_as_a_trusted_test() {
        let mut scope = empty();
        scope.grant.add("file", "subject.py").unwrap();
        for name in [
            "subject.py",
            "SUBJECT.py",
            "file.md",
            "../file.py",
            "",
            "lines\nfile.py",
        ] {
            assert!(scope.configure("test", name).is_err(), "{name}");
            assert!(scope.test.is_none());
        }
        scope.configure("test", "check.py").unwrap();
        for name in ["check.py", "Check.py", "subject.py"] {
            assert!(scope.configure("regression", name).is_err());
        }
        assert!(scope.regressions.is_empty());
    }
}
