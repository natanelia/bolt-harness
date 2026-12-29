use crate::common::*;
use serde_json::{Value, json};
use std::fs;

fn contract(r: &Repo) -> Value {
    serde_json::from_slice(&fs::read(r.work.join("cases.json")).unwrap()).unwrap()
}

fn expanded(r: &Repo, expected: u8) {
    let mut plan = contract(r);
    plan["cases"].as_array_mut().unwrap().push(json!({
        "name":"keep exported binding", "path":"src/view.ts",
        "literal":"export const label", "before":1, "after":expected
    }));
    r.write("additional.json", plan.to_string());
}

fn check(r: &Repo, task: &str, contract: &str, other: &[&str]) -> Run {
    r.run(
        &[
            &[
                "check",
                "--candidate",
                task,
                "--scope",
                "src",
                "--contract",
                contract,
            ][..],
            other,
        ]
        .concat(),
        &[],
    )
}

#[test]
fn fresh_grades_are_independent_and_cannot_mutate_the_original_claim() {
    let r = Repo::new();
    let prior = r.fix();
    let id = prior.task();
    let file = r.state.join(format!("{id}.nymcode"));
    let journal = fs::read(&file).unwrap();
    for expected in [1, 0] {
        expanded(&r, expected);
        let child = check(&r, id, "additional.json", &["--bare", "--print"]);
        let (label, exit) = if expected == 1 {
            ("verified", 0)
        } else {
            ("failed", 1)
        };
        child.expect(label, exit);
        let grade = child.receipt();
        assert_ne!(child.task(), id);
        assert_eq!(child.revision(), prior.revision());
        assert_eq!(grade["provider"], "none");
        assert_eq!(grade["usage"]["decisions"], 0);
        assert_eq!(grade["usage"]["checks"], 2);
        assert_eq!(grade["parent"]["task"], id);
        assert_eq!(grade["parent"]["branch"], 1);
        assert_eq!(
            grade["parent"]["regrade"]["original"]["contract"],
            prior.receipt()["contract"]
        );
        assert_eq!(grade["parent"], child.events[0]["parent"]);
        assert_eq!(grade["before"]["passed"], 4);
        assert_eq!(grade["after"]["passed"], 3 + expected);
        assert_eq!(grade["first_eligible_us"].is_null(), expected == 0);
        let review = r.run(&["review", child.task()], &[]);
        review.expect(label, exit);
        assert_eq!(review.receipt(), grade);
        assert_eq!(fs::read(&file).unwrap(), journal);
        assert_eq!(r.source(), SRC);
        assert_eq!(r.run(&["review", id], &[]).receipt(), prior.receipt());
    }
}

#[test]
fn regrade_an_earlier_failed_attempt_by_full_identity() {
    let r = Repo::new();
    let parent = r.run(
        FIX,
        &[
            inspect("src/view.ts"),
            change("r0", "s1", "Grey", "Blue"),
            change("r1", "s2", "Blue", "Gray"),
        ],
    );
    parent.expect("verified", 0);
    let list = r.run(&["revisions", parent.task()], &[]);
    let first = list.last()["result"]["revisions"][0]["revision"]
        .as_str()
        .unwrap();
    let failed = check(
        &r,
        parent.task(),
        "cases.json",
        &["--expected-revision", first],
    );
    failed.expect("failed", 1);
    assert_eq!(failed.revision(), first);
    assert_eq!(failed.receipt()["parent"]["branch"], 1);
    assert_eq!(failed.receipt()["usage"]["decisions"], 0);
    assert_eq!(failed.receipt()["after"]["failures"], json!(["new label"]));
    let verified = check(&r, parent.task(), "cases.json", &[]);
    verified.expect("verified", 0);
    assert_eq!(verified.revision(), parent.revision());
    assert_eq!(verified.receipt()["parent"]["branch"], 2);
    for invalid in [&first[..8], "r1", &"a".repeat(64)] {
        let denied = check(
            &r,
            parent.task(),
            "cases.json",
            &["--expected-revision", invalid],
        );
        denied.expect("blocked", 2);
        assert_eq!(denied.events.len(), 1);
    }
}

#[test]
fn a_weakened_selection_or_replaced_check_never_reaches_dispatch() {
    let r = Repo::new();
    let parent = r.fix();
    for variant in 0..4 {
        let mut updated = contract(&r);
        let cases = updated["cases"].as_array_mut().unwrap();
        match variant {
            0 => {
                cases.remove(0);
            }
            1 => cases.swap(0, 1),
            2 => cases[1]["after"] = json!(0),
            _ => cases[0]["name"] = json!("other"),
        }
        r.write("changed.json", updated.to_string());
        let denied = check(&r, parent.task(), "changed.json", &[]);
        denied.expect("blocked", 2);
        assert_eq!(denied.events.len(), 1);
        assert!(denied.text.contains("Keep the original checks"));
    }
    for extra in [
        &["--patch", "never.patch"][..],
        &["--from", parent.task()],
        &["--fork", parent.task()],
    ] {
        check(&r, parent.task(), "cases.json", extra).expect("blocked", 2);
    }
    r.run(
        &["check", "--candidate", parent.task(), "--scope", "src"],
        &[],
    )
    .expect("blocked", 2);
    r.write("other.ts", "unrelated");
    let scope = check(&r, parent.task(), "cases.json", &["--read", "other.ts"]);
    scope.expect("stale", 5);
    assert_eq!(scope.events.len(), 1);
    r.write("src/view.ts", "changed\n");
    let stale = check(&r, parent.task(), "cases.json", &[]);
    stale.expect("stale", 5);
    assert_eq!(stale.events.len(), 1);
    assert_eq!(r.source(), "changed\n");
}

