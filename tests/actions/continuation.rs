use crate::common::*;
use serde_json::json;
use std::fs;

fn failed(repo: &Repo) -> Run {
    let r = repo.run(
        &[FIX, &["--max-edits", "1"]].concat(),
        &[inspect("src/view.ts"), change("r0", "s1", "Grey", "Blue")],
    );
    r.expect("failed", 1);
    r
}

#[test]
fn continue_fresh_task_after_a_failed_change_without_replaying_the_parent() {
    let repo = Repo::new();
    let parent = failed(&repo);
    let log = repo.state.join(format!("{}.nymcode", parent.task()));
    let original = fs::read(&log).unwrap();
    let args = [FIX, &["--from", parent.task()]].concat();
    let next = repo.run(
        &args,
        &[inspect("src/view.ts"), change("r1", "s1", "Blue", "Gray")],
    );
    next.expect("verified", 0);
    assert_ne!(next.task(), parent.task());
    assert_eq!(next.receipt()["parent"]["task"], parent.task());
    assert_eq!(next.receipt()["parent"]["revision"], parent.revision());
    assert_eq!(next.events[0]["parent"], next.receipt()["parent"]);
    assert_eq!(
        next.events
            .iter()
            .find(|e| e["event"] == "decision_required")
            .unwrap()["base"],
        "r1"
    );
    let usage = &next.receipt()["usage"];
    assert_eq!(usage["checks"], 3);
    assert_eq!(usage["decisions"], 2);
    assert_eq!(usage["edits"], 2);
    assert_eq!(fs::read(&log).unwrap(), original);
    repo.run(&["review", parent.task()], &[])
        .expect("failed", 1);
    repo.run(&["review", next.task()], &[])
        .expect("verified", 0);
    assert_eq!(repo.source(), SRC);
    let again = repo.run(&[FIX, &["--from", next.task()]].concat(), &[]);
    again.expect("blocked", 2);
    assert_eq!(again.events.len(), 1);
}

