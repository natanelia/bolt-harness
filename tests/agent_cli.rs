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
    let integrity = repo.run(&["verify-export", run.task(), "--dir", dest], &[]);
    integrity.expect("answered", 0);
    assert_eq!(integrity.last()["result"]["verified"], false);
    assert_eq!(integrity.last()["result"]["contract_status"], "partial");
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
    assert_eq!(r.receipt()["review"]["time_source"], "reported");
    let path = repo.state.join(format!("{}.review", task.task()));
    let saved = fs::read(&path).unwrap();
    // The file may contain all the correct bytes while its writer is
    // still waiting for the final sync. A concurrent reader must stop.
    let live = fs::OpenOptions::new()
        .read(true)
        .write(true)
        .open(&path)
        .unwrap();
    live.try_lock().unwrap();
    let busy = repo.run(&["review", task.task()], &[]);
    busy.expect("unresolved", 6);
    assert!(!busy.text.contains("review_ms"));
    drop(live);
    record(task.revision()).expect("stale", 5);
    assert_eq!(fs::read(&path).unwrap(), saved);
    fs::write(&path, &saved[..saved.len() - 1]).unwrap();
    let torn = repo.run(&["review", task.task()], &[]);
    torn.expect("unresolved", 6);
    assert!(!torn.text.contains("review_ms"));
    // Legacy notes lack a clock source. Never attribute them to chat.
    let mut legacy: Value = serde_json::from_slice(&saved).unwrap();
    legacy.as_object_mut().unwrap().remove("time_source");
    fs::write(&path, legacy.to_string()).unwrap();
    let old = repo.run(&["review", task.task()], &[]);
    old.expect("verified", 0);
    assert_eq!(old.receipt()["review"]["time_source"], "reported");
    for field in ["time_source", "unauthorized_extra"] {
        let mut invalid = legacy.clone();
        invalid[field] = json!("do-not-display-this");
        fs::write(&path, invalid.to_string()).unwrap();
        let rejected = repo.run(&["review", task.task()], &[]);
        assert_ne!(rejected.code, 0);
        assert!(!rejected.text.contains("do-not-display-this"));
    }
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

fn read_page(start: u32, end: u32) -> Value {
    json!({"op":"inspect","path":"src/book.ts","start":start,"end":end})
}

#[test]
fn an_explicit_long_read_does_not_widen_edits_or_ordinary_pages() {
    let repo = Repo::new();
    let body = format!("{}\n", "a".repeat(63)).repeat(2048);
    repo.write("src/book.ts", &body);
    for (end, lines) in [(0, 100), (200, 192), (201, 201), (512, 512)] {
        let run = repo.run(ASK, &[read_page(1, end), finish()]);
        run.expect("answered", 0);
        let page = &run
            .events
            .iter()
            .find(|e| e["event"] == "observation")
            .unwrap()["result"];
        assert_eq!(page["editable"], false);
        assert_eq!(page["end"], lines);
        assert_eq!(page["more"], true);
        assert_eq!(page["text"], &body[..lines * 64]);
        assert_eq!(run.receipt()["references"][0]["to"], lines * 64);
    }
    repo.run(ASK, &[read_page(1, 513)]).expect("blocked", 2);
    repo.run(FIX, &[read_page(1, 201)]).expect("blocked", 2);
}

#[test]
fn wide_pages_preserve_exact_bytes_and_end_of_file() {
    let repo = Repo::new();
    let prefix = format!("{}\r\n", "é".repeat(31)).repeat(512);
    let source = format!("{prefix}last line");
    repo.write("src/book.ts", &source);
    let run = repo.run(
        ASK,
        &[
            read_page(1, 512),
            read_page(513, 1024),
            json!({"op":"finish","answer":"covered both spans","refs":["s1","s2"]}),
        ],
    );
    run.expect("answered", 0);
    let pages: Vec<_> = run
        .events
        .iter()
        .filter(|e| e["event"] == "observation")
        .map(|e| &e["result"])
        .collect();
    assert_eq!(pages[0]["text"], prefix);
    assert_eq!(pages[1]["text"], "last line");
    assert_eq!(pages[1]["more"], false);
    let refs = &run.receipt()["references"];
    assert_eq!(refs[0]["to"], 32768);
    assert_eq!(refs[1]["from"], 32768);
    assert_eq!(refs[1]["to"], source.len());
}

