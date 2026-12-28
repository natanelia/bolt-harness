//! Inert exports only. Reconstruct both directions from the private receipt.
//! A successful round trip is never permission to change the host.
use super::*;
use crate::{policy::Right, problem::digest};

#[derive(Clone, Copy)]
pub enum Package {
    Forward { unverified: bool, with_undo: bool },
    Undo,
}

fn check_destination(path: &Path, dir: &Dir, project: &Path) -> Result<()> {
    let (location, live) = root(path)?;
    excludes(Some(project), &location, dir)?;
    private(&live)
}

pub struct PackageInfo {
    pub domain: &'static str,
    pub seal: String,
    pub undo_bytes: usize,
}

/// Keep the reviewed parent open until exclusive creation. A path
/// that resolves to a different parent after the prompt cannot inherit
/// the approval. The child must still be absent at the instant of creation.
struct Slot {
    location: PathBuf,
    parent: Dir,
    name: String,
}

impl Slot {
    fn open(path: &Path, project: &Path) -> Result<Self> {
        let path = destination(path)?;
        let (location, parent) = root(path.parent().unwrap())?;
        excludes(Some(project), &location, &parent)?;
        let name = path
            .file_name()
            .unwrap()
            .to_str()
            .filter(|name| component_ok(name))
            .ok_or_else(|| Problem::blocked("Unsupported directory name."))?
            .to_owned();
        Ok(Self {
            location,
            parent,
            name,
        })
    }

    fn preview(&self) -> Result<PathBuf> {
        match self.parent.symlink_metadata(&self.name) {
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => (),
            _ => return Err(Problem::blocked("Choose a new, absent export directory.")),
        }
        let path = self.location.join(&self.name);
        crate::source::safe_text(
            path.to_str()
                .ok_or_else(|| Problem::blocked("Use a UTF-8 destination."))?,
        )?;
        Ok(path)
    }

    fn recheck(&self, path: &Path, project: &Path) -> Result<()> {
        let current = destination(path)?;
        let (location, _) = root(current.parent().unwrap())?;
        if location != self.location
            || current.file_name().and_then(|n| n.to_str()) != Some(&self.name)
        {
            return Err(Problem::stale("The reviewed export destination changed."));
        }
        // excludes also compares the named object with the retained handle.
        excludes(Some(project), &location, &self.parent)
    }
}

type Approval<'a> = Box<dyn FnOnce(&Path, &str) -> Result<()> + 'a>;

enum Target<'a> {
    Write,
    Confirm(Approval<'a>),
    Compare {
        dir: &'a Dir,
        expected: Option<&'a str>,
    },
}

fn mismatch() -> Problem {
    Problem::blocked(
        "Incomplete or different package. Check the directory, task, files and completion marker.",
    )
}

fn inventory(dir: &Dir, artifacts: &[(&str, &[u8])], complete: bool) -> Result<()> {
    let mut names: Vec<_> = artifacts.iter().map(|(name, _)| *name).collect();
    if complete {
        names.push("COMPLETE");
    }
    // At most seven recognized names. Reject any unexpected file, including
    // an alias or a hidden addition. Never walk a package subdirectory.
    for item in dir.entries().map_err(|_| mismatch())? {
        let entry = item.map_err(|_| mismatch())?;
        let name = entry.file_name();
        let index = names.iter().position(|n| name == *n).ok_or_else(mismatch)?;
        names.swap_remove(index);
    }
    if !names.is_empty() {
        return Err(mismatch());
    }
    Ok(())
}

fn compare_file(dir: &Dir, name: &str, data: &[u8]) -> Result<()> {
    #[cfg(unix)]
    {
        use cap_std::fs::MetadataExt;
        let m = dir.symlink_metadata(name).map_err(|_| mismatch())?;
        // SAFETY: geteuid has no preconditions.
        if m.uid() != unsafe { libc::geteuid() } || m.mode() & 0o177 != 0 {
            return Err(mismatch());
        }
    }
    if read_checked(dir, name, data.len()).map_err(|_| mismatch())? != data {
        return Err(mismatch());
    }
    Ok(())
}

