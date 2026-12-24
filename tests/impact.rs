mod common;
use common::*;
use serde_json::{Value, json};
use std::fs;

fn impact(result: &Run) -> &Value {
    let index = result
        .events
        .iter()
        .position(|e| e["operation"] == "impact")
        .expect("impact");
    assert!(index > 1 && result.events[index - 1]["event"] == "patch");
    assert_eq!(result.events[0]["operation"], "behavior");
    &result.events[index]["data"]
}

#[test]
fn preflight_uses_the_current_full_revision_and_review_never_implies_consent() {
    let repo = Repo::new();
    let task = repo.fix();
    let apply = ["apply", task.task()];
    let check = [&apply[..], &["--preview", "--revision", task.revision()]].concat();
    let pre = repo.run(&check, &[]);
    pre.expect("answered", 0);
    let data = &pre.last()["result"];
    assert_eq!(data["preimages_match"], true);
    assert_eq!(data["patch_digest"], task.receipt()["patch_digest"]);
    assert_eq!(data["checks_run"], 0);
    assert!(data["review"].is_null());
    for field in [
        "host_changes",
        "applied",
        "verified",
        "can_apply",
        "exclusive_access",
        "exported",
    ] {
        assert_eq!(data[field], false);
    }
    let report = impact(&pre);
    assert_eq!(report["candidate"], task.revision());
    assert_eq!(report["changed"][0]["path"], "src/view.ts");
    assert_eq!(report["changed"][0]["action"], "edit");
    assert_eq!(report["changed"][0]["before"]["bytes"], SRC.len());
    assert_ne!(
        report["changed"][0]["before"]["content"],
        report["changed"][0]["after"]["content"]
    );
    assert_eq!(report["mode_changes"], 0);
    let recorded = repo.run(
        &[
            "review",
            task.task(),
            "--record",
            "accept",
            "--review-ms",
            "1500",
            "--revision",
            task.revision(),
        ],
        &[],
    );
    recorded.expect("verified", 0);
    assert_eq!(impact(&recorded), report);
    let approved = repo.run(&check, &[]);
    assert_eq!(approved.last()["result"]["review"]["action"], "accept");
    assert_eq!(approved.last()["result"]["can_apply"], false);
    let denied = repo.run(&apply, &[]);
    denied.expect("blocked", 2);
    assert!(denied.text.contains("Exclusive checkout"));
    assert_eq!(repo.source(), SRC);
    let out = repo.outside("export-only");
    let request = [
        "apply",
        task.task(),
        "--export-only",
        out.to_str().unwrap(),
        "--revision",
        &"0".repeat(64),
    ];
    repo.run(&request, &[]).expect("stale", 5);
    assert!(!out.exists());
    let export = repo.run(&request[..4], &[]);
    export.expect("answered", 0);
    assert_eq!(impact(&export), report);
    assert_eq!(export.last()["result"]["applied"], false);
    assert_eq!(export.last()["result"]["exported"], true);
    assert!(out.join("COMPLETE").exists() && out.join("undo.patch").exists());
    assert_eq!(repo.source(), SRC);
}

#[test]
fn creation_and_held_inputs_are_reported_without_guessing_from_output_directories() {
    let repo = Repo::new();
    repo.write("src/store.test.ts", "// example\n");
    repo.write("src/page.generated.ts", "// recorded\n");
    repo.write("src/vite.config.ts", "// control\n");
    repo.write("src/dist.ts", "// tracked source\n");
    repo.write("uv.lock", "# frozen\n");
    repo.write(
        "cases.json",
        json!({"kind":"text","cases":[
            {"name":"create","path":"src/add.ts","literal":"newName","before":0,"after":1},
            {"name":"keep","path":"src/view.ts","literal":"Grey","before":1,"after":1}
        ]})
        .to_string(),
    );
    let run = repo.run(
        &[FIX, &["--create", "src/add.ts", "--read", "uv.lock"]].concat(),
        &[
            inspect("src/add.ts"),
            change("r0", "s1", "", "export const newName = 1;\n"),
        ],
    );
    run.expect("verified", 0);
    let pre = repo.run(&["apply", run.task(), "--preview"], &[]);
    pre.expect("answered", 0);
    let report = impact(&pre);
    assert_eq!(report["created"], 1);
    assert_eq!(report["unchanged"], 6);
    assert_eq!(report["changed"][0]["action"], "create");
    assert!(report["changed"][0]["before"].is_null());
    assert_eq!(report["changed"][0]["after"]["mode"], "0644");
    let held = report["protected"].as_array().unwrap();
    assert_eq!(held.len(), 4);
    for role in [
        "test_or_fixture",
        "dependency_manifest",
        "generated_hint",
        "project_control",
    ] {
        assert!(held.iter().any(|e| e["role"] == role), "missing {role}");
    }
    assert!(!repo.work.join("src/add.ts").exists());
    repo.write("uv.lock", "# new\n");
    let out = repo.outside("refused");
    let stale = repo.run(
        &["apply", run.task(), "--export-only", out.to_str().unwrap()],
        &[],
    );
    stale.expect("stale", 5);
    assert_eq!(stale.events.len(), 1);
    assert!(!out.exists());
    let historical = repo.run(&["review", run.task()], &[]);
    historical.expect("stale", 5);
    assert!(historical.events.iter().any(|e| e["event"] == "patch"));
    assert!(!historical.events.iter().any(|e| e["operation"] == "impact"));
}

#[test]
fn controls_are_never_editable_and_partial_proposals_have_no_publication_preflight() {
    let repo = Repo::new();
    for file in [
        "Pipfile.lock",
        "poetry.lock",
        "uv.lock",
        "requirements-dev.txt",
        "npm-shrinkwrap.json",
        "tsconfig.app.json",
        "pytest.ini",
        "setup.cfg",
        "Makefile",
    ] {
        repo.write(file, "# placeholder\n");
        let read = repo.run(
            &["ask", "inspect", "--provider", "session", "--read", file],
            &[inspect(file), finish()],
        );
        read.expect("answered", 0);
        repo.run(
            &["fix", "change", "--provider", "session", "--file", file],
            &[],
        )
        .expect("blocked", 2);
    }
    fs::create_dir(repo.work.join("vendor")).unwrap();
    for name in ["unrelated.lock", "bun.lockb", ".lock", "vendor/Pipfile"] {
        repo.write(name, "# must stay local\n");
        repo.run(
            &["ask", "inspect", "--provider", "session", "--read", name],
            &[],
        )
        .expect("blocked", 2);
    }
    let proposal = repo.run(
        &FIX[..FIX.len() - 2],
        &[
            inspect("src/view.ts"),
            change("r0", "s1", "Grey", "Gray"),
            json!({"op":"finish","answer":"Unverified private change.","refs":[]}),
        ],
    );
    proposal.expect("partial", 5);
    assert!(proposal.receipt()["patch_bytes"].as_u64().unwrap() > 0);
    repo.run(&["apply", proposal.task(), "--preview"], &[])
        .expect("blocked", 2);
    assert_eq!(
        fs::read_to_string(repo.work.join("src/view.ts")).unwrap(),
        SRC
    );
}
