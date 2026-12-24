mod common;
use common::*;
use serde_json::{Value, json};
use std::fs;

fn rows(run: &Run) -> Vec<&Value> {
    run.events
        .iter()
        .filter(|v| v["operation"] == "obligation")
        .map(|v| &v["data"])
        .collect()
}

#[test]
fn an_absence_depends_on_selected_files_and_an_unrelated_span_survives() {
    let repo = Repo::new();
    repo.write("src/util.py", "number = 42\n");
    let run = repo.run(
        FIX,
        &[
            inspect("src/util.py"),
            json!({"op":"inspect","path":"","query":"Gray"}),
            json!({"op":"inspect","path":"src/util.py","query":"Gray"}),
            inspect("src/view.ts"),
            change("r0", "s2", "Grey", "Gray"),
        ],
    );
    run.expect("verified", 0);
    let summary = &run.receipt()["obligations"];
    assert_eq!(summary["stale"], 2);
    assert_eq!(summary["current"], 2);
    let details = repo.run(&["explain", run.task()], &[]);
    details.expect("verified", 0);
    let evidence = rows(&details);
    let lookup = |id: &str| evidence.iter().copied().find(|r| r["id"] == id).unwrap();
    assert_eq!(lookup("lookup.1")["state"], "supported");
    assert_eq!(lookup("lookup.2")["criterion"], "literal absent");
    assert_eq!(lookup("lookup.2")["scope"], "entire selection");
    assert_eq!(lookup("lookup.2")["state"], "stale");
    assert_eq!(lookup("lookup.3")["state"], "supported");
    assert_eq!(lookup("lookup.4")["state"], "stale");
    assert_eq!(lookup("candidate.3")["preserve"], true);
    assert_eq!(lookup("candidate.3")["scope"], run.revision());
    assert_eq!(lookup("candidate.3")["state"], "supported");
    assert_eq!(lookup("intent")["state"], "open");
    repo.write("src/extra.py", "other = 2\n");
    let stale = repo.run(&["explain", run.task()], &[]);
    stale.expect("stale", 5);
    assert_eq!(stale.receipt()["obligations"]["current"], 0);
    assert!(
        rows(&stale)
            .iter()
            .filter(|v| v["verifier"] == "exact source" || v["origin"] == "operator contract")
            .all(|v| v["state"] == "stale")
    );
}

#[test]
fn a_failed_case_and_missing_evidence_are_different() {
    let repo = Repo::new();
    let run = repo.run(
        &[FIX, &["--max-edits", "1"]].concat(),
        &[inspect("src/view.ts"), change("r0", "s1", "Grey", "Blue")],
    );
    run.expect("failed", 1);
    let details = repo.run(&["explain", run.task()], &[]);
    let failed: Vec<_> = rows(&details)
        .into_iter()
        .filter(|v| v["state"] == "contradicted")
        .collect();
    assert_eq!(failed.len(), 1);
    assert_eq!(failed[0]["criterion"], "new label");
    let run = repo.run(
        FIX,
        &[json!({"op":"finish","answer":"needs review","refs":[]})],
    );
    run.expect("partial", 5);
    let details = repo.run(&["explain", run.task()], &[]);
    assert_eq!(
        rows(&details)
            .iter()
            .filter(|v| v["state"] == "unavailable")
            .count(),
        3
    );
}

#[test]
fn no_query_or_unrequested_source_body_is_persisted() {
    let repo = Repo::new();
    repo.write("src/util.py", "internal_value = 9231684\n");
    let run = repo.run(
        ASK,
        &[
            json!({"op":"inspect","path":"","query":"unrelated lookup"}),
            inspect("src/view.ts"),
            finish(),
        ],
    );
    run.expect("answered", 0);
    let details = repo.run(&["explain", run.task()], &[]);
    let data = fs::read(repo.state.join(format!("{}.bolt", run.task()))).unwrap();
    for text in [
        String::from_utf8_lossy(&data).as_ref(),
        details.text.as_str(),
    ] {
        assert!(!text.contains("unrelated lookup"));
        assert!(!text.contains("9231684"));
    }
}

#[test]
fn a_passing_patch_can_wait_for_a_cited_explanation_without_another_check() {
    let repo = Repo::new();
    let args = [FIX, &["--explain-change", "--max-edits", "1"]].concat();
    let run=repo.run(&args,&[
        inspect("src/view.ts"),
        change("r0","s1","Grey","Gray"),
        json!({"op":"finish","answer":"Missing evidence","refs":[]}),
        json!({"op":"finish","answer":"The label now uses Gray. The saved value stays 42.","refs":["s2"]})
    ]);
    run.expect("verified", 0);
    let r = run.receipt();
    assert_eq!(r["usage"]["checks"], 2);
    assert_eq!(r["usage"]["edits"], 1);
    assert_eq!(r["usage"]["invalid_actions"], 1);
    assert_eq!(r["references"][0]["revision"], run.revision());
    assert!(r["first_eligible_us"].as_u64().unwrap() < r["elapsed_us"].as_u64().unwrap());
    assert!(
        run.events
            .iter()
            .any(|e| e["pending"] == "explain_change" && e["edits_left"] == 0)
    );
    repo.run(&["review", run.task()], &[]).expect("verified", 0);
}

#[test]
fn a_budget_stop_retains_the_patch_and_the_explanation_requirement() {
    let repo = Repo::new();
    let args = [FIX, &["--explain-change", "--max-decisions", "2"]].concat();
    let run = repo.run(
        &args,
        &[inspect("src/view.ts"), change("r0", "s1", "Grey", "Gray")],
    );
    run.expect("exhausted", 3);
    assert!(run.receipt()["first_eligible_us"].is_number());
    let next = [FIX, &["--from", run.task()]].concat();
    repo.run(&next, &[]).expect("blocked", 2);
    let next = [next, vec!["--explain-change", "--max-edits", "1"]].concat();
    let resumed = repo.run(&next, &[inspect("src/view.ts"), finish()]);
    resumed.expect("verified", 0);
    assert_eq!(run.revision(), resumed.revision());
    assert_eq!(repo.source(), SRC);
}

#[test]
fn an_attempt_to_mutate_the_retained_candidate_is_denied() {
    let repo = Repo::new();
    let run = repo.run(
        &[FIX, &["--explain-change"]].concat(),
        &[
            inspect("src/view.ts"),
            change("r0", "s1", "Grey", "Gray"),
            change("r1", "s2", "Gray", "Blue"),
        ],
    );
    run.expect("blocked", 2);
    assert_eq!(run.receipt()["usage"]["edits"], 1);
    assert_eq!(run.receipt()["usage"]["checks"], 2);
    assert!(
        run.receipt()["after"]["failures"]
            .as_array()
            .unwrap()
            .is_empty()
    );
    assert_eq!(repo.source(), SRC);
}

#[test]
fn a_missing_expectation_identifies_one_example_without_dispatch() {
    let repo = Repo::new();
    repo.write("cases.json",r#"{"kind":"text","cases":[{"name":"cart total","path":"src/view.ts","literal":"x","before":1}]}"#);
    let run = repo.run(FIX, &[]);
    run.expect("blocked", 2);
    assert!(run.text.contains("example 1 (cart total)"));
    assert_eq!(run.events.len(), 1);
}
