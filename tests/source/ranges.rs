use crate::common::*;
use serde_json::{Value, json};

const SOURCE: &str = "src/view.ts";
const OTHER: &str = "src/sibling.py";

fn lines(path: &str, first: usize, last: usize) -> Value {
    json!({"path":path,"start":first,"end":last})
}
fn group(ranges: &[Value]) -> Value {
    json!({"op":"inspect","ranges":ranges})
}
fn single(mut item: Value) -> Value {
    item["op"] = json!("inspect");
    item
}
fn observations(run: &Run) -> Vec<&Value> {
    run.events
        .iter()
        .filter(|e| e["event"] == "observation")
        .map(|e| &e["result"])
        .collect()
}

#[test]
fn exact_ranges_agree_with_serial_lines_and_preserve_input_order() {
    let repo = Repo::new();
    repo.write(OTHER, "# café\r\nnote = 2\r\nπ = 3");
    let ranges = [lines(SOURCE, 2, 2), lines(OTHER, 2, 3), lines(SOURCE, 1, 1)];
    let mut actions: Vec<_> = ranges.iter().cloned().map(single).collect();
    actions.push(finish());
    let serial = repo.run(ASK, &actions);
    let grouped = repo.run(ASK, &[group(&ranges), finish()]);
    serial.expect("answered", 0);
    grouped.expect("answered", 0);
    let observations = observations(&serial);
    let batch = grouped
        .events
        .iter()
        .find(|v| v["event"] == "observation")
        .unwrap();
    let rows = batch["result"]["ranges"].as_array().unwrap();
    assert_eq!(rows.len(), 3);
    for (expected, actual) in observations.iter().zip(rows) {
        assert_eq!(**expected, *actual);
    }
    assert_eq!(rows[1]["text"], "note = 2\r\nπ = 3");
    assert_eq!(rows[2]["span"], "s3");
    assert_eq!(
        serial.receipt()["references"],
        grouped.receipt()["references"]
    );
    assert_eq!(grouped.receipt()["usage"]["decisions"], 2);
}

#[test]
fn handles_are_private_edit_targets_and_only_affected_observations_expire() {
    let repo = Repo::new();
    repo.write(OTHER, "note = 3\n");
    let run = repo.run(
        FIX,
        &[
            group(&[lines(OTHER, 1, 1), lines(SOURCE, 1, 1), lines(SOURCE, 2, 2)]),
            change("r0", "s2", "Grey", "Gray"),
        ],
    );
    run.expect("verified", 0);
    assert_eq!(run.receipt()["usage"]["decisions"], 2);
    assert_eq!(run.receipt()["obligations"]["stale"], 2);
    assert_eq!(repo.source(), SRC);
    let denied = repo.run(
        &[
            "fix",
            "note",
            "--provider",
            "session",
            "--file",
            SOURCE,
            "--read",
            OTHER,
        ],
        &[
            group(&[lines(SOURCE, 1, 1), lines(OTHER, 1, 1)]),
            change("r0", "s2", "3", "4"),
        ],
    );
    denied.expect("blocked", 2);
    assert_eq!(denied.receipt()["usage"]["edits"], 0);
}

#[test]
fn no_granted_prefix_on_bad_member_and_no_progress_from_regrouping() {
    let repo = Repo::new();
    let a = lines(SOURCE, 1, 1);
    let b = lines(SOURCE, 2, 2);
    for members in [
        vec![],
        vec![a.clone()],
        vec![a.clone(), lines(SOURCE, 1, 2)],
        vec![a.clone(), lines(OTHER, 1, 1)],
        vec![a.clone(), lines(SOURCE, 0, 2)],
        vec![a.clone(), lines(SOURCE, 2, 0)],
        vec![a.clone(), lines(SOURCE, 3, 2)],
        vec![a.clone(), lines(SOURCE, 2, 202)],
        (0..9).map(|i| lines(SOURCE, i + 1, i + 1)).collect(),
    ] {
        let denied = repo.run(ASK, &[group(&members)]);
        denied.expect("blocked", 2);
        assert!(observations(&denied).is_empty());
    }
    let repeated = repo.run(
        ASK,
        &[
            group(&[a.clone(), b.clone()]),
            group(&[b, a.clone()]),
            single(a),
            finish(),
        ],
    );
    repeated.expect("partial", 5);
    assert_eq!(repeated.receipt()["usage"]["repeated_reads"], 2);
    assert_eq!(repeated.receipt()["usage"]["decisions"], 3);
}