struct Material<'a> {
    receipt: &'a Receipt,
    path: &'a Path,
    clock: &'a Clock,
    domain: &'static str,
    artifacts: &'a [(&'a str, &'a [u8])],
}

impl Material<'_> {
    fn authorize(&self) -> Result<()> {
        self.clock.guard()?;
        self.receipt.basis()?;
        self.receipt
            .limits
            .permit(Some(&self.receipt.scope.root), &[Right::Export])
    }
    fn process(&self, target: Target<'_>, check: impl Fn() -> Result<()>) -> Result<String> {
        self.authorize()?;
        check()?;
        let payloads: Vec<_> = self.artifacts.iter().map(|(_, bytes)| *bytes).collect();
        let seal = digest(self.domain, &payloads);
        let project = &self.receipt.scope.root;
        let fresh_dir;
        let (directory, comparing) = match target {
            Target::Write | Target::Confirm(_) => {
                let slot = Slot::open(self.path, project)?;
                if let Target::Confirm(approve) = target {
                    approve(&slot.preview()?, &seal)?;
                    self.authorize()?;
                    check()?;
                    slot.recheck(self.path, project)?;
                    self.authorize()?;
                }
                fresh_dir = create_directory(&slot.parent, &slot.name)?;
                for (name, data) in self.artifacts {
                    self.authorize()?;
                    check_destination(self.path, &fresh_dir, project)?;
                    put(&fresh_dir, name, data)?;
                }
                (&fresh_dir, false)
            }
            Target::Compare { dir, expected } => {
                if expected.is_some_and(|requested| requested != seal) {
                    return Err(mismatch());
                }
                check_destination(self.path, dir, project)?;
                compare_file(dir, "COMPLETE", seal.as_bytes())?;
                (dir, true)
            }
        };
        inventory(directory, self.artifacts, comparing)?;
        for (name, data) in self.artifacts {
            self.clock.guard()?;
            compare_file(directory, name, data)?;
        }
        self.authorize()?;
        check()?;
        check_destination(self.path, directory, project)?;
        self.clock.guard()?;
        if comparing {
            inventory(directory, self.artifacts, true)?;
            compare_file(directory, "COMPLETE", seal.as_bytes())?;
        } else {
            put(directory, "COMPLETE", seal.as_bytes())?;
        }
        Ok(seal)
    }
}

#[derive(clap::Args)]
pub struct VerifyExport {
    id: String,
    /// Exact private directory from export, apply --export-only or undo.
    #[arg(long)]
    dir: PathBuf,
    /// Require the original 64-character package digest as well.
    #[arg(long)]
    expected_seal: Option<String>,
}

impl VerifyExport {
    pub fn run(
        self,
        state: Option<&Path>,
        clock: &Clock,
        ui: &mut crate::ui::Ui,
    ) -> Result<Status> {
        ui.bind(&self.id);
        clock.guard()?;
        let store = Store::open(state, None, false)?;
        let r = store.read(&self.id)?;
        r.basis()?;
        r.limits.permit(Some(&r.scope.root), &[Right::Export])?;
        let path = destination(&self.dir)?;
        let (location, dir) = root(&path)?;
        excludes(Some(&r.scope.root), &location, &dir)?;
        private(&dir)?;
        let exists = |name: &str| match dir.symlink_metadata(name) {
            Ok(_) => Ok(true),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(false),
            Err(_) => Err(mismatch()),
        };
        let kind = match (exists("change.patch")?, exists("undo.patch")?) {
            (true, with_undo) => Package::Forward {
                unverified: r.status == Status::Partial,
                with_undo,
            },
            (false, true) => Package::Undo,
            _ => return Err(mismatch()),
        };
        let result = transfer(
            &store,
            &r,
            &path,
            kind,
            clock,
            Target::Compare {
                dir: &dir,
                expected: self.expected_seal.as_deref(),
            },
        )?;
        let current = if matches!(kind, Package::Undo) || r.host == Some(true) {
            "candidate"
        } else {
            "base"
        };
        ui.answer(&format!("Package matches the private receipt · {current} current · no tests run\n  Seal      {}",result.seal),
            json!({"matches_receipt":true,"domain":result.domain,"seal":result.seal,
                   "matches_checkout":current,"base":r.scope.revision,"candidate":r.revision,
                   "contract_status":r.status,"host_changes":false,"verified":false,
                   "checks_run":0,"applied":false,"undo_bytes":result.undo_bytes}))
    }
}

