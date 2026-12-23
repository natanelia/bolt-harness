mod common;
use common::*;
use serde_json::{Value, json};
use std::fs;

#[test]
fn connected_agent_repairs_and_independent_checker_agrees() {
    let repo = Repo::new();
    repo.write(".git/index", "unsaved index");
    repo.write("scratch.txt", "private untracked note");
    let run = repo.run(
        FIX,
        &[
            json!({"op":"inspect","path":"","query":"label"}),
            inspect("src/view.ts"),
            change("r0", "s1", "Grey", "Greyish"),
            inspect("src/view.ts"),
            change("r1", "s2", "Greyish", "Gray"),
        ],
    );
    run.expect("verified", 0);
    let r = run.receipt();
    assert_eq!(r["before"]["passed"], 3);
    assert_eq!(r["after"]["passed"], 3);
    assert_eq!(r["usage"]["edits"], 2);
    assert_eq!(r["usage"]["checks"], 3);
    assert_eq!(r["usage"]["decisions"], 5);
    assert_eq!(r["host_changes"], false);
    assert_eq!(r["usage"]["api_key_calls"], 0);
    assert!(r["first_eligible_us"].is_u64());
    assert!(!run.text.contains("untracked note"));
    assert!(run.events.iter().any(|v| {
        v["data"]["failures"]
            .as_array()
            .is_some_and(|a| !a.is_empty())
    }));
    assert_eq!(repo.source(), SRC);
    assert_eq!(
        fs::read_to_string(repo.work.join(".git/index")).unwrap(),
        "unsaved index"
    );
    let review = repo.run(&["review", run.task()], &[]);
    review.expect("verified", 0);
    let diff = review
        .events
        .iter()
        .find(|v| v["event"] == "patch")
        .unwrap()["part"]
        .as_str()
        .unwrap();
    assert!(diff.contains("Gray") && !diff.contains("Greyish"));
    let explain = repo.run(&["explain", run.task()], &[]);
    assert!(
        explain
            .events
            .iter()
            .any(|v| v["operation"] == "timing" && v["data"]["operation"] == "candidate")
    );
    let export = repo.outside("export");
    repo.run(
        &["export", run.task(), "--out", export.to_str().unwrap()],
        &[],
    )
    .expect("answered", 0);
    assert!(export.join("COMPLETE").exists());
    let patch = export.join("change.patch");
    assert_eq!(fs::read_to_string(&patch).unwrap(), diff);
    let independent = repo.check(&patch, Some(run.revision()));
    independent.expect("verified", 0);
    assert_eq!(independent.revision(), run.revision());
    assert_eq!(independent.receipt()["after"], r["after"]);
    assert_eq!(independent.receipt()["usage"]["decisions"], 0);
    repo.check(&patch, Some(&"f".repeat(64))).expect("stale", 5);
    repo.run(
        &["export", run.task(), "--out", export.to_str().unwrap()],
        &[],
    )
    .expect("blocked", 2);
    repo.run(&["export", run.task(), "--out", "inside"], &[])
        .expect("blocked", 2);
    assert!(!repo.work.join("inside").exists());
    assert_eq!(repo.source(), SRC);
}

#[test]
fn no_person_or_model_can_override_a_failed_assertion() {
    let repo = Repo::new();
    let run = repo.run(
        FIX,
        &[
            inspect("src/view.ts"),
            change("r0", "s1", SRC, "Gray\n"),
            json!({"op":"finish","answer":"All good","refs":[]}),
        ],
    );
    run.expect("failed", 1);
    assert_eq!(
        run.receipt()["after"]["failures"],
        json!(["preserve value"])
    );
    let dest = repo.outside("oops");
    repo.run(
        &[
            "export",
            run.task(),
            "--out",
            dest.to_str().unwrap(),
            "--unverified",
        ],
        &[],
    )
    .expect("blocked", 2);
    assert!(!dest.exists());
    assert_eq!(repo.source(), SRC);
}

