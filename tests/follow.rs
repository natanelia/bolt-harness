//! Transferring citations is a fresh lookup with no ambient project access.
mod common;

use common::*;
use serde_json::{Value, json};
use std::fs;

fn read(path: &str, start: usize, end: usize) -> Value {
    json!({"op":"inspect","path":path,"start":start,"end":end})
}
fn cite(handles: &[&str]) -> Value {
    json!({"op":"finish","answer":"Earlier answer unique to this turn.","refs":handles})
}
fn observe(run: &Run) -> Vec<&Value> {
    run.events
        .iter()
        .filter(|e| e["op"] == "inspect")
        .map(|e| &e["result"])
        .collect()
}
fn reject(run: Run, status: &str, code: i32) {
    run.expect(status, code);
    assert!(!run.events.iter().any(|e| matches!(
        e["event"].as_str(),
        Some("plan" | "decision_required" | "observation" | "evidence")
    )));
    assert!(!run.text.contains("Earlier answer"));
}

#[test]
fn investigation_to_repair_reissues_only_the_cited_line_with_new_rights() {
    let repo = Repo::new();
    repo.write("src/other.ts", "earlier data outside this task\n");
    let ask = repo.run(
        ASK,
        &[
            inspect("src/other.ts"),
            read("src/view.ts", 1, 1),
            cite(&["s2"]),
        ],
    );
    ask.expect("answered", 0);
    assert_eq!(observe(&ask)[1]["editable"], false);
    fs::remove_file(repo.work.join("src/other.ts")).unwrap();
    let run = repo.run(
        &[
            "fix",
            "Change the label",
            "--file",
            "src/view.ts",
            "--contract",
            "cases.json",
            "--provider",
            "session",
            "--follow",
            ask.task(),
            "--max-decisions",
            "1",
        ],
        &[change("r0", "s1", "Grey", "Gray")],
    );
    run.expect("verified", 0);
    let excerpts = observe(&run);
    assert_eq!(excerpts.len(), 1);
    assert_eq!(excerpts[0]["editable"], true);
    assert_eq!(excerpts[0]["span"], "s1");
    assert_eq!(excerpts[0]["text"], "export const label = \"Grey\";\n");
    assert!(!run.text.contains("Earlier answer"));
    assert!(!run.text.contains("other.ts"));
    assert!(!run.text.contains("Where is the colour"));
    assert_eq!(run.receipt()["usage"]["decisions"], 1);
    assert_eq!(run.receipt()["usage"]["checks"], 2);
    assert_eq!(repo.source(), SRC);
    let selection = &run.receipt()["follow"];
    assert_eq!(selection["task"], ask.task());
    assert_eq!(selection["revision"], ask.receipt()["base"]);
    assert_eq!(selection["ranges"][0]["end"], 1);
    assert!(
        run.events
            .iter()
            .any(|e| e["event"] == "plan" && e["follow"] == *selection)
    );
    // A new repair receipt is self-contained even if the prior answer expires.
    fs::remove_file(repo.state.join(format!("{}.bolt", ask.task()))).unwrap();
    repo.run(&["review", run.task()], &[]).expect("verified", 0);
    reject(
        repo.run(&[ASK, &["--follow", run.task()]].concat(), &[]),
        "blocked",
        2,
    );
}

#[test]
fn all_citations_are_required_and_ordered_even_across_another_ask() {
    let repo = Repo::new();
    repo.write("src/name.ts", "// comment\r\nconst café = 2;\r\nlast");
    let ask = repo.run(
        ASK,
        &[
            read("src/name.ts", 2, 3),
            read("src/view.ts", 2, 2),
            cite(&["s2", "s1"]),
        ],
    );
    ask.expect("answered", 0);
    let limited = [
        "ask",
        "Read it",
        "--provider",
        "session",
        "--read",
        "src/view.ts",
        "--follow",
        ask.task(),
    ];
    reject(repo.run(&limited, &[]), "blocked", 2);
    let second = repo.run(&[ASK, &["--follow", ask.task()]].concat(), &[finish()]);
    second.expect("answered", 0);
    let excerpts = observe(&second);
    assert_eq!(excerpts.len(), 2);
    assert_eq!(excerpts[0]["text"], "export const saved = 42;\n");
    assert_eq!(excerpts[0]["start"], 2);
    assert_eq!(excerpts[0]["editable"], false);
    assert_eq!(excerpts[1]["text"], "const café = 2;\r\nlast");
    assert_eq!(excerpts[1]["end"], 3);
    assert_eq!(second.receipt()["usage"]["decisions"], 1);
    repo.write("src/name.ts", "unrelated replacement");
    let mut next = limited;
    next[7] = second.task();
    let third = repo.run(&next, &[finish()]);
    third.expect("answered", 0);
    assert_eq!(observe(&third).len(), 1);
}

