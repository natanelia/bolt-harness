mod common;
use common::*;
use serde_json::{Value, json};

fn recall(id: &str) -> Value {
    json!({"op":"inspect","handle":id})
}
fn replace(base: &str, span: &str, replacement: &str) -> Value {
    json!({"op":"change","base":base,"edits":[{"span":span,"replace":replacement}]})
}
fn line(n: usize) -> Value {
    json!({"op":"inspect","path":"src/view.ts","start":n,"end":n})
}

#[test]
fn recall_is_exact_scoped_and_never_progress() {
    let repo = Repo::new();
    repo.write(
        "src/view.ts",
        "unrelated\r\nlet x = 'λ';\r\nno final line ending",
    );
    let run = repo.run(ASK, &[line(2), recall("s1"), finish()]);
    run.expect("answered", 0);
    let views: Vec<_> = run
        .events
        .iter()
        .filter(|e| e["event"] == "observation")
        .collect();
    assert_eq!(views.len(), 2);
    assert_eq!(views[0]["result"], views[1]["result"]);
    assert_eq!(views[1]["result"]["text"], "let x = 'λ';\r\n");
    assert_eq!(run.receipt()["usage"]["repeated_reads"], 1);
    assert_eq!(run.receipt()["obligations"]["observations"], 1);
    assert!(!run.text.contains("unrelated"));
    let repeat = repo.run(ASK, &[line(3), recall("s1"), recall("s1"), finish()]);
    repeat.expect("partial", 5);
    assert_eq!(repeat.receipt()["usage"]["decisions"], 3);
    let unknown = repo.run(ASK, &[recall("s1")]);
    unknown.expect("blocked", 2);
    assert!(!unknown.text.contains("let x"));
}

#[test]
fn recall_of_whole_files_uses_the_existing_bounded_pager() {
    let repo = Repo::new();
    let text = "é".repeat(63 * 1024);
    repo.write("src/book.ts", &text);
    let run = repo.run(
        ASK,
        &[
            json!({"op":"inspect","files":["src/book.ts"]}),
            recall("s1"),
            finish(),
        ],
    );
    run.expect("answered", 0);
    let mut reads = vec![];
    for r in run.events.iter().filter(|r| r["event"] == "observation") {
        let part = &r["result"];
        if part["part"] == 0 {
            reads.push(String::new());
        }
        let file = &part["files"][0];
        let current = reads.last_mut().unwrap();
        assert_eq!(file["offset"], current.len());
        assert_eq!(file["span"], "s1");
        current.push_str(file["text"].as_str().unwrap());
    }
    assert_eq!(reads, [text.as_str(), text.as_str()]);
    assert_eq!(run.receipt()["usage"]["repeated_reads"], 1);
}

#[test]
fn replace_uses_full_immutable_interval_and_matches_an_exact_patch() {
    let repo = Repo::new();
    let target = "export const label = \"Gray\";\n";
    let run = repo.run(FIX, &[line(1), replace("r0", "s1", target)]);
    run.expect("verified", 0);
    let control = repo.fix();
    control.expect("verified", 0);
    assert_eq!(run.revision(), control.revision());
    assert_eq!(
        run.receipt()["patch_digest"],
        control.receipt()["patch_digest"]
    );
    assert_eq!(run.receipt()["after"], control.receipt()["after"]);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn a_changed_revision_expires_both_recall_and_full_replacement() {
    let repo = Repo::new();
    let target = SRC.replace("Grey", "Gray");
    for old in [recall("s1"), replace("r1", "s1", &target)] {
        let run = repo.run(
            FIX,
            &[
                inspect("src/view.ts"),
                change("r0", "s1", "Grey", "Blue"),
                old,
                replace("r1", "s2", &target),
            ],
        );
        run.expect("verified", 0);
        assert_eq!(run.receipt()["usage"]["invalid_actions"], 1);
        assert_eq!(run.receipt()["usage"]["checks"], 3);
        assert_eq!(run.receipt()["usage"]["edits"], 2);
        assert!(
            run.events
                .iter()
                .any(|r| r["result"]["rejected"].is_string())
        );
    }
    assert_eq!(repo.source(), SRC);
}

#[test]
fn mixed_shapes_overlapping_edits_and_unissued_handles_never_install_a_prefix() {
    let repo = Repo::new();
    let target = SRC.replace("Grey", "Gray");
    for invalid in [
        json!({"op":"inspect","handle":"s1","path":"src/view.ts"}),
        json!({"op":"inspect","handle":"s1","include_line":false}),
        json!({"op":"inspect","handle":"s1","files":["src/view.ts"]}),
        json!({"op":"inspect","handle":"s01"}),
        json!({"op":"change","base":"r0","edits":[{"span":"s1","replace":target,"new":target,"old":SRC}]}),
        json!({"op":"change","base":"r0","edits":[{"span":"s1","replace":target},{"span":"s1","old":"Grey","new":"Blue"}]}),
        json!({"op":"change","base":"r0","edits":[{"span":"s1","replace":target},{"span":"s9","replace":"x"}]}),
        replace("r0", "s1", SRC),
    ] {
        let run = repo.run(
            FIX,
            &[
                inspect("src/view.ts"),
                invalid,
                replace("r0", "s1", &target),
            ],
        );
        run.expect("verified", 0);
        assert_eq!(run.receipt()["usage"]["invalid_actions"], 1);
        assert_eq!(run.receipt()["usage"]["edits"], 1);
        assert_eq!(run.receipt()["usage"]["checks"], 2);
    }
    assert_eq!(repo.source(), SRC);
}

#[test]
fn handle_recall_reopens_all_inputs_after_the_client_wait() {
    let repo = Repo::new();
    repo.write("src/other.ts", "const other = 1;\n");
    let mut client = repo.duplex(ASK);
    client.wait_for("decision_required");
    client.send(line(1));
    client.wait_for("decision_required");
    repo.write("src/other.ts", "const other = 2;\n");
    client.send(recall("s1"));
    let answer = client.read();
    assert_eq!(answer["event"], "terminal");
    assert_eq!(answer["status"], "stale");
    assert_eq!(client.close(), 5);
}

#[test]
fn adjacent_mixed_edits_require_exact_line_endings_and_distinct_intervals() {
    let repo = Repo::new();
    let crlf = SRC.replace('\n', "\r\n");
    repo.write("src/view.ts", &crlf);
    let mut edits = json!({"op":"change","base":"r0","edits":[
        {"span":"s1","replace":"export const label = \"Gray\";\n"},
        {"span":"s2","old":"saved = 42;","new":"saved = 42; // preserved"}
    ]});
    let bad = edits.clone();
    edits["edits"][0]["replace"] = json!("export const label = \"Gray\";\r\n");
    let run = repo.run(FIX, &[line(1), line(2), bad, edits]);
    run.expect("verified", 0);
    assert_eq!(run.receipt()["usage"]["invalid_actions"], 1);
    assert_eq!(run.receipt()["usage"]["edits"], 1);
    assert_eq!(run.receipt()["usage"]["checks"], 2);
    assert_eq!(repo.source(), crlf);
}
