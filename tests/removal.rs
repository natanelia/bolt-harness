mod common;
use common::*;
use serde_json::{Value, json};
use std::{fs, path::Path};

const OLD: &str = "src/retired.ts";
const KEEP: &str = "src/view.ts";
const BYTES: &str = "// moved to view.ts\r\nexport const label = 'Grey';";
const PATCH: &str = "--- a/src/retired.ts\n+++ /dev/null\n@@ -1,2 +0,0 @@\n-// moved to view.ts\r\n-export const label = 'Grey';\n\\ No newline at end of file\n";
const DEL: &[&str] = &[
    "fix",
    "Remove the retired copy",
    "--provider",
    "session",
    "--delete",
    OLD,
    "--scope",
    "src",
    "--contract",
    "cases.json",
];

fn remove(span: &str) -> Value {
    json!({"op":"change","base":"r0","edits":[{"span":span,"delete":true}]})
}
fn plan() -> Value {
    json!({"kind":"text","cases":[
        {"name":"retire file","path":OLD,"measure":"presence","before":1,"after":0},
        {"name":"keep label","path":KEEP,"literal":"Grey","before":1,"after":1},
        {"name":"no collateral changes","path":KEEP,"literal":"saved = 42","before":1,"after":1}
    ]})
}
fn setup() -> Repo {
    let repo = Repo::new();
    repo.write(OLD, BYTES);
    repo.write("cases.json", plan().to_string());
    repo
}
fn checked(repo: &Repo, text: &str) -> Run {
    let p = repo.outside("fix.diff");
    fs::write(&p, text).unwrap();
    repo.run(
        &[
            "check",
            "--scope",
            "src",
            "--delete",
            OLD,
            "--contract",
            "cases.json",
            "--patch",
            p.to_str().unwrap(),
        ],
        &[],
    )
}
fn undo(repo: &Repo, task: &str, output: &Path) -> Run {
    repo.run(&["undo", task, "--out", output.to_str().unwrap()], &[])
}
fn read(dir: &Path, name: &str) -> Value {
    serde_json::from_slice(&fs::read(dir.join(name)).unwrap()).unwrap()
}

#[test]
fn checked_removal_agrees_across_agent_plain_git_replay_and_export() {
    let repo = setup();
    repo.write(".git/index", "do not replace");
    let run = repo.run(DEL, &[inspect(OLD), remove("s1")]);
    run.expect("verified", 0);
    assert_eq!(run.receipt()["usage"]["decisions"], 2);
    assert_eq!(run.receipt()["after"]["passed"], 3);
    let obs = run
        .events
        .iter()
        .find(|e| e["event"] == "observation")
        .unwrap();
    assert_eq!(obs["result"]["editable"], false);
    assert_eq!(obs["result"]["deletable"], true);
    assert_eq!(obs["result"]["text"], BYTES);
    let git = format!(
        "diff --git a/{OLD} b/{OLD}\ndeleted file mode 100644\nindex 0b8765a..0000000\n{PATCH}"
    );
    for external in [PATCH, &git] {
        let independent = checked(&repo, external);
        independent.expect("verified", 0);
        assert_eq!(independent.revision(), run.revision());
        assert_eq!(independent.receipt()["after"], run.receipt()["after"]);
    }
    let replay = repo.run(&["review", run.task()], &[]);
    replay.expect("verified", 0);
    assert_eq!(replay.receipt(), run.receipt());
    let preview = repo.run(&["apply", run.task(), "--preview"], &[]);
    preview.expect("answered", 0);
    let impact = &preview
        .events
        .iter()
        .find(|e| e["operation"] == "impact")
        .unwrap()["data"];
    assert_eq!(impact["deleted"], 1);
    let change = &impact["changed"][0];
    assert_eq!(change["action"], "delete");
    assert_eq!(change["before"]["bytes"], BYTES.len());
    assert_eq!(change["after"], Value::Null);
    let pair = repo.outside("pair");
    repo.run(
        &[
            "export",
            run.task(),
            "--out",
            pair.to_str().unwrap(),
            "--with-undo",
        ],
        &[],
    )
    .expect("answered", 0);
    assert_eq!(
        fs::read_to_string(pair.join("change.patch")).unwrap(),
        PATCH
    );
    let current = read(&pair, "candidate.json");
    assert_eq!(current[0]["path"], OLD);
    assert_eq!(current[0]["present"], false);
    let prior = read(&pair, "base.json");
    assert_eq!(prior[0]["present"], true);
    assert_eq!(
        read(&pair, "undo.json")["recreate_deleted_files"][0],
        prior[0]
    );
    assert!(
        fs::read_to_string(pair.join("undo.patch"))
            .unwrap()
            .starts_with("--- /dev/null\n+++ b/src/retired.ts\n")
    );
    assert_eq!(fs::read_to_string(repo.work.join(OLD)).unwrap(), BYTES);
    assert_eq!(
        fs::read_to_string(repo.work.join(".git/index")).unwrap(),
        "do not replace"
    );
    assert_eq!(repo.source(), SRC);
}

