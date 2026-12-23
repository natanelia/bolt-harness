//! Offline failure injection. All synthesized outcomes are compiled out of bh.
use crate::{
    checker::{Frozen, Language, Observation, Phase},
    edits::{Route, apply_patch},
    guest::IMAGE,
    problem::Status,
    receipt::{Candidate, Judgment, Receipt, Review},
    runtime::{Clock, Limits, Metrics, wall_ms},
    source::Snapshot,
    store::{self, Record, Store},
};
use std::fs;

fn synthetic() -> Receipt {
    let clock = Clock::new(Limits::new(120, 1024), Default::default());
    let l = Language::Python;
    let f = Frozen::new(IMAGE);
    let base = Snapshot::bundled(l);
    let source = apply_patch(l, &base.source, l.correct_patch()).unwrap();
    let mut r = Receipt::start(&store::id().unwrap(), Route::External, base, &clock, &f);
    r.candidate = Some(Candidate::seal(&r.base, &source).unwrap());
    let old = r.base.manifest.revision.clone();
    let new = r.candidate_id().unwrap().to_owned();
    let span = |r: &mut Receipt, name: &'static str, rev: &str| {
        let t = r.trace.start(&clock, name, rev);
        r.trace.finish(&clock, &r.task, t, Metrics::default(), None);
    };
    span(&mut r, "setup", "working");
    span(&mut r, "import", &old);
    span(&mut r, "isolation", &old);
    for (phase, name, rev) in [
        (Phase::Baseline, "baseline", old.clone()),
        (Phase::Candidate, "candidate", new.clone()),
    ] {
        if phase == Phase::Candidate {
            span(&mut r, "external_diff", &old);
            span(&mut r, "seal", &old);
        }
        let mark = r.trace.start(&clock, name, &rev);
        let rows = f
            .cases
            .iter()
            .map(|c| {
                let output = if phase == Phase::Baseline {
                    c.links
                        .iter()
                        .copied()
                        .filter(|[from, _]| !c.removed.contains(from))
                        .collect()
                } else {
                    c.expected()
                };
                Observation {
                    id: c.id,
                    output,
                    previous: c.links.clone(),
                }
            })
            .collect();
        let e = f.grade(phase, &rev, rows).unwrap();
        match phase {
            Phase::Baseline => r.before = Some(e),
            Phase::Candidate => r.after = Some(e),
        }
        r.usage.guest_attempts += 1;
        r.trace.finish(
            &clock,
            &r.task,
            mark,
            Metrics {
                command_exit: Some(0),
                driver_exit: Some(0),
                bytes_in: 40,
                bytes_out: 25,
                first_byte_us: Some(clock.elapsed()),
                qemu_cpu_us: Some(1),
                qemu_elapsed_us: Some(2),
                guest_uptime_at_driver_us: Some(1),
                guest_driver_us: Some(1),
                qemu_rss_kib: Some(100),
                worker_rss_kib: Some(5),
                ..Default::default()
            },
            None,
        );
    }
    let mark = r.trace.start(&clock, "acceptance", &new);
    r.trace.first_valid_candidate_us = Some(clock.elapsed());
    r.trace
        .finish(&clock, &r.task, mark, Metrics::default(), None);
    r.elapsed_us = clock.elapsed();
    r.decide();
    assert_eq!(r.status, Status::Verified);
    r.current(wall_ms()).unwrap();
    r
}

#[test]
fn positive_verdict_requires_every_input_and_current_evidence() {
    let r = synthetic();
    let check = |alter: fn(&mut Receipt)| {
        let mut changed = r.clone();
        alter(&mut changed);
        assert!(changed.current(wall_ms()).is_err());
        changed.refresh();
        assert_ne!(changed.status, Status::Verified);
    };
    check(|r| r.after = None);
    check(|r| {
        r.after.as_mut().unwrap().rows.pop();
    });
    check(|r| r.after.as_mut().unwrap().rows[0].output.clear());
    check(|r| r.after.as_mut().unwrap().revision = "old".into());
    check(|r| r.before.as_mut().unwrap().reproduced = false);
    check(|r| r.trace.spans[1].metrics.truncated = true);
    check(|r| r.trace.first_valid_candidate_us = None);
    check(|r| r.trace.spans[3].metrics.worker_rss_kib = None);
    check(|r| r.trace.memory.qemu_peak_rss_kib = Some(123));
    check(|r| r.trace.spans[1].operation = "injected".into());
    check(|r| r.candidate.as_mut().unwrap().manifest.mode = 0o777);
    check(|r| r.candidate.as_mut().unwrap().patch = Language::Python.wrong_patch().into());
    check(|r| r.policy = "changed".into());
    check(|r| r.runner = "changed".into());
    check(|r| r.unresolved_effects.push("lost-ack".into()));
    check(|r| r.usage.outstanding_microusd = 1);
    check(|r| r.limits.seconds = 0);
    check(|r| r.trace.spans[1].parents.clear());
    assert_eq!(
        r.current(r.valid_until_ms).unwrap_err().status,
        Status::Stale
    );
    assert_eq!(
        r.current(r.started_ms - 1).unwrap_err().status,
        Status::Stale
    );
}