struct Inverse {
    postimage: Vec<u8>,
    patch: String,
    record: Vec<u8>,
}
impl Inverse {
    fn new(r: &Receipt, original: &Files, files: &Files, installed: bool) -> Result<Self> {
        let scope = &r.scope;
        if scope.version(original)? != scope.revision || scope.version(files)? != r.revision {
            return Err(damaged());
        }
        let patch = edit::inverse(scope, original, files)?;
        let mut manifests = Vec::with_capacity(files.len());
        let mut restores = vec![];
        let mut removes = vec![];
        let mut recreate = vec![];
        for (path, entry) in &scope.entries {
            let previous = &entry.manifest;
            if original[path] == files[path] {
                manifests.push(previous.clone());
                continue;
            }
            if previous.present {
                restores.push(path);
            } else {
                removes.push(path);
            }
            let next = entry.image(&files[path]);
            if !next.present {
                recreate.push(previous);
            }
            manifests.push(next);
        }
        let postimage = serde_json::to_vec_pretty(&manifests).unwrap();
        let mut record = json!({
            "schema":"bolt.inverse/1", "task":r.task,
            "requires":r.revision, "restores":scope.revision, "matches_checkout":installed,
            "forward_patch":hash_json("bolt.patch/1",&r.patch),
            "inverse_patch":hash_json("bolt.patch/1",&patch),
            "restore_files":restores, "remove_created_files":removes,
            "host_changes":false, "verified":false, "checks_run":0,
            "scope":"Private round trip only. Recheck every preimage and obtain exclusive access before any host change."
        });
        if !recreate.is_empty() {
            record["recreate_deleted_files"] = json!(recreate);
        }
        let record = serde_json::to_vec_pretty(&record).unwrap();
        Ok(Self {
            postimage,
            patch,
            record,
        })
    }
}

pub fn export(
    store: &Store,
    r: &Receipt,
    path: &Path,
    kind: Package,
    clock: &Clock,
) -> Result<PackageInfo> {
    transfer(store, r, path, kind, clock, Target::Write)
}

/// A terminal can request only an inert, verified forward and inverse
/// package. The callback is one-use and receives the exact destination
/// and digest of the already assembled bytes.
pub fn review_export(
    store: &Store,
    r: &Receipt,
    path: &Path,
    clock: &Clock,
    approve: impl FnOnce(&Path, &str) -> Result<()>,
) -> Result<PackageInfo> {
    transfer(
        store,
        r,
        path,
        Package::Forward {
            unverified: false,
            with_undo: true,
        },
        clock,
        Target::Confirm(Box::new(approve)),
    )
}