#[test]
fn exceeding_the_shared_byte_or_line_limit_issues_no_prefix_handles() {
    let repo = Repo::new();
    let line = |n: usize| format!("{}{}", "# ".repeat(n / 2 - 1), " \n");
    repo.write(OTHER, format!("{}{}{}", line(6144), line(6144), line(6146)));
    let first = lines(OTHER, 1, 1);
    let second = lines(OTHER, 2, 2);
    let fits = repo.run(ASK, &[group(&[first.clone(), second.clone()]), finish()]);
    fits.expect("answered", 0);
    for mode in [
        group(&[first.clone(), lines(OTHER, 3, 3)]),
        group(&[first.clone(), lines(SOURCE, 1, 3)]),
        json!({"op":"inspect","ranges":[first,second],"path":""}),
        json!({"op":"inspect","ranges":[first,second],"queries":["X","Y"]}),
        json!({"op":"inspect","ranges":[first,{"path":SOURCE,"start":1,"end":1,"old":"x"}]}),
    ] {
        let retry = repo.run(ASK, &[mode, inspect(SOURCE), finish()]);
        retry.expect("answered", 0);
        let replies = observations(&retry);
        assert!(replies[0]["rejected"].is_string());
        assert!(replies[0]["ranges"].is_null());
        assert_eq!(replies[1]["span"], "s1");
        assert_eq!(retry.receipt()["usage"]["invalid_actions"], 1);
    }
}

#[test]
fn precise_opening_ranges_agree_with_inspection_and_save_one_decision() {
    let repo = Repo::new();
    repo.write(OTHER, "top\nπ = 2\r\nthird\n");
    let args = [
        FIX,
        &[
            "--focus",
            "src/sibling.py:2-3,src/view.ts:1",
            "--max-decisions",
            "1",
        ],
    ]
    .concat();
    let edit = change("r0", "s2", "Grey", "Gray");
    let fast = repo.run(&args, std::slice::from_ref(&edit));
    fast.expect("verified", 0);
    let ranges = [lines(OTHER, 2, 3), lines(SOURCE, 1, 1)];
    let ordinary = repo.run(FIX, &[group(&ranges), edit]);
    ordinary.expect("verified", 0);
    assert_eq!(observations(&fast)[0], observations(&ordinary)[0]);
    assert_eq!(
        fast.events[0]["focus"],
        json!({"ranges":ranges,"max_bytes":12288})
    );
    assert_eq!(fast.receipt()["usage"]["decisions"], 1);
    assert_eq!(ordinary.receipt()["usage"]["decisions"], 2);
    for field in [
        "base",
        "candidate",
        "patch_digest",
        "contract",
        "before",
        "after",
    ] {
        assert_eq!(fast.receipt()[field], ordinary.receipt()[field]);
    }
    assert_eq!(repo.source(), SRC);
    repo.run(&["review", fast.task()], &[])
        .expect("verified", 0);
}

