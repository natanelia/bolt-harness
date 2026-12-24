//! Inert exports only. Reconstruct both directions from the private receipt.
//! A successful round trip is never permission to change the host.
use super::*;
use crate::{policy::Right, problem::digest, source::Manifest};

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

fn install(
    path: &Path,
    receipt: &Receipt,
    clock: &Clock,
    domain: &str,
    artifacts: &[(&str, &[u8])],
    check: impl Fn() -> Result<()>,
) -> Result<()> {
    let authorize = || {
        clock.guard()?;
        receipt.basis()?;
        receipt
            .limits
            .permit(Some(&receipt.scope.root), &[Right::Export])
    };
    authorize()?;
    check()?;
    let directory = fresh(path, Some(&receipt.scope.root))?;
    for (name, data) in artifacts {
        authorize()?;
        check_destination(path, &directory, &receipt.scope.root)?;
        put(&directory, name, data)?;
    }
    // A replaced or damaged output cannot acquire a completion marker.
    for (name, data) in artifacts {
        if read_checked(&directory, name, data.len())? != *data {
            return Err(Problem::recovery(
                "An exported artifact changed before completion.",
            ));
        }
    }
    let payloads: Vec<_> = artifacts.iter().map(|(_, bytes)| *bytes).collect();
    let seal = digest(domain, &payloads);
    authorize()?;
    check()?;
    check_destination(path, &directory, &receipt.scope.root)?;
    clock.guard()?;
    put(&directory, "COMPLETE", seal.as_bytes())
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
            manifests.push(Manifest::new(path, previous.mode, &files[path]));
        }
        let postimage = serde_json::to_vec_pretty(&manifests).unwrap();
        let record = serde_json::to_vec_pretty(&json!({
            "schema":"bolt.inverse/1", "task":r.task,
            "requires":r.revision, "restores":scope.revision, "matches_checkout":installed,
            "forward_patch":hash_json("bolt.patch/1",&r.patch),
            "inverse_patch":hash_json("bolt.patch/1",&patch),
            "restore_files":restores, "remove_created_files":removes,
            "host_changes":false, "verified":false, "checks_run":0,
            "scope":"Private round trip only. Recheck every preimage and obtain exclusive access before any host change."
        })).unwrap();
        Ok(Self {
            postimage,
            patch,
            record,
        })
    }
}

pub fn export(r: &Receipt, path: &Path, kind: Package, clock: &Clock) -> Result<usize> {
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
            if with_undo {
                let original = r.scope.revalidate()?;
                r.validate_evidence(&original, None)?;
                let files = edit::apply(&r.scope, &original, &r.patch)?;
                inverse = Some(Inverse::new(r, &original, &files, false)?);
                "bolt.export-with-undo/1"
            } else {
                inverse = None;
                "bolt.export/1"
            }
        }
        Package::Undo => {
            let (files, id) = r.scope.postimage(&r.revision)?;
            let original = edit::recover_base(&r.scope, &files, &r.patch)?;
            r.validate_evidence(&original, None)?;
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
    install(path, r, clock, domain, &artifacts, || {
        if let Some(expected) = &post_id {
            let (files, current) = r.scope.postimage(&r.revision)?;
            if current != *expected {
                return Err(Problem::stale(
                    "A postimage changed identity while preparing the inverse.",
                ));
            }
            let original = edit::recover_base(&r.scope, &files, &r.patch)?;
            r.validate_evidence(&original, None)
        } else {
            r.current()
        }
    })?;
    Ok(inverse.map_or(0, |item| item.patch.len()))
}