fn transfer(
    store: &Store,
    r: &Receipt,
    path: &Path,
    kind: Package,
    clock: &Clock,
    target: Target<'_>,
) -> Result<PackageInfo> {
    clock.guard()?;
    r.basis()?;
    r.limits.permit(Some(&r.scope.root), &[Right::Export])?;
    if r.patch.is_empty()
        || !(r.status == Status::Verified
            || r.status == Status::Partial
                && matches!(
                    kind,
                    Package::Forward {
                        unverified: true,
                        with_undo: false
                    }
                ))
    {
        return Err(Problem::blocked(
            "Export requires a current verified patch, or explicit --unverified for an incomplete private patch.",
        ));
    }
    let mut artifacts: Vec<(&str, &[u8])> = Vec::with_capacity(6);
    let (before, proof);
    let mut post_id = None;
    let inverse;
    let domain = match kind {
        Package::Forward { with_undo, .. } => {
            before = serde_json::to_vec_pretty(
                &r.scope
                    .entries
                    .values()
                    .map(|e| &e.manifest)
                    .collect::<Vec<_>>(),
            )
            .unwrap();
            proof = serde_json::to_vec_pretty(&r.public()).unwrap();
            artifacts.extend([
                ("base.json", before.as_slice()),
                ("change.patch", r.patch.as_bytes()),
                ("receipt.json", proof.as_slice()),
            ]);
            inverse = if r.host == Some(true) {
                let (original, files, id) = r.checked_postimage()?;
                post_id = Some(id);
                with_undo
                    .then(|| Inverse::new(r, &original, &files, true))
                    .transpose()?
            } else if with_undo {
                let original = r.scope.revalidate()?;
                let files = r.checked_candidate(&original, None)?.ok_or_else(damaged)?;
                Some(Inverse::new(r, &original, &files, false)?)
            } else {
                None
            };
            if with_undo {
                "bolt.export-with-undo/1"
            } else {
                "bolt.export/1"
            }
        }
        Package::Undo => {
            let (original, files, id) = r.checked_postimage()?;
            inverse = Some(Inverse::new(r, &original, &files, true)?);
            post_id = Some(id);
            "bolt.undo-export/1"
        }
    };
    if let Some(item) = &inverse {
        artifacts.extend([
            ("candidate.json", item.postimage.as_slice()),
            ("undo.patch", item.patch.as_bytes()),
            ("undo.json", item.record.as_slice()),
        ]);
    }
    let material = Material {
        receipt: r,
        path,
        clock,
        domain,
        artifacts: &artifacts,
    };
    let seal = material.process(target, || {
        if store.read(&r.task)? != *r {
            return Err(Problem::recovery(
                "The private record or installation markers changed during export.",
            ));
        }
        if let Some(expected) = &post_id {
            let (_, _, current) = r.checked_postimage()?;
            if current != *expected {
                return Err(Problem::stale(
                    "A postimage changed identity while preparing the package.",
                ));
            }
            Ok(())
        } else {
            r.current()
        }
    })?;
    Ok(PackageInfo {
        domain,
        seal,
        undo_bytes: inverse.map_or(0, |item| item.patch.len()),
    })
}

/// Export is the only way to take a sandbox patch out of private storage.
/// Reuse the normal inert writer and its exclusive directory creation,
/// complete marker, readback and destination checks. No inverse or apply.
pub(crate) fn review_sandbox(
    store: &Store,
    r: &Receipt,
    access: &trust::Access,
    path: &Path,
    clock: &Clock,
    approve: impl FnOnce(&Path, &str) -> Result<()>,
) -> Result<String> {
    let report = r
        .sandbox
        .as_ref()
        .filter(|report| {
            r.status == Status::Partial
                && !r.outstanding()
                && !report.patch.is_empty()
                && r.host == Some(false)
                && r.valid_host()
                && r.patch.is_empty()
        })
        .ok_or_else(|| Problem::blocked("Choose a completed sandbox patch in this project."))?;
    let manifest = serde_json::to_vec_pretty(&json!({
        "schema":"bolt.sandbox.export/1","task":r.task,"verified":false,
        "host_changes":false,"paths":"private copies","changes":report.changes,
        "patch_digest":hash_json("bolt.patch/1", &report.patch),
        "report_digest":report.digest()
    }))
    .map_err(|_| damaged())?;
    let artifacts = [
        ("change.patch", report.patch.as_bytes()),
        ("sandbox.json", &manifest[..]),
    ];
    let material = Material {
        receipt: r,
        path,
        clock,
        artifacts: &artifacts,
        domain: "bolt.sandbox.export/1",
    };
    let check = || {
        access.check_task(r, clock)?;
        clock
            .limits
            .permit(Some(&access.project), &[Right::Read, Right::Export])?;
        r.current()?;
        if store.read(&r.task)? != *r {
            return Err(Problem::stale("The sandbox result changed during review."));
        }
        let slot = Slot::open(path, &access.project)?;
        excludes(Some(access.private_state()), &slot.location, &slot.parent)?;
        for parent in report
            .changes
            .iter()
            .filter_map(|f| f.path.parent())
            .collect::<std::collections::BTreeSet<_>>()
        {
            clock.guard()?;
            excludes(Some(parent), &slot.location, &slot.parent)?;
        }
        report.check_export(access, clock)
    };
    material.process(Target::Confirm(Box::new(approve)), check)
}
