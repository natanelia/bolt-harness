//! Portable, advisory review. An exported checksum detects ordinary damage.
//! It authenticates neither the author nor a past run. This module cannot
//! return a local verification verdict, grant permission, or execute a patch.
use crate::{
    checker::{self, Frozen, Language, Observation, Phase, TOTAL},
    edits::{self, MAX_PATCH},
    guest::IMAGE,
    problem::{Problem, Result, digest, valid_hex},
    receipt::{Candidate, SCHEMA},
    source::{Manifest, read_checked, root},
};
use serde::{Deserialize, Serialize, de::IgnoredAny};
use std::path::Path;

#[derive(Deserialize)]
struct Report {
    schema: String,
    task: String,
    contract: Contract,
    policy: String,
    status: String,
    exit: i32,
    environment: Environment,
    base: Manifest,
    candidate: Manifest,
    before: Summary,
    after: Summary,
    unresolved_effects: Vec<IgnoredAny>,
    host_changes: Vec<IgnoredAny>,
    reasons: Vec<IgnoredAny>,
}
#[derive(Deserialize)]
struct Contract {
    id: String,
    digest: String,
    required: usize,
}
#[derive(Deserialize)]
struct Environment {
    language: Language,
    runner: String,
}
#[derive(Deserialize)]
struct Summary {
    revision: String,
    phase: Phase,
    inventory: usize,
    passed: usize,
    failed: usize,
    skips: usize,
    reproduced: bool,
    previous_unchanged: bool,
    witness: Observation,
    boundary: Observation,
}

#[derive(Serialize, Debug)]
pub struct Inspection {
    pub task: String,
    pub base: Manifest,
    pub candidate: Manifest,
    pub patch: String,
    pub recorded_before: Observation,
    pub recorded_after: Observation,
    pub checks_rerun: bool,
    pub authenticated: bool,
    pub live_preimages_checked: bool,
    pub scope: &'static str,
}

pub fn inspect(path: &Path) -> Result<Inspection> {
    let (_, dir) = root(path)?;
    let patch = read_checked(&dir, "change.patch", MAX_PATCH)?;
    let base = read_checked(&dir, "base.json", 2048)?;
    let proof = read_checked(&dir, "receipt.json", 64 * 1024)?;
    let mark = read_checked(&dir, "COMPLETE", 64)?;
    let invalid = || {
        Problem::blocked(
            "The export is incomplete or inconsistent. No imported evidence was trusted.",
        )
    };
    if digest("bolt.export/1", &[&patch, &base, &proof]).as_bytes() != mark {
        return Err(invalid());
    }
    let base: Manifest = serde_json::from_slice(&base).map_err(|_| invalid())?;
    let claim: Report = serde_json::from_slice(&proof).map_err(|_| invalid())?;
    let patch = String::from_utf8(patch).map_err(|_| invalid())?;
    let lang = claim.environment.language;
    let f = Frozen::new(IMAGE);
    if claim.schema != SCHEMA
        || claim.policy != checker::POLICY
        || claim.contract.id != checker::VERSION
        || claim.contract.digest != f.id
        || claim.environment.runner != IMAGE
        || claim.contract.required != TOTAL
    {
        return Err(Problem::stale(
            "This export uses another policy, checker or guest profile.",
        ));
    }
    if !valid_hex(&claim.task, 32)
        || claim.status != "verified"
        || claim.exit != 0
        || !claim.reasons.is_empty()
        || !claim.unresolved_effects.is_empty()
        || !claim.host_changes.is_empty()
        || base != claim.base
        || base.mode > 0o777
    {
        return Err(invalid());
    }
    let source = [
        lang.source().to_owned(),
        lang.source().replace('\n', "\r\n"),
    ]
    .into_iter()
    .find(|s| Manifest::new(lang.file(), base.mode, s) == base)
    .ok_or_else(invalid)?;
    let updated = edits::apply_patch(lang, &source, &patch)?;
    let candidate = Candidate {
        manifest: Manifest::new(lang.file(), base.mode, &updated),
        patch,
    };
    if claim.candidate != candidate.manifest
        || edits::canonical(lang, &source, &updated) != candidate.patch
    {
        return Err(invalid());
    }
    let witness = &f.cases[0];
    let boundary = &f.cases[1];
    for (phase, summary, manifest) in [
        (Phase::Baseline, &claim.before, &base),
        (Phase::Candidate, &claim.after, &candidate.manifest),
    ] {
        if summary.phase != phase
            || summary.revision != manifest.revision
            || summary.inventory != TOTAL
            || summary.passed.checked_add(summary.failed) != Some(TOTAL)
            || summary.skips != 0
            || !summary.previous_unchanged
            || summary.witness.id != witness.id
            || summary.witness.previous != witness.links
            || summary.boundary.id != boundary.id
            || summary.boundary.output != boundary.links
            || summary.boundary.previous != boundary.links
        {
            return Err(invalid());
        }
    }
    if !claim.before.reproduced
        || claim.before.failed == 0
        || claim.after.reproduced
        || claim.after.failed != 0
        || claim.before.witness.output != witness.links[..2]
        || claim.after.witness.output != witness.expected()
    {
        return Err(invalid());
    }
    Ok(Inspection {
        task: claim.task,
        base,
        candidate: candidate.manifest,
        patch: candidate.patch,
        recorded_before: claim.before.witness,
        recorded_after: claim.after.witness,
        checks_rerun: false,
        authenticated: false,
        live_preimages_checked: false,
        scope: "Portable inspection of bundle consistency and recorded witness only. No local verdict or authority.",
    })
}