#[test]
fn identical_replacement_or_edits_outside_the_cited_region_invalidate_the_file() {
    let repo = Repo::new();
    let ask = repo.run(ASK, &[read("src/view.ts", 1, 1), finish()]);
    ask.expect("answered", 0);
    let args = [FIX, &["--follow", ask.task()]].concat();
    repo.write("src/view.ts", SRC.replace("42", "43"));
    reject(repo.run(&args, &[]), "stale", 5);
    fs::rename(repo.work.join("src/view.ts"), repo.work.join("old.ts")).unwrap();
    repo.write("src/view.ts", SRC);
    reject(repo.run(&args, &[]), "stale", 5);
    let other = Repo::new();
    let mut command = repo.command();
    command.current_dir(other.work).args(args);
    reject(execute(command, &[]), "stale", 5);
}

#[test]
fn incompatible_or_too_large_selections_never_dispatch() {
    let repo = Repo::new();
    for (body, end) in [
        ("a\n".repeat(201), 201),
        (format!("{}\n", "x".repeat(31)).repeat(512), 512),
    ] {
        repo.write("src/view.ts", body);
        let ask = repo.run(ASK, &[read("src/view.ts", 1, end), finish()]);
        ask.expect("answered", 0);
        let args = [ASK, &["--follow", ask.task()]].concat();
        reject(repo.run(&args, &[]), "exhausted", 3);
        reject(
            repo.run(&[args.as_slice(), &["--no-history"]].concat(), &[]),
            "blocked",
            2,
        );
        for pair in [
            ["--focus", "src/view.ts"],
            ["--from", ask.task()],
            ["--fork", ask.task()],
        ] {
            reject(
                repo.run(&[args.as_slice(), &pair].concat(), &[]),
                "blocked",
                2,
            );
        }
    }
}

#[test]
fn one_missing_or_stale_citation_never_sends_the_remaining_excerpts() {
    let repo = Repo::new();
    repo.write("src/more.ts", "second excerpt\n");
    let ask = repo.run(
        ASK,
        &[
            inspect("src/view.ts"),
            inspect("src/more.ts"),
            cite(&["s1", "s2"]),
        ],
    );
    ask.expect("answered", 0);
    repo.write("src/more.ts", "changed second excerpt\n");
    reject(
        repo.run(&[ASK, &["--follow", ask.task()]].concat(), &[]),
        "stale",
        5,
    );
}

#[test]
fn duplicate_references_collapse_but_a_fifth_distinct_range_is_never_omitted() {
    let repo = Repo::new();
    let path = "src/view.ts";
    repo.write(path, "1\n2\n3\n4\n5\n");
    let mut actions: Vec<_> = (1..=5).map(|line| read(path, line, line)).collect();
    actions.push(cite(&["s4", "s1", "s2", "s4", "s3"]));
    let ask = repo.run(ASK, &actions);
    ask.expect("answered", 0);
    let accept = repo.run(&[ASK, &["--follow", ask.task()]].concat(), &[finish()]);
    accept.expect("answered", 0);
    assert_eq!(
        observe(&accept)
            .iter()
            .map(|row| row["start"].as_u64().unwrap())
            .collect::<Vec<_>>(),
        vec![4, 1, 2, 3]
    );
    *actions.last_mut().unwrap() = cite(&["s1", "s2", "s3", "s4", "s5"]);
    let wide = repo.run(ASK, &actions);
    wide.expect("answered", 0);
    reject(
        repo.run(&[ASK, &["--follow", wide.task()]].concat(), &[]),
        "exhausted",
        3,
    );
}
