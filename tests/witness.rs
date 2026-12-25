mod common;

use common::*;
use serde_json::{Value, json};
use std::fs;

const PREVIEW: &[&str] = &["witness", "--contract", "cases.json", "--no-history"];
const PATCH: &str = "--- a/src/view.ts\n+++ b/src/view.ts\n@@ -1,2 +1,2 @@\n-export const label = \"Grey\";\n+export const label = \"Gray\";\n export const saved = 42;\n";

fn draft(repo: &Repo) -> String {
    let mut data: Value =
        serde_json::from_slice(&fs::read(repo.work.join("cases.json")).unwrap()).unwrap();
    data["cases"][1].as_object_mut().unwrap().remove("after");
    let text = data.to_string();
    repo.write("cases.json", &text);
    text
}

fn preview(repo: &Repo) -> String {
    let query = repo.run(PREVIEW, &[]);
    query.expect("answered", 0);
    assert_eq!(query.events.len(), 1);
    let q = &query.last()["result"];
    assert_eq!(q["case"], 2);
    assert_eq!(q["before"], 0);
    assert_eq!(q["input"], json!({"path":"src/view.ts","literal":"Gray"}));
    assert_eq!(q["model_calls"], 0);
    assert_eq!(q["host_changes"], false);
    let id = q["id"].as_str().unwrap();
    assert_eq!(id.len(), 64);
    id.into()
}

fn check(repo: &Repo, answer: &str) -> Run {
    repo.write("patch.diff", PATCH);
    repo.run(
        &[
            "check",
            "--scope",
            "src",
            "--contract",
            "cases.json",
            "--expect",
            answer,
            "--patch",
            "patch.diff",
        ],
        &[],
    )
}

#[test]
fn one_external_answer_drives_session_and_model_free_check_and_survives_replay() {
    let repo = Repo::new();
    let original = draft(&repo);
    let id = preview(&repo);
    assert!(!repo.state.exists());
    let answer = format!("{id}=1");
    let agent = repo.run(
        &[FIX, &["--expect", &answer]].concat(),
        &[inspect("src/view.ts"), change("r0", "s1", "Grey", "Gray")],
    );
    agent.expect("verified", 0);
    let independent = check(&repo, &answer);
    independent.expect("verified", 0);
    assert_eq!(
        agent.receipt()["contract"],
        independent.receipt()["contract"]
    );
    assert_eq!(agent.revision(), independent.revision());
    assert_eq!(agent.receipt()["answered_case"], 2);
    assert_eq!(independent.receipt()["usage"]["decisions"], 0);
    let explanation = repo.run(&["explain", agent.task()], &[]);
    explanation.expect("verified", 0);
    let witnesses: Vec<_> = explanation
        .events
        .iter()
        .filter(|x| x["operation"] == "obligation" && x["data"]["origin"] == "operator witness")
        .collect();
    assert_eq!(witnesses.len(), 1);
    assert_eq!(witnesses[0]["data"]["id"], "candidate.2");
    assert_eq!(repo.source(), SRC);
    assert_eq!(
        fs::read_to_string(repo.work.join("cases.json")).unwrap(),
        original
    );

    // A different operator answer is a different acceptance contract.
    let wrong = check(&repo, &format!("{id}=2"));
    wrong.expect("failed", 1);
    assert_ne!(wrong.receipt()["contract"], agent.receipt()["contract"]);
    repo.write("cases.json", format!("{original}\n"));
    check(&repo, &answer).expect("stale", 5);
    repo.run(&["review", agent.task()], &[]).expect("stale", 5);
}

#[test]
fn answers_never_overwrite_expectations_or_select_multiple_slots() {
    let repo = Repo::new();
    repo.run(PREVIEW, &[]).expect("blocked", 2);
    let open = draft(&repo);
    let id = preview(&repo);
    for value in [
        "null",
        "-1",
        "1.0",
        "false",
        "\"1\"",
        "1 2",
        "{\"key\":1,\"key\":2}",
    ] {
        let check = check(&repo, &format!("{id}={value}"));
        check.expect("blocked", 2);
        assert_eq!(check.events.len(), 1);
    }
    let mut data: Value = serde_json::from_str(&open).unwrap();
    data["cases"][0].as_object_mut().unwrap().remove("after");
    repo.write("cases.json", data.to_string());
    repo.run(PREVIEW, &[]).expect("blocked", 2);
    data["cases"][0]["after"] = json!(0);
    data["cases"][1]["after"] = json!(9);
    repo.write("cases.json", data.to_string());
    check(&repo, &format!("{id}=1")).expect("stale", 5);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn denied_or_incomplete_witness_never_dispatches_an_agent() {
    let repo = Repo::new();
    draft(&repo);
    repo.run(FIX, &[]).expect("blocked", 2);
    repo.run(&[PREVIEW, &["--memory-mib", "31"]].concat(), &[])
        .expect("exhausted", 3);
    let text = json!({"kind":"function","entry":"src/view.ts","function":"format","cases":[
        {"name":"blank","args":[""],"before":null},
        {"name":"kept","args":["x"],"before":"x","after":"x"}
    ]});
    repo.write("cases.json", text.to_string());
    let preview = repo.run(PREVIEW, &[]);
    preview.expect("answered", 0);
    assert_eq!(preview.last()["result"]["input"]["args"], json!([""]));
    // The visible bytes on disk contain an escape. Screen decoded JSON too.
    let text = text
        .to_string()
        .replace(r#""args":[""]"#, r#""args":["passw\u006frd=example"]"#);
    repo.write("cases.json", text);
    let blocked = repo.run(PREVIEW, &[]);
    blocked.expect("blocked", 2);
    assert!(!blocked.text.contains("password=example"));
    assert!(!repo.state.exists());
}