#[test]
fn torn_or_missing_candidate_cannot_start_a_check() {
    let r = Repo::new();
    let parent = r.fix();
    let file = r.state.join(format!("{}.nymcode", parent.task()));
    let mut bytes = fs::read(&file).unwrap();
    bytes.pop();
    fs::write(&file, &bytes).unwrap();
    let failed = check(&r, parent.task(), "cases.json", &[]);
    failed.expect("unresolved", 6);
    assert_eq!(failed.events.len(), 1);
    assert_eq!(fs::read(file).unwrap(), bytes);
    let missing = check(&r, &"0".repeat(32), "cases.json", &[]);
    assert!(missing.code != 0 && missing.events.len() == 1);
}

fn branch<'a>(parent: &'a str, plan: &'a str) -> Vec<&'a str> {
    vec![
        "fix",
        "Keep Gray but make the label private.",
        "--provider",
        "session",
        "--scope",
        "src",
        "--fork",
        parent,
        "--contract",
        plan,
    ]
}

#[test]
fn a_new_goal_can_repair_a_retained_patch_under_an_expanded_contract() {
    let repo = Repo::new();
    let parent = repo.fix();
    parent.expect("verified", 0);
    let path = repo.state.join(format!("{}.nymcode", parent.task()));
    let original = fs::read(&path).unwrap();

    expanded(&repo, 0);
    let args = branch(parent.task(), "additional.json");
    let budget = repo.run(&[args.as_slice(), &["--max-edits", "1"]].concat(), &[]);
    budget.expect("failed", 1);
    assert_eq!(budget.receipt()["usage"]["decisions"], 0);
    assert_eq!(budget.receipt()["after"]["passed"], 3);
    let result = repo.run(
        &args,
        &[
            inspect("src/view.ts"),
            change("r1", "s1", "export const label", "const label"),
        ],
    );
    result.expect("verified", 0);
    let r = result.receipt();
    assert_ne!(parent.revision(), result.revision());
    assert_eq!(r["parent"]["task"], parent.task());
    assert_eq!(r["parent"]["revision"], parent.revision());
    assert_eq!(
        r["parent"]["extension"]["contract"],
        parent.receipt()["contract"]
    );
    assert_eq!(r["parent"]["extension"]["counts"], 3);
    assert_eq!(result.events[0]["parent"], r["parent"]);
    assert_eq!(r["usage"]["checks"], 3);
    assert_eq!(r["usage"]["decisions"], 2);
    assert_eq!(r["after"]["passed"], 4);
    let grades: Vec<_> = result
        .events
        .iter()
        .filter(|e| e["operation"] == "evidence")
        .map(|e| e["data"]["passed"].as_u64().unwrap())
        .collect();
    assert_eq!(grades, vec![4, 3, 4]);
    assert_eq!(repo.run(&["review", result.task()], &[]).receipt(), r);
    check(&repo, result.task(), "additional.json", &[]).expect("verified", 0);
    assert_eq!(
        repo.run(&["review", parent.task()], &[]).receipt(),
        parent.receipt()
    );
    assert_eq!(fs::read(&path).unwrap(), original);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn append_to_a_selected_earlier_attempt_and_replay_every_later_edit() {
    let repo = Repo::new();
    let original = repo.run(
        FIX,
        &[
            inspect("src/view.ts"),
            change("r0", "s1", "Grey", "Blue"),
            change("r1", "s2", "Blue", "Gray"),
        ],
    );
    original.expect("verified", 0);
    expanded(&repo, 0);
    let mut args = branch(original.task(), "additional.json");
    args.extend(["--at", "r1", "--max-edits", "3"]);
    let result = repo.run(
        &args,
        &[
            inspect("src/view.ts"),
            change("r1", "s1", "Blue", "Gray"),
            change("r2", "s2", "export const label", "const label"),
        ],
    );
    result.expect("verified", 0);
    let r = result.receipt();
    assert_eq!(r["parent"]["branch"], 1);
    assert_eq!(r["usage"]["checks"], 4);
    assert_eq!(r["usage"]["edits"], 3);
    assert_ne!(r["parent"]["revision"], original.revision());
    assert_eq!(repo.run(&["review", result.task()], &[]).receipt(), r);
}

#[test]
fn only_an_explicit_fork_can_add_checks_and_it_cannot_substitute_expectations() {
    let repo = Repo::new();
    let parent = repo.run(
        &[FIX, &["--max-edits", "1"]].concat(),
        &[inspect("src/view.ts"), change("r0", "s1", "Grey", "Blue")],
    );
    parent.expect("failed", 1);
    expanded(&repo, 0);
    let mut continuation = branch(parent.task(), "additional.json");
    let pos = continuation
        .iter()
        .position(|&arg| arg == "--fork")
        .unwrap();
    continuation[pos] = "--from";
    let denied = repo.run(&continuation, &[]);
    denied.expect("blocked", 2);
    assert_eq!(denied.events.len(), 1);
    for variant in 0..5 {
        let mut plan: Value =
            serde_json::from_slice(&fs::read(repo.work.join("additional.json")).unwrap()).unwrap();
        let cases = plan["cases"].as_array_mut().unwrap();
        match variant {
            0 => cases[0]["after"] = json!(1),
            1 => cases.swap(1, 2),
            2 => {
                cases.remove(0);
            }
            3 => cases[1]["name"] = json!("renamed"),
            _ => {
                cases.pop();
            }
        }
        repo.write("changed.json", plan.to_string());
        let denied = repo.run(&branch(parent.task(), "changed.json"), &[]);
        denied.expect("blocked", 2);
        assert_eq!(denied.events.len(), 1);
    }
}