#[test]
fn undo_observes_absence_and_rejects_an_empty_file_or_a_replaced_parent() {
    let repo = setup();
    let run = checked(&repo, PATCH);
    run.expect("verified", 0);
    let out = repo.outside("undo");
    undo(&repo, run.task(), &out).expect("stale", 5);
    // The test simulates an independent installation only in its temporary tree.
    repo.write(OLD, "");
    undo(&repo, run.task(), &out).expect("stale", 5);
    fs::remove_file(repo.work.join(OLD)).unwrap();
    repo.write("src/added.py", "new = True");
    undo(&repo, run.task(), &out).expect("stale", 5);
    fs::remove_file(repo.work.join("src/added.py")).unwrap();
    assert!(!out.exists());
    let clean = undo(&repo, run.task(), &out);
    clean.expect("answered", 0);
    assert_eq!(read(&out, "undo.json")["matches_checkout"], true);
    assert_eq!(read(&out, "undo.json")["verified"], false);
    assert!(!repo.work.join(OLD).exists());
    let new = repo.outside("replaced");
    fs::rename(repo.work.join("src"), repo.work.join("previous")).unwrap();
    fs::create_dir(repo.work.join("src")).unwrap();
    fs::rename(repo.work.join("previous/view.ts"), repo.work.join(KEEP)).unwrap();
    undo(&repo, run.task(), &new).expect("stale", 5);
    assert!(!new.exists());
}

#[test]
fn fresh_absence_is_citable_and_an_old_span_cannot_explain_a_removal() {
    let repo = setup();
    let args = [DEL, &["--explain-change"]].concat();
    let done=repo.run(&args,&[
        inspect(OLD),remove("s1"),
        json!({"op":"finish","answer":"The retired copy is absent from the private tree.","refs":["s2"]}),
    ]);
    done.expect("verified", 0);
    let reference = &done.receipt()["references"][0];
    assert_eq!(reference["absent"], true);
    assert_eq!(reference["path"], OLD);
    assert_eq!(reference["revision"], done.revision());
    assert!(reference.get("line").is_none());
    repo.run(&["review", done.task()], &[])
        .expect("verified", 0);
    let stale = repo.run(&args, &[inspect(OLD), remove("s1"), finish()]);
    assert_ne!(stale.last()["status"], "verified");
    assert_eq!(fs::read_to_string(repo.work.join(OLD)).unwrap(), BYTES);
}