#[test]
fn continuation_cannot_weaken_checks_change_grants_or_resume_after_a_rejection() {
    let repo = Repo::new();
    let r = failed(&repo);
    let id = r.task();
    for argv in [
        vec![
            "fix",
            "drop checks",
            "--provider",
            "session",
            "--scope",
            "src",
            "--from",
            id,
        ],
        vec![
            "fix",
            "drop grants",
            "--provider",
            "session",
            "--file",
            "src/view.ts",
            "--contract",
            "cases.json",
            "--from",
            id,
        ],
        vec![
            "fix",
            "switch account",
            "--scope",
            "src",
            "--contract",
            "cases.json",
            "--from",
            id,
        ],
        vec![
            "ask",
            "investigate",
            "--provider",
            "session",
            "--context",
            "src",
            "--from",
            id,
        ],
    ] {
        let run = repo.run(&argv, &[]);
        assert!(matches!(run.code, 2 | 5), "{}", run.text);
        assert_eq!(run.events.len(), 1);
    }
    let args = [FIX, &["--from", id]].concat();
    repo.run(
        &[
            "review",
            id,
            "--record",
            "reject",
            "--revision",
            r.revision(),
            "--review-ms",
            "2000",
        ],
        &[],
    )
    .expect("failed", 1);
    repo.run(&args, &[]).expect("blocked", 2);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn identity_scope_and_checks_are_revalidated_before_any_dispatch() {
    let repo = Repo::new();
    let r = failed(&repo);
    let args = [FIX, &["--from", r.task()]].concat();
    let cases = fs::read_to_string(repo.work.join("cases.json")).unwrap();
    repo.write("cases.json", cases.replace("Gray", "Blue"));
    let swapped = repo.run(&args, &[]);
    swapped.expect("blocked", 2);
    assert_eq!(swapped.events.len(), 1);
    repo.write("cases.json", cases);
    repo.write("src/view.ts", format!("{SRC}// new revision\n"));
    let stale = repo.run(&args, &[]);
    stale.expect("stale", 5);
    assert_eq!(stale.events.len(), 1);
}

#[test]
fn attach_a_frozen_contract_to_an_unverified_proposal_for_zero_decisions() {
    let repo = Repo::new();
    let draft = repo.run(
        &["fix", "Use Gray", "--provider", "session", "--scope", "src"],
        &[
            inspect("src/view.ts"),
            change("r0", "s1", "Grey", "Gray"),
            json!({"op":"finish","answer":"Check pending"}),
        ],
    );
    draft.expect("partial", 5);
    let r = repo.run(&[FIX, &["--from", draft.task()]].concat(), &[]);
    r.expect("verified", 0);
    assert_eq!(r.revision(), draft.revision());
    assert_eq!(r.receipt()["usage"]["checks"], 2);
    assert_eq!(r.receipt()["usage"]["decisions"], 0);
    assert_eq!(r.receipt()["usage"]["codex_invocations"], 0);
    assert!(!r.text.contains("decision_required"));
    assert_eq!(repo.source(), SRC);
}

#[test]
fn restored_revision_uses_budget_and_never_restores_old_handles() {
    let repo = Repo::new();
    let parent = failed(&repo);
    let args = [FIX, &["--from", parent.task()]].concat();
    let limited = repo.run(&[&args[..], &["--max-edits", "1"]].concat(), &[]);
    limited.expect("failed", 1);
    assert_eq!(limited.receipt()["usage"]["decisions"], 0);
    assert_eq!(limited.receipt()["usage"]["edits"], 1);
    let next = repo.run(&args, &[change("r1", "s1", "Blue", "Gray")]);
    assert_ne!(next.code, 0);
    assert_eq!(next.receipt()["usage"]["edits"], 1);
    assert_eq!(next.revision(), parent.revision());
    assert_eq!(repo.source(), SRC);
}

#[test]
fn a_fork_can_rewind_without_mutating_a_verified_parent() {
    let repo = Repo::new();
    let r = repo.run(
        FIX,
        &[
            inspect("src/view.ts"),
            change("r0", "s1", "Grey", "Blue"),
            inspect("src/view.ts"),
            change("r1", "s2", "Blue", "Gray"),
        ],
    );
    r.expect("verified", 0);
    let list = repo.run(&["revisions", r.task(), "--at", "r1"], &[]);
    list.expect("answered", 0);
    let rows = list.last()["result"]["revisions"].as_array().unwrap();
    assert_eq!(rows.len(), 2);
    assert!(list.text.contains("Blue"));
    assert_eq!(rows[1]["revision"], r.revision());
    let first = rows[0]["revision"].as_str().unwrap();
    let args = [FIX, &["--fork", r.task(), "--at", first]].concat();
    let next = repo.run(
        &args,
        &[inspect("src/view.ts"), change("r1", "s1", "Blue", "Gray")],
    );
    next.expect("verified", 0);
    assert_eq!(next.receipt()["parent"]["branch"], 1);
    assert_eq!(next.receipt()["parent"]["revision"], first);
    assert_eq!(next.revision(), r.revision());
    let fresh = repo.run(
        &[FIX, &["--fork", r.task()]].concat(),
        &[json!({"op":"finish","answer":"Separate request remains incomplete."})],
    );
    fresh.expect("partial", 5);
    assert_eq!(fresh.receipt()["usage"]["decisions"], 1);
    repo.run(
        &[FIX, &["--fork", r.task(), "--at", &first[..12]]].concat(),
        &[],
    )
    .expect("blocked", 2);
    repo.run(&["review", r.task()], &[]).expect("verified", 0);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn a_torn_parent_cannot_supply_historical_patches() {
    let repo = Repo::new();
    let r = failed(&repo);
    let path = repo.state.join(format!("{}.nymcode", r.task()));
    let mut body = fs::read(&path).unwrap();
    body.pop();
    fs::write(&path, body).unwrap();
    for args in [
        vec!["revisions", r.task(), "--at", "r1"],
        [FIX, &["--fork", r.task()]].concat(),
    ] {
        let result = repo.run(&args, &[]);
        result.expect("unresolved", 6);
        assert!(!result.text.contains("Blue"));
    }
}
