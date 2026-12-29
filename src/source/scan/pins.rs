//! Bind a reviewed live result to a task. A pin is a comparison, never a grant.
//! Reuse the original scan walk for ordering and identity, but hash only
//! sealed bytes. Never substitute a second live read for the task input.
use super::*;
use crate::problem::valid_hex;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Pin {
    pub path: String,
    pub directory: bool,
    pub revision: String,
}

impl Pin {
    /// Derive a normal single-file scan identity from the same immutable
    /// bytes used to render the opening view. The caller guards the scope
    /// again before revealing the result or committing its selection.
    pub(crate) fn file(
        path: &str,
        scope: &Scope,
        original: &Original,
        clock: &Clock,
    ) -> Result<Self> {
        let mut scan = scanner(clock, &[], None)?;
        scan.input = Input::Sealed(scope, original);
        scan.verify = true;
        let revision = scan.pass(&scope.root, path, false)?;
        Ok(Self {
            path: path.to_owned(),
            directory: false,
            revision,
        })
    }
}

#[derive(Args, Clone, Default)]
#[cfg_attr(test, derive(PartialEq))]
pub struct Pins {
    /// Require the full revision from a previous nymcode read or single-file search.
    #[arg(long = "expect-read", value_name = "PATH=REVISION")]
    expect_read: Vec<String>,
    /// Require the full revision of an explicitly selected search directory.
    #[arg(long = "expect-tree", value_name = "DIR=REVISION")]
    expect_tree: Vec<String>,
    // Only the trusted, one-shot task copy in chat may bind a preview.
    // Never parse this field from CLI flags or restore it on restart.
    #[arg(skip)]
    preview: Option<std::sync::Arc<Scope>>,
}

impl Pins {
    pub(crate) fn bind_preview(&mut self, scope: Scope) -> Result<()> {
        if self.preview.is_some() {
            return Err(Problem::blocked(
                "This request already has a confirmed preview.",
            ));
        }
        self.preview = Some(std::sync::Arc::new(scope));
        Ok(())
    }

    /// Counts explicit live scan requirements independently of a chat preview.
    pub fn len(&self) -> usize {
        self.expect_read
            .len()
            .saturating_add(self.expect_tree.len())
    }

    /// Explicit arguments are never overwritten by a more recent scan.
    pub fn require(&mut self, pin: &Pin) -> Result<()> {
        if self.expect_read.iter().chain(&self.expect_tree).any(|raw| {
            raw.rsplit_once('=')
                .is_some_and(|(path, _)| path == pin.path)
        }) {
            return Err(Problem::blocked(
                "This path already has a required revision. No requirement was replaced.",
            ));
        }
        if self.len() >= 8 {
            return Err(Problem::blocked(
                "Choose at most eight read or tree revisions.",
            ));
        }
        let set = if pin.directory {
            &mut self.expect_tree
        } else {
            &mut self.expect_read
        };
        set.push(format!("{}={}", pin.path, pin.revision));
        Ok(())
    }

    pub fn reconcile(&self, scope: &Scope, original: &Original, clock: &Clock) -> Result<Vec<Pin>> {
        // The revision alone lacks root, file identities and inventory.
        if self.preview.as_deref().is_some_and(|seen| seen != scope) {
            return Err(Problem::stale(
                "The selected project changed after confirmation. Review a fresh preview.",
            ));
        }
        if self.len() == 0 {
            return Ok(Vec::new());
        }
        if self.len() > 8 {
            return Err(Problem::blocked(
                "Choose at most eight read or tree revisions.",
            ));
        }
        let mut pins = Vec::<Pin>::with_capacity(self.len());
        for (directory, value) in self
            .expect_read
            .iter()
            .map(|v| (false, v))
            .chain(self.expect_tree.iter().map(|v| (true, v)))
        {
            let (path, revision) = value
                .rsplit_once('=')
                .filter(|(path, id)| !path.is_empty() && valid_hex(id, 64))
                .ok_or_else(|| {
                    Problem::blocked("Use a selected path, = and its full lowercase scan revision.")
                })?;
            let selected = if directory {
                scope.inventory.directories.iter().any(|(p, _)| p == path)
            } else {
                scope
                    .entries
                    .get(path)
                    .is_some_and(|entry| entry.manifest.present)
            };
            if !selected {
                return Err(Problem::blocked(
                    "A scan revision requires an already selected file or an exact directory grant.",
                ));
            }
            if pins.iter().any(|pin| pin.path == path) {
                return Err(Problem::blocked("Use only one scan revision per path."));
            }
            pins.push(Pin {
                path: path.to_owned(),
                directory,
                revision: revision.to_owned(),
            });
        }

        clock
            .limits
            .permit(Some(&scope.root), &[crate::policy::Right::Read])?;
        let mut scan = scanner(clock, &[], None)?;
        scan.input = Input::Sealed(scope, original);
        scan.globs = scope.inventory.globs.clone();
        scan.verify = true;
        for pin in &pins {
            clock.guard()?;
            let actual = if pin.directory {
                scan.verify_tree(&scope.root, &pin.path)?
            } else {
                scan.pass(&scope.root, &pin.path, false)?
            };
            if actual != pin.revision || scan.files == 0 {
                return Err(Problem::stale(
                    "A previously reviewed scan differs from the private base. Repeat the read or search and review the changes.",
                ));
            }
        }
        scope.guard(original)?;
        clock.guard()?;
        clock
            .limits
            .permit(Some(&scope.root), &[crate::policy::Right::Read])?;
        Ok(pins)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime::Limits;
    use std::sync::{Arc, atomic::AtomicBool};

    #[test]
    fn a_preview_checks_the_full_scope_even_without_live_scan_requirements() {
        let temp = tempfile::tempdir().unwrap();
        let project = temp.path();
        fs::write(project.join("main.py"), "pass").unwrap();
        let mut approval = Approval::default();
        approval.add("scope", ".").unwrap();
        let clock = Clock::new(Limits::new(10, 1024), Arc::new(AtomicBool::new(false)));
        let (scope, original) = Scope::seal(project, &approval).unwrap();
        let mut pins = Pins::default();
        pins.bind_preview(scope.clone()).unwrap();
        assert!(pins.bind_preview(scope.clone()).is_err());
        assert!(
            pins.reconcile(&scope, &original, &clock)
                .unwrap()
                .is_empty()
        );

        let mut conflicting = pins.clone();
        conflicting
            .require(&Pin {
                path: "main.py".to_owned(),
                directory: false,
                revision: "0".repeat(64),
            })
            .unwrap();
        assert!(conflicting.reconcile(&scope, &original, &clock).is_err());

        fs::write(project.join("README.md"), "omitted").unwrap();
        let (fresh, base) = Scope::seal(project, &approval).unwrap();
        assert_eq!(scope.revision, fresh.revision);
        assert_ne!(scope.inventory, fresh.inventory);
        assert!(pins.reconcile(&fresh, &base, &clock).is_err());
        fs::write(project.join("main.py"), "print(1)").unwrap();
        let (changed, base) = Scope::seal(project, &approval).unwrap();
        assert_ne!(scope.revision, changed.revision);
        assert!(pins.reconcile(&changed, &base, &clock).is_err());
    }
}