#[test]
fn ordinary_grants_and_partial_spans_cannot_remove_files() {
    let repo = setup();
    for flag in ["--file", "--scope"] {
        let path = if flag == "--file" { OLD } else { "src" };
        let blocked = repo.run(
            &["fix", "remove", "--provider", "session", flag, path],
            &[inspect(OLD), remove("s1")],
        );
        blocked.expect("blocked", 2);
    }
    let subset = json!({"op":"inspect","path":OLD,"start":1,"end":1});
    let repaired = repo.run(DEL, &[subset, remove("s1"), inspect(OLD), remove("s2")]);
    repaired.expect("verified", 0);
    assert_eq!(repaired.receipt()["usage"]["edits"], 1);
    assert_eq!(repaired.receipt()["usage"]["checks"], 2);
    assert_eq!(repaired.receipt()["usage"]["invalid_actions"], 1);
    for bad in [
        change("r0", "s1", BYTES, ""),
        json!({"op":"change","base":"r0","edits":[{"span":"s1","delete":false}]}),
        json!({"op":"change","base":"r0","edits":[{"span":"s1","replace":""}]}),
    ] {
        let rejected = repo.run(DEL, &[inspect(OLD), bad]);
        rejected.expect("blocked", 2);
        assert_eq!(rejected.receipt()["usage"]["edits"], 0);
    }
    let denied=repo.run(DEL,&[inspect(OLD),inspect(KEEP),
        json!({"op":"change","base":"r0","edits":[{"span":"s1","delete":true},{"span":"s2","delete":true}]})]);
    denied.expect("blocked", 2);
    assert_eq!(denied.receipt()["usage"]["edits"], 0);
    assert_eq!(denied.receipt()["usage"]["checks"], 1);
    assert_eq!(fs::read_to_string(repo.work.join(OLD)).unwrap(), BYTES);
}

#[test]
fn only_the_exact_complete_deletion_form_can_remove_an_approved_file() {
    let repo = setup();
    let git = format!("diff --git a/{OLD} b/{OLD}\n");
    for invalid in [
        PATCH.replace("+++ /dev/null", "+++ b/src/retired.ts"),
        PATCH.replace("--- a/src/retired.ts", "--- a/src/view.ts"),
        PATCH.replace("+++ /dev/null", "+++ /dev/null\tdate"),
        PATCH.replace("+0,0", "+1,0"),
        PATCH.replace("-1,2", "-1,1"),
        PATCH.replace("Grey", "Gray"),
        PATCH.replace("\\ No newline at end of file\n", ""),
        format!("{PATCH}{PATCH}"),
        format!("{git}{PATCH}"),
        format!("{git}new file mode 100644\n{PATCH}"),
        format!("{git}deleted file mode 100755\n{PATCH}"),
        format!("{git}deleted file mode 100644\nindex 0000000..abcde00\n{PATCH}"),
        format!("{git}deleted file mode 100644\nindex abcd..ef12\n{PATCH}"),
        format!(
            "{git}deleted file mode 100644\n{}",
            PATCH.replace("+++ /dev/null", "+++ b/src/retired.ts")
        ),
        format!(
            "{}deleted file mode 100644\n{PATCH}",
            git.replace("b/src/", "b/other/")
        ),
    ] {
        let wrong = checked(&repo, &invalid);
        assert!(
            matches!(wrong.last()["status"].as_str(), Some("blocked" | "stale")),
            "{invalid:?} {:?}",
            wrong.last()["status"]
        );
        assert!(wrong.events.iter().all(|e| e["event"] != "patch"));
        assert_eq!(fs::read_to_string(repo.work.join(OLD)).unwrap(), BYTES);
    }
    let mut plan = plan();
    plan["cases"][0] =
        json!({"name":"removed word","path":OLD,"literal":"Grey","before":1,"after":0});
    repo.write("cases.json", plan.to_string());
    checked(&repo, PATCH).expect("blocked", 2);
}