#[test]
fn wide_reads_still_check_the_unread_tail_before_returning_more() {
    let repo = Repo::new();
    let data = format!("{}\n", "a".repeat(63)).repeat(1024);
    repo.write("src/book.ts", &data);
    let mut client = repo.duplex(ASK);
    client.wait_for("decision_required");
    client.send(read_page(1, 512));
    client.wait_for("decision_required");
    let mut changed = data.into_bytes();
    changed[65534] = b'b';
    repo.write("src/book.ts", &changed);
    client.send(read_page(513, 1024));
    assert_eq!(client.wait_for("terminal")["status"], "stale");
    assert_eq!(client.close(), 5);
}

fn locate(path: &str, query: &str) -> Value {
    json!({"op":"inspect","path":path,"start":0,"end":0,"query":query,"include_line":true})
}

fn observation(run: &Run) -> &Value {
    &run.events
        .iter()
        .find(|v| v["event"] == "observation")
        .unwrap()["result"]
}

#[test]
fn a_unique_literal_can_supply_the_same_citation_as_a_separate_inspection() {
    let repo = Repo::new();
    for (body, text) in [
        (
            "one\n  let café = \"天\";\r\nlast",
            "  let café = \"天\";\r\n",
        ),
        ("µ\nlet café = \"天\";", "let café = \"天\";"),
    ] {
        repo.write("src/view.ts", body);
        let ordinary = repo.run(
            ASK,
            &[
                json!({"op":"inspect","path":"","query":"天"}),
                json!({"op":"inspect","path":"src/view.ts","start":2,"end":2}),
                finish(),
            ],
        );
        let one = repo.run(ASK, &[locate("", "天"), finish()]);
        ordinary.expect("answered", 0);
        one.expect("answered", 0);
        assert_eq!(ordinary.receipt()["usage"]["decisions"], 3);
        assert_eq!(one.receipt()["usage"]["decisions"], 2);
        assert_eq!(
            one.receipt()["references"],
            ordinary.receipt()["references"]
        );
        assert_eq!(one.receipt()["references"][0]["line"], 2);
        assert_eq!(one.receipt()["usage"]["checks"], 0);
        assert_eq!(one.receipt()["host_changes"], false);
        assert!(observation(&ordinary).get("citation").is_none());
        assert_eq!(observation(&one)["hits"], observation(&ordinary)["hits"]);
        let line = &observation(&one)["citation"];
        assert_eq!(line["span"], "s1");
        assert_eq!(line["text"], text);
        assert_eq!(line["editable"], false);
        assert_eq!(repo.source(), body);
        let reviewed = repo.run(&["review", one.task()], &[]);
        reviewed.expect("answered", 0);
        assert_eq!(
            reviewed.receipt()["references"],
            one.receipt()["references"]
        );
    }
}

#[test]
fn uncertain_or_large_hits_create_no_implicit_handles() {
    let repo = Repo::new();
    let cases = [
        ("no match".to_owned(), 0),
        ("ababa\n".to_owned(), 1), // one non-overlapping hit, two possible sites
        ("aba aba\n".to_owned(), 2),
        ("aba\n".repeat(30), 30),
        (format!("{}aba\n", "a".repeat(1021)), 1),
    ];
    for (body, count) in cases {
        repo.write("src/view.ts", body);
        let run = repo.run(ASK, &[locate("", "aba"), finish()]);
        // The client tried to use s1 without having received a handle.
        run.expect("blocked", 2);
        assert!(run.receipt()["references"].as_array().unwrap().is_empty());
        let result = observation(&run);
        assert_eq!(result["matches"], count);
        assert_eq!(result["truncated"], count > 24);
        assert!(result.get("citation").is_none());
    }
    repo.write("src/view.ts", format!("{}aba\n", "a".repeat(1020)));
    let at_limit = repo.run(ASK, &[locate("", "aba"), finish()]);
    at_limit.expect("answered", 0);
    assert_eq!(at_limit.receipt()["references"][0]["to"], 1024);
}