#[test]
fn investigations_need_a_live_citation_and_forbid_execution() {
    let repo = Repo::new();
    let run = repo.run(ASK, &[inspect("src/view.ts"), finish()]);
    run.expect("answered", 0);
    assert_eq!(run.receipt()["references"][0]["path"], "src/view.ts");
    assert_eq!(run.receipt()["usage"]["checks"], 0);
    assert_eq!(run.receipt()["scope"][0]["editable"], false);
    repo.run(
        ASK,
        &[inspect("src/view.ts"), change("r0", "s1", "Grey", "Gray")],
    )
    .expect("blocked", 2);
    repo.run(ASK, &[json!({"op":"run","name":"required"})])
        .expect("blocked", 2);
    repo.run(ASK, &[json!({"op":"finish","answer":"no references"})])
        .expect("partial", 5);
    repo.run(ASK, &[inspect("outside.md")]).expect("blocked", 2);
    repo.run(&[ASK, &["--contract", "cases.json"]].concat(), &[])
        .expect("blocked", 2);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn checks_do_not_run_again_and_repeated_unchanged_reads_stop() {
    let repo = Repo::new();
    let get = json!({"op":"run","name":"required"});
    let run = repo.run(FIX, &[get.clone(), get.clone(), get]);
    run.expect("partial", 5);
    assert_eq!(run.receipt()["usage"]["checks"], 1);
    let same = inspect("src/view.ts");
    let run = repo.run(ASK, &[same.clone(), same.clone(), same, finish()]);
    run.expect("partial", 5);
    assert_eq!(run.receipt()["usage"]["repeated_reads"], 2);
    assert_eq!(run.receipt()["usage"]["decisions"], 3);
    repo.run(FIX, &[json!({"op":"run","name":"unregistered"})])
        .expect("blocked", 2);
}

#[test]
fn invalid_batches_are_atomic_and_handles_expire() {
    let repo = Repo::new();
    repo.write("src/second.py", "aaa\n");
    let run = repo.run(
        FIX,
        &[
            inspect("src/view.ts"),
            inspect("src/second.py"),
            json!({"op":"change","base":"r0","edits":[
            {"span":"s1","old":"Grey","new":"Gray"},
            {"span":"s2","old":"aa","new":"xy"}]}),
            change("r0", "s1", "Grey", "blue"),
            change("r1", "s1", "blue", "Gray"),
            inspect("src/view.ts"),
            change("r1", "s3", "blue", "Gray"),
        ],
    );
    run.expect("verified", 0);
    assert_eq!(run.receipt()["usage"]["edits"], 2);
    assert_eq!(run.receipt()["usage"]["invalid_actions"], 2);
    assert!(run.text.contains("Ambiguous preimage"));
    assert!(run.text.contains("old revision"));
    assert_eq!(repo.source(), SRC);
}

#[test]
fn revision_identity_rejects_unchanged_retries() {
    let repo = Repo::new();
    let run = repo.run(
        FIX,
        &[
            inspect("src/view.ts"),
            change("r0", "s1", "Grey", "Blue"),
            inspect("src/view.ts"),
            change("r1", "s2", "Blue", "Grey"),
            change("r1", "s2", "Blue", "Gray"),
        ],
    );
    run.expect("verified", 0);
    assert!(run.text.contains("Already tried"));
    assert_eq!(run.receipt()["usage"]["checks"], 3);
}

#[test]
fn malformed_and_incomplete_requests_make_no_extra_dispatch() {
    let repo = Repo::new();
    let illegal = json!({"op":"inspect","path":"src/view.ts","shell":"x"});
    let run = repo.run(ASK, &[illegal.clone(), illegal, inspect("src/view.ts")]);
    run.expect("partial", 5);
    assert_eq!(run.receipt()["usage"]["invalid_actions"], 2);
    let eof = repo.run(FIX, &[]);
    eof.expect("partial", 5);
    assert_eq!(
        eof.events
            .iter()
            .filter(|e| e["event"] == "decision_required")
            .count(),
        1
    );
    let run = repo.run(FIX, &[json!({"op":"inspect","path":"s".repeat(33000)})]);
    run.expect("exhausted", 3);
}

#[test]
fn unchecked_work_requires_explicit_export_and_never_verifies() {
    let repo = Repo::new();
    let run = repo.run(
        &[
            "run",
            "change a label",
            "--provider",
            "session",
            "--file",
            "src/view.ts",
        ],
        &[
            inspect("src/view.ts"),
            change("r0", "s1", "Grey", "Gray"),
            json!({"op":"finish","answer":"Private label change. No executable checks.","refs":[]}),
        ],
    );
    run.expect("partial", 5);
    let path = repo.outside("unchecked");
    let dest = path.to_str().unwrap();
    repo.run(&["export", run.task(), "--out", dest], &[])
        .expect("blocked", 2);
    let out = repo.run(&["export", run.task(), "--out", dest, "--unverified"], &[]);
    out.expect("answered", 0);
    assert_eq!(out.last()["result"]["verified"], false);
    let info: Value =
        serde_json::from_slice(&fs::read(path.join("receipt.json")).unwrap()).unwrap();
    assert_eq!(info["status"], "partial");
}

#[test]
fn mismatched_baseline_blocks_model_work_and_guard_limits_apply() {
    let repo = Repo::new();
    repo.write("src/view.ts", "unrelated");
    let r = repo.fix();
    r.expect("partial", 5);
    assert_eq!(r.receipt()["usage"]["decisions"], 0);
    assert_eq!(r.receipt()["usage"]["edits"], 0);
    repo.write("src/view.ts", SRC);
    repo.run(&[FIX, &["--timeout", "0"]].concat(), &[])
        .expect("exhausted", 3);
    repo.run(
        &[FIX, &["--max-decisions", "1"]].concat(),
        &[inspect("src/view.ts")],
    )
    .expect("exhausted", 3);
    repo.run(
        &[FIX, &["--max-edits", "1"]].concat(),
        &[inspect("src/view.ts"), change("r0", "s1", "Grey", "Black")],
    )
    .expect("failed", 1);
}

#[test]
fn human_feedback_is_bound_to_the_exact_revision() {
    let repo = Repo::new();
    let task = repo.fix();
    task.expect("verified", 0);
    let record = |rev: &str| {
        repo.run(
            &[
                "review",
                task.task(),
                "--record",
                "accept",
                "--revision",
                rev,
                "--review-ms",
                "1240",
            ],
            &[],
        )
    };
    record("wrong").expect("blocked", 2);
    record(task.revision()).expect("verified", 0);
    let r = repo.run(&["review", task.task()], &[]);
    assert_eq!(r.receipt()["review"]["action"], "accept");
    assert_eq!(r.receipt()["review"]["review_ms"], 1240);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn fresh_repair_context_eliminates_a_second_read_after_failure() {
    let repo = Repo::new();
    let r = repo.run(
        &[FIX, &["--max-decisions", "3"]].concat(),
        &[
            inspect("src/view.ts"),
            change("r0", "s1", "Grey", "Blue"),
            change("r1", "s2", "Blue", "Gray"),
        ],
    );
    r.expect("verified", 0);
    let correction = r.events.iter().find(|v| v["op"] == "change").unwrap();
    let fresh = &correction["result"]["fresh"][0];
    assert_eq!(fresh["span"], "s2");
    assert_eq!(fresh["base"], "r1");
    assert!(fresh["text"].as_str().unwrap().contains("Blue"));
    assert_eq!(r.receipt()["usage"]["decisions"], 3);
    assert_eq!(r.receipt()["usage"]["checks"], 3);
    assert_eq!(r.events.iter().filter(|v| v["op"] == "inspect").count(), 1);
}

#[test]
fn an_attached_session_keeps_early_handles_after_many_large_reads() {
    let repo = Repo::new();
    let mut actions = vec![inspect("src/view.ts")];
    for i in 0..9 {
        let path = format!("src/table{i}.ts");
        let mut source = String::new();
        for line in 0..200 {
            source.push_str(&format!(
                "export const n{line:03} = (x: number) => x + {line:03} + {i}.5;\n"
            ));
        }
        repo.write(&path, &source);
        actions.push(json!({"op":"inspect","path":path,"start":1,"end":200}));
    }
    let mut answer = actions.clone();
    answer.push(
        json!({"op":"finish","answer":"The label and final offset table.","refs":["s1","s10"]}),
    );
    let asked = repo.run(ASK, &answer);
    asked.expect("answered", 0);
    let refs = &asked.receipt()["references"];
    assert_eq!(refs[0]["path"], "src/view.ts");
    assert_eq!(refs[1]["path"], "src/table8.ts");
    assert_eq!(
        refs[1]["to"],
        fs::metadata(repo.work.join("src/table8.ts")).unwrap().len()
    );
    actions.push(change("r0", "s1", "Grey", "Gray"));
    let fixed = repo.run(FIX, &actions);
    fixed.expect("verified", 0);
    assert_eq!(fixed.receipt()["usage"]["decisions"], 11);
    assert_eq!(fixed.receipt()["usage"]["checks"], 2);
    assert_eq!(repo.source(), SRC);
}