#[test]
fn explicit_rights_are_distinct_and_protected_paths_cannot_be_removed() {
    let repo = setup();
    repo.write("src/.hidden.ts", "data");
    repo.write("src/tests/test_labels.py", "pass");
    repo.write("src/x.generated.ts", "data");
    repo.write("src/empty.ts", "");
    repo.write("src/tsconfig.json", "{}");
    for path in [
        "src/empty.ts",
        "src/.hidden.ts",
        "src/tests/test_labels.py",
        "src/x.generated.ts",
        "src/tsconfig.json",
        "src/missing.ts",
        "../src/view.ts",
    ] {
        let rejected = repo.run(
            &[
                "fix",
                "delete file",
                "--provider",
                "session",
                "--delete",
                path,
            ],
            &[],
        );
        assert!(matches!(
            rejected.last()["status"].as_str(),
            Some("blocked" | "stale")
        ));
        assert!(
            rejected
                .events
                .iter()
                .all(|e| e["event"] != "decision_required")
        );
    }
    for extra in [
        vec!["--read", OLD],
        vec!["--create", OLD],
        vec!["--delete", OLD],
        vec!["--file", OLD],
        vec!["--test", OLD],
        vec!["--context", "src"],
        vec!["--context", "src", "--glob", "view.*"],
    ] {
        let blocked = repo.run(
            &[
                &["fix", "retire", "--provider", "session", "--delete", OLD][..],
                &extra,
            ]
            .concat(),
            &[],
        );
        blocked.expect("blocked", 2);
        assert!(
            blocked
                .events
                .iter()
                .all(|e| e["event"] != "decision_required")
        );
    }
    let ask = repo.run(
        &["ask", "where", "--provider", "session", "--delete", OLD],
        &[inspect(OLD), finish()],
    );
    ask.expect("answered", 0);
    assert_eq!(ask.receipt()["scope"][0]["editable"], false);
    assert!(ask.receipt()["scope"][0].get("deletable").is_none());
}

#[test]
fn combined_create_delete_and_edit_are_one_invertible_revision() {
    let repo = setup();
    let new = "src/new.ts";
    let mut plan = plan();
    plan["cases"][1]["after"] = json!(0);
    plan["cases"]
        .as_array_mut()
        .unwrap()
        .push(json!({"name":"new copy","path":new,"measure":"presence","before":0,"after":1}));
    repo.write("cases.json", plan.to_string());
    let run=repo.run(&[DEL,&["--create",new]].concat(),&[
        inspect(OLD),inspect(KEEP),inspect(new),
        json!({"op":"change","base":"r0","edits":[{"span":"s1","delete":true},{"span":"s2","old":"Grey","new":"Gray"},{"span":"s3","replace":"export const total = 1;\n"}]}),
    ]);
    run.expect("verified", 0);
    assert_eq!(run.receipt()["usage"]["edits"], 1);
    let pair = repo.outside("triple");
    repo.run(
        &[
            "export",
            run.task(),
            "--out",
            pair.to_str().unwrap(),
            "--with-undo",
        ],
        &[],
    )
    .expect("answered", 0);
    repo.run(
        &["verify-export", run.task(), "--dir", pair.to_str().unwrap()],
        &[],
    )
    .expect("answered", 0);
    let undo = fs::read_to_string(pair.join("undo.patch")).unwrap();
    assert!(undo.contains("--- /dev/null\n+++ b/src/retired.ts\n"));
    assert!(undo.contains("--- a/src/new.ts\n+++ /dev/null\n"));
    assert!(undo.contains("+export const label = \"Grey\";"));
    assert_eq!(repo.source(), SRC);
    assert!(!repo.work.join(new).exists());
    assert_eq!(fs::read_to_string(repo.work.join(OLD)).unwrap(), BYTES);
}