#[test]
fn literal_citations_are_scoped_and_optional() {
    let repo = Repo::new();
    repo.write("src/second.ts", "const other = 'Grey';\n");
    let many = repo.run(ASK, &[locate("", "Grey"), inspect("src/view.ts"), finish()]);
    many.expect("answered", 0);
    assert_eq!(observation(&many)["matches"], 2);
    assert!(observation(&many).get("citation").is_none());
    let one = repo.run(ASK, &[locate("src/second.ts", "Grey"), finish()]);
    one.expect("answered", 0);
    assert_eq!(one.receipt()["references"][0]["path"], "src/second.ts");
    let repeat = repo.run(
        ASK,
        &[
            locate("src/second.ts", "Grey"),
            inspect("src/second.ts"),
            finish(),
        ],
    );
    repeat.expect("answered", 0);
    assert!(
        repeat
            .events
            .iter()
            .filter(|v| v["event"] == "observation")
            .all(|v| {
                let hit = &v["result"];
                hit["span"] == "s1" || hit["citation"]["span"] == "s1"
            })
    );
    repo.run(ASK, &[locate("../outside.ts", "secret")])
        .expect("blocked", 2);
    repo.run(ASK, &[locate("src/view.ts", "")])
        .expect("blocked", 2);
    let mut mixed = locate("src/view.ts", "Grey");
    mixed["end"] = json!(1);
    repo.run(ASK, &[mixed]).expect("blocked", 2);
    let patch = repo.run(
        FIX,
        &[
            locate("src/view.ts", "Grey"),
            change("r0", "s1", "Grey", "Gray"),
        ],
    );
    patch.expect("verified", 0);
    assert_eq!(observation(&patch)["citation"]["editable"], true);
    assert_eq!(patch.receipt()["usage"]["decisions"], 2);
    assert_eq!(patch.receipt()["after"]["passed"], 3);
    let ambiguous = repo.run(
        FIX,
        &[
            locate("", "Grey"),
            inspect("src/view.ts"),
            change("r0", "s1", "Grey", "Gray"),
        ],
    );
    ambiguous.expect("verified", 0);
    assert!(observation(&ambiguous).get("citation").is_none());
    assert_eq!(repo.source(), SRC);
}

#[test]
fn a_change_elsewhere_invalidates_a_unique_match_before_delivery() {
    let repo = Repo::new();
    repo.write("src/other.ts", "// Gray\n");
    let mut client = repo.duplex(ASK);
    client.wait_for("decision_required");
    client.send(locate("", "Grey"));
    let hit = client.wait_for("observation");
    assert_eq!(hit["result"]["citation"]["span"], "s1");
    client.wait_for("decision_required");
    repo.write("src/other.ts", "// Grey\n");
    client.send(finish());
    let end = client.wait_for("terminal");
    assert_eq!(end["status"], "stale");
    assert_eq!(client.close(), 5);
}

fn group(names: &[&str]) -> Value {
    json!({"op":"inspect","files":names})
}

#[test]
fn a_full_group_preserves_requested_order_exact_offsets_and_current_references() {
    let repo = Repo::new();
    let paths = ["src/c.ts", "src/blank.py", "src/a.js", "src/end.ts"];
    let awkward = format!("{}😀{}", "k".repeat(40 * 1024 - 1), "🚊".repeat(10240));
    let tiny = "\"\\\t\r\n日é";
    let escaped = "\\".repeat(128 * 1024 - awkward.len() - tiny.len());
    let bodies = [awkward.as_str(), "", tiny, escaped.as_str()];
    for (path, body) in paths.iter().zip(bodies) {
        repo.write(path, body);
    }
    let run = repo.run(
        ASK,
        &[
            group(&paths),
            json!({"op":"finish","answer":"Four files.","refs":["s1","s2","s3","s4"]}),
        ],
    );
    run.expect("answered", 0);
    let mut parts = 0;
    let mut index = 0;
    let mut offset = 0;
    for event in run.events.iter().filter(|v| v["event"] == "observation") {
        assert!(event.to_string().len() <= 95 * 1024);
        let page = &event["result"];
        assert_eq!(event["op"], "inspect");
        assert_eq!(event["base"], "r0");
        assert_eq!(page["bytes"], 128 * 1024);
        assert_eq!(page["part"], parts);
        for entry in page["files"].as_array().unwrap() {
            assert_eq!(entry["path"], paths[index]);
            assert_eq!(entry["span"], format!("s{}", index + 1));
            assert_eq!(entry["bytes"], bodies[index].len());
            assert_eq!(entry["offset"], offset);
            let text = entry["text"].as_str().unwrap();
            assert_eq!(text, &bodies[index][offset..offset + text.len()]);
            offset += text.len();
            if offset == bodies[index].len() {
                offset = 0;
                index += 1;
            }
        }
        assert_eq!(page["more"], index != bodies.len());
        parts += 1;
    }
    assert_eq!((index, offset, parts), (4, 0, 4));
    assert_eq!(run.receipt()["usage"]["decisions"], 2);
    for (i, r) in run.receipt()["references"]
        .as_array()
        .unwrap()
        .iter()
        .enumerate()
    {
        assert_eq!(r["path"], paths[i]);
        assert_eq!(r["revision"], run.receipt()["base"]);
        assert_eq!(r["line"], 1);
        assert_eq!(r["from"], 0);
        assert_eq!(r["to"], bodies[i].len());
    }
    let reviewed = repo.run(&["review", run.task()], &[]);
    reviewed.expect("answered", 0);
    assert_eq!(reviewed.receipt(), run.receipt());
}