#[test]
fn exact_opening_view_is_all_or_nothing_and_keeps_the_normal_bounds() {
    let repo = Repo::new();
    repo.write(OTHER, format!("{}tail\n", "note = 2\n".repeat(220)));
    let one = repo.run(
        &[ASK, &["--focus", "src/sibling.py:221"]].concat(),
        &[finish()],
    );
    one.expect("answered", 0);
    let view = observations(&one)[0];
    assert_eq!(view["text"], "tail\n");
    assert_eq!(view["editable"], false);
    assert_eq!(view["start"], 221);
    assert_eq!(one.receipt()["references"][0]["line"], 221);

    for focus in [
        "src/view.ts:1,src/view.ts:1-2",
        "src/view.ts:0",
        "src/view.ts:1-",
        "src/view.ts:+2",
        "src/view.ts:3-1",
        "src/view.ts:01",
        "src/view.ts:1,",
        "src/view.ts:2,src/no.ts:1",
        "src/view.ts:2,../escape.ts:1",
        "src/sibling.py:1-201",
        "src/sibling.py:1,src/view.ts",
        "src/view.ts:99999999999999999999999999",
        &["src/view.ts:1"; 9].join(","),
    ] {
        let denied = repo.run(&[ASK, &["--focus", focus]].concat(), &[]);
        denied.expect("blocked", 2);
        assert!(observations(&denied).is_empty());
        assert!(denied.last()["receipt"].is_null());
    }

    repo.write(OTHER, format!("{}\n{}", "x".repeat(6143), "y".repeat(6145)));
    for focus in [
        "src/view.ts:1-3",
        "src/view.ts:1,src/sibling.py:3",
        "src/sibling.py:1,src/sibling.py:2",
    ] {
        let partial = repo.run(&[ASK, &["--focus", focus]].concat(), &[]);
        partial.expect("partial", 5);
        assert_eq!(partial.receipt()["usage"]["decisions"], 0);
        assert!(observations(&partial).is_empty());
    }
}