#[cfg(unix)]
#[test]
fn aliases_modes_and_late_changes_block_removal_and_release() {
    use std::os::unix::fs::{PermissionsExt, symlink};
    let repo = setup();
    let target = repo.work.join(OLD);
    let alias = repo.work.join("src/Retired.ts");
    for mode in [0o400, 0o755, 0o644] {
        fs::set_permissions(&target, fs::Permissions::from_mode(mode)).unwrap();
        if mode != 0o644 {
            checked(&repo, PATCH).expect("blocked", 2);
        }
    }
    if !alias.exists() {
        repo.write("src/Retired.ts", "different");
        let stale = checked(&repo, PATCH);
        assert!(!matches!(stale.last()["status"].as_str(), Some("verified")));
        fs::remove_file(alias).unwrap();
    }
    let other = repo.outside("alias.ts");
    fs::hard_link(&target, &other).unwrap();
    checked(&repo, PATCH).expect("blocked", 2);
    fs::remove_file(other).unwrap();
    symlink(&target, repo.work.join("src/link.ts")).unwrap();
    checked(&repo, PATCH).expect("blocked", 2);
    fs::remove_file(repo.work.join("src/link.ts")).unwrap();
    let mut client = repo.duplex(DEL);
    client.wait_for("decision_required");
    client.send(inspect(OLD));
    client.wait_for("decision_required");
    repo.write(OLD, "developer update");
    client.send(remove("s1"));
    let stop = client.wait_for("terminal");
    assert_eq!(stop["status"], "stale");
    assert_eq!(fs::read_to_string(target).unwrap(), "developer update");
}

#[test]
fn fresh_tool_inventories_require_the_declared_right_and_grants_do_not_transfer() {
    let repo = setup();
    let ask_tools = json!({"op":"discover","name":"tools"});
    let run = repo.run(DEL, &[ask_tools.clone(), inspect(OLD), remove("s1")]);
    run.expect("verified", 0);
    let standard = Repo::new().run(
        FIX,
        &[ask_tools, inspect(KEEP), change("r0", "s1", "Grey", "Gray")],
    );
    standard.expect("verified", 0);
    for (task, expected) in [(&standard, false), (&run, true)] {
        let tools = &task
            .events
            .iter()
            .find(|e| e["event"] == "observation")
            .unwrap()["result"];
        let choices = tools["properties"]["action"]["anyOf"].as_array().unwrap();
        let edit = choices
            .iter()
            .find(|item| item["properties"]["op"]["enum"][0] == "change")
            .unwrap();
        let forms = edit["properties"]["edits"]["items"]["anyOf"]
            .as_array()
            .unwrap();
        assert_eq!(
            forms
                .iter()
                .any(|f| f["properties"]["delete"]["enum"] == json!([true])),
            expected
        );
    }
    let again = repo.run(
        &[
            "check",
            "--candidate",
            run.task(),
            "--scope",
            "src",
            "--delete",
            OLD,
            "--contract",
            "cases.json",
        ],
        &[],
    );
    again.expect("verified", 0);
    assert_eq!(again.revision(), run.revision());
    let other = repo.run(
        &[
            "check",
            "--candidate",
            run.task(),
            "--scope",
            "src",
            "--contract",
            "cases.json",
        ],
        &[],
    );
    assert!(matches!(
        other.last()["status"].as_str(),
        Some("blocked" | "stale")
    ));
    assert!(other.events.iter().all(|e| e["event"] != "patch"));
}

#[test]
fn filtered_tree_and_individually_selected_parent_remain_bound_for_undo() {
    for folder in [true, false] {
        let repo = setup();
        let mut args = vec![
            "fix",
            "Remove",
            "--provider",
            "session",
            "--delete",
            OLD,
            "--contract",
            "cases.json",
        ];
        if folder {
            args.extend(["--scope", "src", "--glob", "view.ts"]);
        } else {
            args.extend(["--read", KEEP]);
        }
        let run = repo.run(&args, &[inspect(OLD), remove("s1")]);
        run.expect("verified", 0);
        fs::remove_file(repo.work.join(OLD)).unwrap();
        undo(&repo, run.task(), &repo.outside("undo")).expect("answered", 0);
        fs::rename(repo.work.join("src"), repo.work.join("was")).unwrap();
        fs::create_dir(repo.work.join("src")).unwrap();
        fs::rename(repo.work.join("was/view.ts"), repo.work.join(KEEP)).unwrap();
        undo(&repo, run.task(), &repo.outside("moved")).expect("stale", 5);
    }
}
