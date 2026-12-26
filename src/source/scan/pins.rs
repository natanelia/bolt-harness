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
    /// Require the full revision from a previous bh read or single-file search.
    #[arg(long = "expect-read", value_name = "PATH=REVISION")]
    expect_read: Vec<String>,
    /// Require the full revision of an explicitly selected search directory.
    #[arg(long = "expect-tree", value_name = "DIR=REVISION")]
    expect_tree: Vec<String>,
}

impl Pins {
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
            let actual = scan.pass(&scope.root, &pin.path, pin.directory)?;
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