#[test]
fn losing_any_durability_barrier_never_makes_a_terminal_receipt() {
    let r = synthetic();
    let dir = tempfile::tempdir().unwrap();
    let db = Store::open(Some(&dir.path().join("state")), None, true).unwrap();
    let file = dir.path().join("state").join(format!("{}.bolt", r.task));
    let mut j = db.journal(&r).unwrap();
    let mut lengths = vec![fs::metadata(&file).unwrap().len()];
    for e in [r.before.as_ref().unwrap(), r.after.as_ref().unwrap()] {
        if e.phase == Phase::Candidate {
            j.append(&Record::Sealed {
                candidate: r.candidate.clone().unwrap(),
            })
            .unwrap();
        }
        let effect = store::id().unwrap();
        j.append(&Record::Intent {
            effect: effect.clone(),
            phase: e.phase,
            revision: e.revision.clone(),
        })
        .unwrap();
        let pending = db.load(&r.task).unwrap_err();
        assert_eq!(pending.status, Status::Unresolved);
        assert!(pending.reason.contains(&effect));
        lengths.push(fs::metadata(&file).unwrap().len());
        j.append(&Record::Settled {
            effect,
            observation_digest: Some(e.observation_digest.clone()),
        })
        .unwrap();
        assert_eq!(db.load(&r.task).unwrap_err().status, Status::Unresolved);
        lengths.push(fs::metadata(&file).unwrap().len());
    }
    j.append(&Record::Final {
        receipt: Box::new(r.clone()),
    })
    .unwrap();
    drop(j);
    assert_eq!(db.load(&r.task).unwrap(), r);
    let bytes = fs::read(&file).unwrap();
    lengths.push(bytes.len() as u64);
    for boundary in lengths {
        let mut damaged = bytes.clone();
        damaged[boundary as usize - 1] ^= 0x80;
        fs::write(&file, &damaged).unwrap();
        assert_eq!(db.load(&r.task).unwrap_err().status, Status::Unresolved);
    }
}

#[test]
fn human_feedback_is_separate_bound_and_create_only() {
    let r = synthetic();
    let dir = tempfile::tempdir().unwrap();
    let db = Store::open(Some(&dir.path().join("state")), None, true).unwrap();
    let mut review = Review {
        revision: "stale".into(),
        task: r.task.clone(),
        decision: Judgment::Reject,
        review_ms: 891,
        recorded_ms: wall_ms(),
    };
    assert!(db.record_review(&r, review.clone()).is_err());
    review.revision = r.candidate_id().unwrap().into();
    db.record_review(&r, review.clone()).unwrap();
    assert!(db.record_review(&r, review.clone()).is_err());
    assert_eq!(db.review(&r).unwrap(), Some(review));
    assert_eq!(r.status, Status::Verified);
}

#[test]
fn export_is_inert_create_only_and_has_no_private_payload() {
    let r = synthetic();
    let root = tempfile::tempdir().unwrap();
    let out = root.path().join("result");
    store::export(&out, &r, None).unwrap();
    assert!(store::export(&out, &r, None).is_err());
    let body = fs::read_to_string(out.join("receipt.json")).unwrap();
    assert!(!body.contains("\"source\""));
    assert!(!body.contains("\"rows\""));
    assert_eq!(
        fs::read_to_string(out.join("change.patch")).unwrap(),
        r.candidate.as_ref().unwrap().patch
    );
    assert!(out.join("COMPLETE").is_file());
    let inspection = crate::bundle::inspect(&out).unwrap();
    assert!(
        !inspection.checks_rerun && !inspection.authenticated && !inspection.live_preimages_checked
    );
    assert_eq!(inspection.task, r.task);
    fs::write(out.join("change.patch"), Language::Python.wrong_patch()).unwrap();
    assert!(crate::bundle::inspect(&out).is_err());
    let mut stale = r.clone();
    stale.after = None;
    assert!(store::export(&root.path().join("missing"), &stale, None).is_err());
    assert!(!root.path().join("missing").exists());
}
