mod common;
use common::*;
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