#[test]
fn group_validation_never_grants_a_prefix_handle() {
    let repo = Repo::new();
    let one = "src/view.ts";
    let two = "src/other.ts";
    repo.write(two, "q".repeat(128 * 1024));
    for names in [&[one, one][..], &[one, "../outside.ts"], &[], &[one; 17]] {
        let denied = repo.run(ASK, &[group(names)]);
        denied.expect("blocked", 2);
        assert!(!denied.events.iter().any(|e| e["event"] == "observation"));
    }
    let over = repo.run(ASK, &[group(&[one, two]), finish()]);
    over.expect("blocked", 2);
    assert_eq!(over.receipt()["usage"]["invalid_actions"], 1);
    assert!(!over.text.contains("export const label"));
    let corrected = repo.run(ASK, &[group(&[one, two]), group(&[two]), finish()]);
    corrected.expect("answered", 0);
    assert_eq!(corrected.receipt()["references"][0]["path"], two);
    repo.run(FIX, &[group(&[one])]).expect("blocked", 2);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn mixed_or_malformed_file_requests_are_unavailable_until_corrected() {
    let repo = Repo::new();
    for invalid in [
        json!({"op":"inspect","path":"src/view.ts","files":["src/view.ts"]}),
        json!({"op":"inspect","files":["src/view.ts"],"query":"label"}),
        json!({"op":"inspect","files":["src/view.ts"],"start":1}),
        json!({"op":"inspect","files":["src/view.ts"],"include_line":false}),
        json!({"op":"inspect","files":null}),
        json!({"op":"inspect","files":["src/view.ts",true]}),
        json!({"op":"inspect"}),
    ] {
        let r = repo.run(ASK, &[invalid, inspect("src/view.ts"), finish()]);
        r.expect("answered", 0);
        assert_eq!(r.receipt()["usage"]["invalid_actions"], 1);
        assert!(
            r.events
                .iter()
                .find(|e| e["event"] == "observation")
                .unwrap()["result"]["rejected"]
                .is_string()
        );
    }
}

#[test]
fn a_group_reuses_spans_and_reordering_is_not_progress() {
    let repo = Repo::new();
    repo.write("src/y.py", "a = 1\n");
    let both = ["src/view.ts", "src/y.py"];
    let reverse = ["src/y.py", "src/view.ts"];
    let run = repo.run(
        ASK,
        &[
            inspect(both[0]),
            group(&both),
            group(&reverse),
            group(&both),
            finish(),
        ],
    );
    run.expect("partial", 5);
    assert_eq!(run.receipt()["usage"]["decisions"], 4);
    assert_eq!(run.receipt()["usage"]["repeated_reads"], 2);
    let mut groups = run
        .events
        .iter()
        .filter_map(|e| e["result"]["files"].as_array());
    assert_eq!(groups.next().unwrap()[0]["span"], "s1");
    assert_eq!(groups.next().unwrap()[0]["span"], "s2");
}

#[test]
fn the_whole_selection_is_checked_even_for_one_requested_file() {
    let repo = Repo::new();
    repo.write("src/unread.ts", "const x = 1;");
    for change_first in [true, false] {
        repo.write("src/unread.ts", "const x = 1;");
        let mut client = repo.duplex(ASK);
        client.wait_for("decision_required");
        if !change_first {
            client.send(group(&["src/view.ts"]));
            client.wait_for("decision_required");
        }
        repo.write("src/unread.ts", "const x = 2;");
        client.send(if change_first {
            group(&["src/view.ts"])
        } else {
            finish()
        });
        let next = client.read();
        assert_eq!(next["event"], "terminal");
        assert_eq!(next["status"], "stale");
        assert_eq!(client.close(), 5);
    }
}

#[test]
fn a_buffered_finish_cannot_turn_a_broken_source_stream_into_an_answer() {
    use std::io::{BufRead, BufReader, Write};
    let repo = Repo::new();
    repo.write("src/full.py", "\\".repeat(128 * 1024));
    let mut child = repo.command().args(ASK).spawn().unwrap();
    let mut input = child.stdin.take().unwrap();
    let mut lines = BufReader::new(child.stdout.take().unwrap()).lines();
    let mut task = String::new();
    for line in lines.by_ref() {
        let event: Value = serde_json::from_str(&line.unwrap()).unwrap();
        if event["event"] == "decision_required" {
            task = event["task"].as_str().unwrap().into();
            break;
        }
    }
    assert!(!task.is_empty());
    drop(lines);
    writeln!(input, "{}\n{}", group(&["src/full.py"]), finish()).unwrap();
    drop(input);
    let result = child.wait_with_output().unwrap();
    assert_eq!(result.status.code(), Some(5));
    let saved = repo.run(&["review", &task], &[]);
    saved.expect("partial", 5);
    assert_eq!(saved.receipt()["usage"]["decisions"], 1);
    assert_eq!(saved.receipt()["references"], json!([]));
    assert_eq!(saved.receipt()["answer"], "");
}

#[test]
fn literal_offsets_and_bounded_excerpts_agree_with_str_match_indices() {
    let repo = Repo::new();
    let sample = "𐐀a𐐀 aaa aa\r\n月月日 /\n--<>a𐐀é\n".repeat(260);
    repo.write("src/mixed.ts", &sample);
    for needle in ["a𐐀", "月月", "aa", "𐐀", "<>", "a", "absent", "a𐐀é"] {
        let run = repo.run(
            ASK,
            &[
                json!({"op":"inspect","path":"src/mixed.ts","query":needle}),
                inspect("src/view.ts"),
                finish(),
            ],
        );
        run.expect("answered", 0);
        let result = &run
            .events
            .iter()
            .find(|v| v["event"] == "observation")
            .unwrap()["result"];
        let expected: Vec<_> = sample.match_indices(needle).map(|(at, _)| at).collect();
        assert_eq!(result["matches"], expected.len());
        assert_eq!(result["truncated"], expected.len() > 24);
        let hits = result["hits"].as_array().unwrap();
        assert_eq!(hits.len(), expected.len().min(24));
        for (hit, at) in hits.iter().zip(expected) {
            assert_eq!(hit["byte"], at);
            assert_eq!(hit["line"], 1 + sample[..at].matches('\n').count());
            let excerpt: String = sample[at..]
                .split('\n')
                .next()
                .unwrap()
                .chars()
                .take(96)
                .collect();
            assert_eq!(hit["excerpt"], excerpt);
        }
    }
}

#[test]
fn focus_is_the_same_bounded_inspection_before_the_first_decision() {
    let repo = Repo::new();
    let fix = repo.run(
        &[FIX, &["--focus", "src/view.ts", "--max-decisions", "1"]].concat(),
        &[change("r0", "s1", "Grey", "Gray")],
    );
    fix.expect("verified", 0);
    let explicit = repo.fix();
    explicit.expect("verified", 0);
    assert_eq!(fix.receipt()["usage"]["decisions"], 1);
    assert_eq!(fix.receipt()["usage"]["checks"], 2);
    assert_eq!(fix.revision(), explicit.revision());
    let first = |event: &&Value| event["op"] == "inspect";
    let initial = fix
        .events
        .iter()
        .position(|e| e["op"] == "inspect")
        .unwrap();
    assert!(
        fix.events[..initial]
            .iter()
            .any(|e| e["operation"] == "evidence")
    );
    assert_eq!(fix.events[initial + 1]["event"], "decision_required");
    assert_eq!(
        fix.events[initial]["result"],
        explicit.events.iter().find(first).unwrap()["result"]
    );
    assert_eq!(repo.source(), SRC);

    let args = [ASK, &["--focus", "src/view.ts"]].concat();
    repo.write("src/view.ts", "x\n".repeat(101));
    let ask = repo.run(&args, &[inspect("src/view.ts"), finish()]);
    ask.expect("answered", 0);
    let excerpt = &ask.events.iter().find(first).unwrap()["result"];
    assert_eq!(excerpt["end"], 100);
    assert_eq!(excerpt["more"], true);
    assert_eq!(excerpt["editable"], false);
    assert_eq!(ask.receipt()["usage"]["repeated_reads"], 1);
    assert_eq!(ask.receipt()["references"][0]["to"], 200);
    repo.write("src/view.ts", "x".repeat(12289));
    let long = repo.run(&args, &[]);
    long.expect("partial", 5);
    assert_eq!(long.receipt()["usage"]["decisions"], 0);
}

#[test]
fn focus_cannot_grant_a_path_or_reuse_a_stale_handle() {
    let repo = Repo::new();
    repo.write("outside.ts", "private");
    for name in [
        "outside.ts",
        "src/VIEW.ts",
        "../view.ts",
        "src/./view.ts",
        "src/absent.ts",
    ] {
        let run = repo.run(&[ASK, &["--focus", name]].concat(), &[]);
        run.expect("blocked", 2);
        assert!(!run.text.contains("private"));
        assert!(run.last()["receipt"].is_null());
    }
    assert!(!repo.state.exists());
    let mut c = repo.duplex(&[FIX, &["--focus", "src/view.ts"]].concat());
    c.wait_for("decision_required");
    repo.write("src/view.ts", SRC.replace("Grey", "Blue"));
    c.send(change("r0", "s1", "Grey", "Gray"));
    let terminal = c.wait_for("terminal");
    assert_eq!(terminal["status"], "stale");
    assert_eq!(terminal["receipt"]["usage"]["edits"], 0);
    assert_eq!(c.close(), 5);
}

fn literals(queries: &[&str]) -> Value {
    json!({"op":"inspect","queries":queries,"include_line":true})
}

#[test]
fn grouped_literals_match_individual_searches_with_separate_limits_and_handles() {
    let repo = Repo::new();
    repo.write(
        "src/note.ts",
        format!("αβγ\r\n{}\nababa\n", "other\n".repeat(32)),
    );
    let words = ["other", "αβ", "aba", "missing"];
    let serial = repo.run(
        ASK,
        &[
            locate("", words[0]),
            locate("", words[1]),
            locate("", words[2]),
            locate("", words[3]),
            finish(),
        ],
    );
    let batch = repo.run(ASK, &[literals(&words), finish()]);
    serial.expect("answered", 0);
    batch.expect("answered", 0);
    let results = observation(&batch)["results"].as_array().unwrap();
    let observations: Vec<_> = serial
        .events
        .iter()
        .filter(|v| v["event"] == "observation")
        .collect();
    assert_eq!(results.len(), 4);
    for (i, word) in words.iter().enumerate() {
        let mut one = observations[i]["result"].clone();
        one["query"] = json!(word);
        assert_eq!(results[i], one);
    }
    assert_eq!(results[0]["matches"], 32);
    assert_eq!(results[0]["hits"].as_array().unwrap().len(), 24);
    assert_eq!(results[1]["citation"]["text"], "αβγ\r\n");
    assert_eq!(results[1]["citation"]["span"], "s1");
    assert!(results[2]["citation"].is_null());
    assert_eq!(results[3]["matches"], 0);
    assert_eq!(
        batch.receipt()["references"],
        serial.receipt()["references"]
    );
    assert_eq!(batch.receipt()["usage"]["decisions"], 2);
}

#[test]
fn grouped_literals_do_not_grant_new_access_or_progress_from_reordering() {
    let repo = Repo::new();
    for queries in [
        vec![],
        vec!["Grey"],
        vec!["Grey", ""],
        vec!["Grey", "Grey"],
        vec!["Grey", "a\nb"],
        vec!["Grey", "a", "b", "c", "d"],
        vec!["Grey", "password=redacted"],
    ] {
        let r = repo.run(ASK, &[literals(&queries)]);
        r.expect("blocked", 2);
        assert!(!r.events.iter().any(|v| v["event"] == "observation"));
        assert!(!r.text.contains("password="));
    }
    let group = literals(&["Grey", "saved"]);
    let patch = repo.run(FIX, &[group.clone(), change("r0", "s1", "Grey", "Gray")]);
    patch.expect("verified", 0);
    let hits = &observation(&patch)["results"];
    assert_eq!(hits[0]["citation"]["span"], "s1");
    assert_eq!(hits[1]["citation"]["span"], "s2");
    assert_eq!(patch.receipt()["obligations"]["stale"], 4);
    assert_eq!(patch.receipt()["usage"]["decisions"], 2);
    assert_eq!(patch.receipt()["usage"]["checks"], 2);
    assert_eq!(repo.source(), SRC);
    let repeat = repo.run(
        ASK,
        &[
            group,
            literals(&["saved", "Grey"]),
            locate("", "Grey"),
            finish(),
        ],
    );
    repeat.expect("partial", 5);
    assert_eq!(repeat.receipt()["usage"]["repeated_reads"], 2);
    assert_eq!(repeat.receipt()["usage"]["decisions"], 3);
    let corrected = repo.run(
        ASK,
        &[
            json!({"op":"inspect","queries":["saved","Grey"],"path":"src/view.ts"}),
            inspect("src/view.ts"),
            finish(),
        ],
    );
    corrected.expect("answered", 0);
    assert_eq!(corrected.receipt()["usage"]["invalid_actions"], 1);
}

#[test]
fn grouped_literals_recheck_unread_neighbors_even_on_a_negative_result() {
    let repo = Repo::new();
    repo.write("src/other.ts", "unrelated");
    let mut c = repo.duplex(ASK);
    c.wait_for("decision_required");
    c.send(literals(&["Grey", "new-hit"]));
    c.wait_for("decision_required");
    repo.write("src/other.ts", "new-hit!!");
    c.send(finish());
    let result = c.read();
    assert_eq!(result["status"], "stale");
    assert_eq!(c.close(), 5);
}

#[test]
fn search_spans_preserve_bytes_authority_and_scope_dependencies_in_repairs() {
    let repo = Repo::new();
    repo.write("src/view.ts",format!("// duplicate: ababa\r\n// {}\r\nexport const label = \"Grey\"; // λ\r\nexport const saved = 42;", "Ω".repeat(516)));
    repo.write("src/rule.ts", "// Graph reference only\r\n");
    let args = [
        "run",
        "Use Gray",
        "--provider",
        "session",
        "--file",
        "src/view.ts",
        "--read",
        "src/rule.ts",
        "--contract",
        "cases.json",
    ];
    let group = literals(&["aba", "ΩΩ", "λ", "Graph"]);
    let denied = repo.run(
        &args,
        &[group.clone(), change("r0", "s2", "Graph", "Schema")],
    );
    denied.expect("blocked", 2);
    let hits = &observation(&denied)["results"];
    assert_eq!(hits[0]["matches"], 1);
    assert!(hits[0].get("citation").is_none());
    assert!(hits[1].get("citation").is_none());
    assert_eq!(
        hits[2]["citation"]["text"],
        "export const label = \"Grey\"; // λ\r\n"
    );
    assert_eq!(hits[2]["citation"]["span"], "s1");
    assert_eq!(hits[2]["citation"]["start"], 3);
    assert_eq!(hits[3]["citation"]["span"], "s2");
    assert_eq!(hits[3]["citation"]["editable"], false);
    let repair = repo.run(&args, &[group, change("r0", "s1", "Grey", "Gray")]);
    repair.expect("verified", 0);
    assert_eq!(repair.receipt()["obligations"]["stale"], 5);
    assert_eq!(repair.receipt()["obligations"]["current"], 1);
    repo.run(&["review", repair.task()], &[])
        .expect("verified", 0);
    assert!(repo.source().contains("Grey"));
}

#[test]
fn a_multi_match_or_stale_group_cannot_authorize_a_repair() {
    let repo = Repo::new();
    repo.write("src/other.ts", "// other\n");
    let mut c = repo.duplex(FIX);
    c.wait_for("decision_required");
    c.send(literals(&["Grey", "absent"]));
    let result = c.wait_for("observation");
    assert_eq!(result["result"]["results"][0]["citation"]["span"], "s1");
    c.wait_for("decision_required");
    repo.write("src/other.ts", "// Grey\n");
    c.send(change("r0", "s1", "Grey", "Gray"));
    let end = c.wait_for("terminal");
    assert_eq!(end["status"], "stale");
    assert_eq!(end["receipt"]["usage"]["edits"], 0);
    assert_eq!(c.close(), 5);
    let run = repo.run(
        FIX,
        &[
            literals(&["Grey", "absent"]),
            inspect("src/view.ts"),
            change("r0", "s1", "Grey", "Gray"),
        ],
    );
    run.expect("verified", 0);
    let hit = &observation(&run)["results"][0];
    assert_eq!(hit["matches"], 2);
    assert!(hit.get("citation").is_none());
    assert_eq!(repo.source(), SRC);
}

#[test]
fn starting_literals_use_the_same_evidence_before_the_first_decision() {
    let repo = Repo::new();
    repo.write("src/peer.ts", "export const peer = 7;\n");
    repo.write("elsewhere.ts", "const outside = 'Grey';\n");
    let terms = ["Grey", "saved", "peer", "absent_unique_probe"];
    let focus = [
        "--focus-query",
        terms[0],
        "--focus-query",
        terms[1],
        "--focus-query",
        terms[2],
        "--focus-query",
        terms[3],
    ];
    let update = || change("r0", "s1", "Grey", "Gray");
    let known = repo.run(
        &[FIX, &focus, &["--max-decisions", "1"]].concat(),
        &[update()],
    );
    known.expect("verified", 0);
    let explicit = repo.run(FIX, &[literals(&terms), update()]);
    explicit.expect("verified", 0);
    assert_eq!(known.revision(), explicit.revision());
    assert_eq!(known.receipt()["usage"]["decisions"], 1);
    assert_eq!(known.receipt()["usage"]["checks"], 2);
    assert_eq!(explicit.receipt()["usage"]["decisions"], 2);
    assert_eq!(observation(&known), observation(&explicit));
    assert_eq!(
        known.receipt()["obligations"],
        explicit.receipt()["obligations"]
    );
    let first = known
        .events
        .iter()
        .position(|e| e["op"] == "inspect")
        .unwrap();
    assert!(
        known.events[..first]
            .iter()
            .any(|e| e["operation"] == "evidence")
    );
    assert_eq!(known.events[first + 1]["event"], "decision_required");
    let results = &observation(&known)["results"];
    assert_eq!(results[0]["matches"], 1);
    assert_eq!(results[0]["citation"]["span"], "s1");
    assert_eq!(results[2]["citation"]["path"], "src/peer.ts");
    assert_eq!(results[3]["matches"], 0);
    assert!(!known.text.contains("elsewhere.ts"));
    assert_eq!(repo.source(), SRC);
    let replay = repo.run(&["review", known.task()], &[]);
    replay.expect("verified", 0);
    assert!(!replay.text.contains("absent_unique_probe"));
}

#[test]
fn a_preselected_search_does_not_issue_a_grant_or_count_as_new_progress_twice() {
    let repo = Repo::new();
    let ask = repo.run(
        &[ASK, &["--focus-query", "Grey", "--no-history"]].concat(),
        &[locate("", "Grey"), finish()],
    );
    ask.expect("answered", 0);
    assert_eq!(ask.receipt()["usage"]["repeated_reads"], 1);
    assert!(!repo.state.exists());
    let args = [
        &[
            "fix",
            "Update the label",
            "--provider",
            "session",
            "--file",
            "src/peer.ts",
            "--read",
            "src/view.ts",
            "--focus-query",
            "Grey",
        ][..],
        &["--max-decisions", "1"],
    ]
    .concat();
    repo.write("src/peer.ts", "export const peer = 7;\n");
    let denied = repo.run(&args, &[change("r0", "s1", "Grey", "Gray")]);
    assert_eq!(
        observation(&denied)["results"][0]["citation"]["editable"],
        false
    );
    assert_ne!(denied.code, 0);
    assert_eq!(denied.receipt()["usage"]["edits"], 0);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn invalid_preselected_search_stops_before_account_or_task() {
    let repo = Repo::new();
    for extra in [
        vec!["--focus-query", ""],
        vec!["--focus-query", "a", "--focus-query", "a"],
        vec![
            "--focus-query",
            "a",
            "--focus-query",
            "b",
            "--focus-query",
            "c",
            "--focus-query",
            "d",
            "--focus-query",
            "e",
        ],
        vec!["--focus-query", "a", "--focus-query", "b\nc"],
        vec!["--focus-query", "a", "--focus-query", "api_key=withheld"],
        vec!["--focus-query", "a", "--focus", "src/view.ts"],
        vec!["--focus-query", "a", "--follow", "id"],
    ] {
        let run = repo.run(
            &[
                &["ask", "locate label", "--read", "src/view.ts"][..],
                &extra,
            ]
            .concat(),
            &[],
        );
        run.expect("blocked", 2);
        assert_eq!(run.events.len(), 1);
        assert!(!run.text.contains("withheld"));
        assert!(!run.text.contains("bh login"));
        assert!(!repo.state.exists());
    }
}

#[test]
fn negative_opening_search_depends_on_the_whole_selection_after_waiting() {
    let repo = Repo::new();
    let mut c =
        repo.duplex(&[ASK, &["--focus-query", "Grey", "--focus-query", "missing"]].concat());
    let required = c.wait_for("decision_required");
    assert_eq!(required["turn"], 1);
    repo.write("src/new.ts", "// missing\n");
    c.send(finish());
    let last = c.wait_for("terminal");
    assert_eq!(last["status"], "stale");
    assert_eq!(c.close(), 5);
}
