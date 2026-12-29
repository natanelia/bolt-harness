//! Test-only adapter for the decision inputs that BoltRepair can reach.
//! Run via scripts/model_decisions.py. The adapter gets facts, never the
//! verdict or exit code assigned to them by either model checker.
include!("../src/main.rs");

use checker::{Frozen, Observation, Phase};
use receipt::{Candidate, Receipt};

#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct Facts {
    route: String,
    stops: Vec<String>,
    base: String,
    change: String,
    observation: String,
    guests: u8,
    calls: u8,
    pending: bool,
}

// Construct typed rows, including concrete examples of each observation fault.
// The guest itself is intentionally absent. Use runtime recordings for that.
fn observe(checker: &Frozen, rule: &str) -> Vec<Observation> {
    checker
        .cases
        .iter()
        .map(|case| {
            let output = case
                .links
                .iter()
                .copied()
                .filter(|[from, to]| {
                    let a = case.removed.contains(from);
                    let b = case.removed.contains(to);
                    match rule {
                        "defective" => !a,
                        "correct" => !(a || b),
                        "bothRemoved" => a == b,
                        "clearAll" => false,
                        _ => panic!("Unknown filter"),
                    }
                })
                .collect();
            Observation {
                id: case.id,
                output,
                previous: case.links.clone(),
            }
        })
        .collect()
}

fn populate(f: &Facts, r: &mut Receipt, checker: &Frozen) -> Result<()> {
    let lang = r.base.language;
    match f.route.as_str() {
        "editedTests" => {
            let diff = lang.correct_patch().replace("graph.py", "test.py");
            edits::apply_patch(lang, &r.base.source, &diff)?;
            panic!("Changed test was permitted");
        }
        // Platform admission is an input to this test. No Docker calls.
        "noIsolation" => return Err(Problem::blocked("No isolation")),
        "changedDiff" => return Err(Problem::stale("Reviewed diff changed")),
        _ => (),
    }
    let rule = match f.base.as_str() {
        "none" => return Ok(()),
        "wrongFailure" => "correct",
        "noBaseline" => "missing",
        "reproduced" => "defective",
        _ => panic!("Unknown baseline"),
    };
    let rows = if rule == "missing" {
        vec![]
    } else {
        observe(checker, rule)
    };
    let b = checker.grade(Phase::Baseline, &r.base.manifest.revision, rows)?;
    if !b.reproduced {
        return Err(Problem::partial("Baseline did not reproduce"));
    }
    r.before = Some(b);
    let patch = match f.change.as_str() {
        "none" => return Ok(()),
        "correct" => lang.correct_patch(),
        "clearAll" => lang.wrong_patch(),
        "bothRemoved" => lang.both_removed_patch(),
        _ => panic!("Unknown patch"),
    };
    let source = edits::apply_patch(lang, &r.base.source, patch)?;
    r.candidate = Some(Candidate::seal(&r.base, &source)?);
    let mut revision = r.candidate_id().unwrap();
    let mut rows = observe(checker, &f.change);
    match f.observation.as_str() {
        "none" => return Ok(()),
        "complete" => (),
        "missing" => rows.clear(),
        "truncated" => {
            rows.pop();
        }
        "changedInventory" => rows.swap(0, 1),
        "mutatedInput" => rows[0].previous.clear(),
        "oldRevision" => {
            // A perfect result for a different revision cannot cover this one.
            revision = &r.base.manifest.revision;
            rows = observe(checker, "correct");
        }
        _ => panic!("Unknown observation"),
    }
    r.after = Some(checker.grade(Phase::Candidate, revision, rows)?);
    r.proof(checker)
}

fn prepare(f: &Facts, checker: &Frozen, clock: &Clock) -> Receipt {
    let route = match f.route.as_str() {
        "agent" => Route::Agent,
        "recipe" => Route::Recipe,
        "external" | "editedTests" | "noIsolation" | "changedDiff" => Route::External,
        _ => panic!("Unknown route"),
    };
    let mut r = Receipt::start(
        &"a".repeat(32),
        route,
        source::Snapshot::bundled(Language::Python),
        clock,
        checker,
    );
    r.usage.guest_attempts = f.guests;
    r.usage.model_calls = f.calls;
    if f.pending {
        r.unresolved_effects.push("b".repeat(32));
    }
    if let Err(p) = populate(f, &mut r, checker) {
        r.add_problem(p);
    }
    r
}

fn deliver(mut r: Receipt, stops: &[Problem], late: usize) -> serde_json::Value {
    let mut after = Vec::new();
    for (i, p) in stops.iter().enumerate() {
        if late & (1 << i) == 0 {
            r.add_problem(p.clone());
        } else {
            after.push(p.clone());
        }
    }
    r.decide();
    r.deliver(&after, 1).unwrap();
    // A verdict can have multiple causes. Each supplied cause must survive
    // even if it loses to a higher-priority reason.
    for stop in stops {
        assert!(r.problems.contains(stop));
    }
    let reasons: Vec<_> = r.problems.iter().map(|p| p.status).collect();
    json!({"status": r.status, "exit": r.status.code(), "reasons": reasons})
}

#[test]
fn replay_decisions() {
    use std::io::{BufRead, Write};
    let clock = Clock::new(Limits::new(120, 1024), Default::default());
    let checker = Frozen::new(guest::IMAGE);
    let mut out = std::io::BufWriter::new(std::fs::File::create_new("observed.jsonl").unwrap());
    let file = std::fs::File::open("inputs.jsonl").unwrap();
    writeln!(
        out,
        "{}",
        json!({"contract": checker.id, "runner": guest::IMAGE})
    )
    .unwrap();
    for (id, line) in std::io::BufReader::new(file).lines().enumerate() {
        let f: Facts = serde_json::from_str(&line.unwrap()).unwrap();
        let r = prepare(&f, &checker, &clock);
        let stops: Vec<_> = f
            .stops
            .iter()
            .map(|s| match s.as_str() {
                "cancelled" => Problem::new(Status::Cancelled, "Cancelled"),
                "revoked" => Problem::blocked("Policy revoked"),
                "exhausted" => Problem::exhausted("Out of time"),
                "stale" => Problem::stale("Working source changed"),
                _ => panic!("Unknown stop"),
            })
            .collect();
        // The delivery record can contain a source recheck and one clock
        // result. The clock reports cancellation ahead of budget exhaustion.
        let mut rows = vec![];
        for late in 0usize..(1 << stops.len()) {
            let selected = |status| {
                stops
                    .iter()
                    .enumerate()
                    .any(|(i, p)| late & (1 << i) != 0 && p.status == status)
            };
            if selected(Status::Blocked)
                || (selected(Status::Cancelled) && selected(Status::Exhausted))
            {
                continue;
            }
            // Only test a late stop on a prepared run that already has a
            // reason to stop, or has complete candidate evidence.
            if late == (1 << stops.len()) - 1
                && late != 0
                && r.problems.is_empty()
                && r.unresolved_effects.is_empty()
                && r.after.is_none()
            {
                continue;
            }
            let row = deliver(r.clone(), &stops, late);
            rows.push(json!({"late": late, "outcome": row}));
        }
        writeln!(out, "{}", json!({"id": id, "cases": rows})).unwrap();
    }
    out.flush().unwrap();
}