#[test]
fn continuation_issues_a_focus_for_the_restored_version() {
    let repo = Repo::new();
    let parent = repo.run(
        &[FIX, &["--max-edits", "1"]].concat(),
        &[inspect(SOURCE), change("r0", "s1", "Grey", "Blue")],
    );
    parent.expect("failed", 1);
    let resume = [
        FIX,
        &[
            "--from",
            parent.task(),
            "--focus",
            "src/view.ts:1",
            "--max-decisions",
            "1",
        ],
    ]
    .concat();
    let child = repo.run(&resume, &[change("r1", "s1", "Blue", "Gray")]);
    child.expect("verified", 0);
    let first = observations(&child)[0];
    assert_eq!(first["base"], "r1");
    assert_eq!(child.receipt()["parent"]["revision"], parent.revision());
    let trace = repo.run(&["explain", child.task()], &[]);
    trace.expect("verified", 0);
    let focus = trace
        .events
        .iter()
        .find(|e| e["operation"] == "timing" && e["data"]["operation"] == "focus")
        .unwrap();
    assert_eq!(focus["data"]["revision"], parent.revision());
    assert!(first["text"].as_str().unwrap().contains("Blue"));
    assert_eq!(child.receipt()["usage"]["checks"], 3);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn impossible_starting_lines_stop_before_the_first_guest_attempt() {
    let repo = Repo::new();
    repo.write(
        "cases.json",
        json!({"kind":"function","entry":SOURCE,"function":"label",
        "cases":[
            {"name":"new","args":[1],"before":"Grey","after":"Gray"},
            {"name":"keep","args":[2],"before":"Blue","after":"Blue"}
        ]})
        .to_string(),
    );
    let blocked = repo.run(
        &[FIX, &["--focus", "src/view.ts:1,src/view.ts:3"]].concat(),
        &[],
    );
    blocked.expect("partial", 5);
    assert!(observations(&blocked).is_empty());
    for key in ["guest_attempts", "checks", "decisions", "edits"] {
        assert_eq!(blocked.receipt()["usage"][key], 0);
    }
    assert!(blocked.events.iter().all(|e| e["operation"] != "baseline"));
}

#[test]
fn opening_files_match_individual_views_and_allow_one_decision_repairs() {
    let repo = Repo::new();
    let first = "# π\r\n".repeat(100);
    repo.write(OTHER, format!("{first}outside the preview\n"));
    let args = [
        FIX,
        &[
            "--focus",
            "src/sibling.py,src/view.ts",
            "--max-decisions",
            "1",
        ],
    ]
    .concat();
    let edit = change("r0", "s2", "Grey", "Gray");
    let fast = repo.run(&args, std::slice::from_ref(&edit));
    let serial = repo.run(FIX, &[inspect(OTHER), inspect(SOURCE), edit]);
    fast.expect("verified", 0);
    serial.expect("verified", 0);
    let views = observations(&fast)[0]["ranges"].as_array().unwrap();
    assert_eq!(views.len(), 2);
    assert_eq!(views[0]["text"], first);
    assert_eq!(views[1]["text"], SRC);
    for (view, ordinary) in views.iter().zip(observations(&serial)) {
        assert_eq!(view, ordinary);
    }
    assert_eq!(
        fast.events[0]["focus"],
        json!({
            "paths":[OTHER,SOURCE], "start":1, "lines":100, "max_bytes":12288
        })
    );
    assert_eq!(fast.receipt()["usage"]["decisions"], 1);
    assert_eq!(serial.receipt()["usage"]["decisions"], 3);
    for key in [
        "base",
        "candidate",
        "patch_digest",
        "contract",
        "before",
        "after",
    ] {
        assert_eq!(fast.receipt()[key], serial.receipt()[key], "{key}");
    }
    assert_eq!(repo.source(), SRC);
    repo.run(&["review", fast.task()], &[])
        .expect("verified", 0);
    repo.write(OTHER, format!("{first}changed past line 100\n"));
    repo.run(&["review", fast.task()], &[]).expect("stale", 5);
}

#[test]
fn opening_files_require_full_authority_and_fit_before_any_span_is_issued() {
    let repo = Repo::new();
    let paths = "src/view.ts,src/sibling.py";
    let args = [ASK, &["--focus", paths]].concat();
    repo.write(OTHER, "x".repeat(12 * 1024 - SRC.len()));
    let exact = repo.run(&args, &[finish()]);
    exact.expect("answered", 0);
    let spans = &observations(&exact)[0]["ranges"];
    assert_eq!(spans[0]["editable"], false);
    assert_eq!(spans[1]["editable"], false);
    assert_eq!(spans[1]["text"].as_str().unwrap().len(), 12288 - SRC.len());
    for long in [
        "x".repeat(12289 - SRC.len()),
        format!("start\n{}", "x".repeat(12288)),
    ] {
        repo.write(OTHER, long);
        let denied = repo.run(&args, &[]);
        denied.expect("partial", 5);
        assert_eq!(denied.receipt()["usage"]["decisions"], 0);
        assert!(observations(&denied).is_empty());
    }
    repo.write(OTHER, "");
    let empty = repo.run(&args, &[finish()]);
    empty.expect("answered", 0);
    assert_eq!(observations(&empty)[0]["ranges"][1]["text"], "");
    for bad in [
        "src/view.ts,src/view.ts",
        "src/view.ts,other.py",
        "src/view.ts,../src/view.ts",
        "src/view.ts,src/sibling.py:1",
        "src/view.ts,",
        ",src/view.ts",
    ] {
        let denied = repo.run(&[ASK, &["--focus", bad]].concat(), &[]);
        denied.expect("blocked", 2);
        assert!(observations(&denied).is_empty());
        assert!(denied.last()["receipt"].is_null());
    }
    let mut list = vec![SOURCE.to_owned()];
    for n in 1..=8 {
        let path = format!("src/part{n}.py");
        repo.write(&path, format!("part = {n}\n"));
        list.push(path);
    }
    let eight = repo.run(
        &[ASK, &["--focus", &list[..8].join(",")]].concat(),
        &[finish()],
    );
    eight.expect("answered", 0);
    assert_eq!(observations(&eight)[0]["ranges"][7]["span"], "s8");
    let nine = repo.run(&[ASK, &["--focus", &list.join(",")]].concat(), &[]);
    nine.expect("blocked", 2);
    assert!(observations(&nine).is_empty());
}
