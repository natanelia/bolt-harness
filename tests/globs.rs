mod common;
use common::*;
use serde_json::{Value, json};

fn scan(repo: &Repo, patterns: &[&str]) -> Value {
    let mut args = vec!["search", "Grey", "unselected", "--context", "src"];
    for pattern in patterns {
        args.extend(["--glob", pattern]);
    }
    let r = repo.run(&args, &[]);
    r.expect("answered", 0);
    r.events.last().unwrap()["result"].clone()
}

#[test]
fn one_selection_among_thousands_reconciles_search_repair_and_review() {
    let repo = Repo::new();
    for dir in 0..140 {
        for file in 0..15 {
            repo.write(&format!("src/f{dir}/other{file}.ts"), "unselected\n");
        }
    }
    repo.write("src/unreadable.py", [0xff; 4]);
    repo.write("src/huge.ts", vec![b'x'; 192 * 1024]);
    repo.write("src/sub/nav.py", "status = 'ready'\n");
    let scope = scan(&repo, &["view.ts", "src/**/na?.py"]);
    assert_eq!(scope["files"], 2);
    assert_eq!(scope["omitted"], 2102);
    assert_eq!(scope["results"][0]["matches"], 1);
    assert_eq!(scope["results"][1]["matches"], 0);
    assert_eq!(scope["globs"], json!(["src/**/na?.py", "view.ts"]));
    let id = scope["revision"].as_str().unwrap();
    assert_eq!(id, scan(&repo, &["src/**/na?.py", "view.ts"])["revision"]);
    let arg = format!("src={id}");
    let options = [
        "--glob",
        "src/**/na?.py",
        "--glob",
        "view.ts",
        "--expect-tree",
        &arg,
    ];
    let repair = repo.run(
        &[FIX, &options].concat(),
        &[
            json!({"op":"inspect","queries":["Grey","ready"],"include_line":true}),
            change("r0", "s1", "Grey", "Gray"),
        ],
    );
    repair.expect("verified", 0);
    assert_eq!(repair.receipt()["scope"].as_array().unwrap().len(), 2);
    assert_eq!(repair.receipt()["matched_scans"][0]["revision"], id);
    assert_eq!(repair.receipt()["inventory"]["globs"], scope["globs"]);
    // Unselected source bodies are not dependencies. A new matching
    // caller is a membership change even though no selected bytes changed.
    repo.write("src/f1/other2.ts", "unselected changed\n");
    repo.run(&["review", repair.task()], &[])
        .expect("verified", 0);
    repo.write("src/f2/nab.py", "status = 'new'\n");
    repo.run(&["review", repair.task()], &[]).expect("stale", 5);
    repo.run(&[FIX, &options].concat(), &[]).expect("stale", 5);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn a_changed_filter_cannot_inherit_a_reviewed_scan_even_on_identical_files() {
    let repo = Repo::new();
    let first = scan(&repo, &["*.ts"]);
    for patterns in [&["v*"][..], &["src/view.ts"], &[]] {
        let second = scan(&repo, patterns);
        assert_eq!(first["files"], second["files"]);
        assert_ne!(first["revision"], second["revision"]);
    }
    let id = format!("src={}", first["revision"].as_str().unwrap());
    let stale = repo.run(
        &[FIX, &["--glob", "v*", "--expect-tree", &id]].concat(),
        &[],
    );
    stale.expect("stale", 5);
    assert!(
        !stale
            .events
            .iter()
            .any(|row| row["event"] == "decision_required")
    );
    assert!(!repo.state.exists());
}

#[test]
fn filters_cannot_grant_files_unprotect_tests_or_skip_explicit_inputs() {
    let repo = Repo::new();
    repo.write("src/hidden.ts", "const detail='unselected';\n");
    repo.write("src/spec.test.ts", "assert(true);\n");
    let small = [FIX, &["--glob", "view.ts"]].concat();
    let denied = repo.run(&small, &[inspect("src/hidden.ts")]);
    denied.expect("blocked", 2);
    assert!(!denied.text.contains("unselected"));
    let request = [small.as_slice(), &["--read", "src/hidden.ts"]].concat();
    repo.run(
        &request,
        &[
            inspect("src/hidden.ts"),
            change("r0", "s1", "detail", "leak"),
        ],
    )
    .expect("blocked", 2);
    repo.run(
        &[FIX, &["--glob", "*.ts"]].concat(),
        &[
            inspect("src/spec.test.ts"),
            change("r0", "s1", "true", "false"),
        ],
    )
    .expect("blocked", 2);
    let weak = [
        "fix",
        "No upgrade",
        "--provider",
        "session",
        "--context",
        "src",
        "--glob",
        "view.ts",
        "--file",
        "src/hidden.ts",
    ];
    repo.run(&weak, &[]).expect("blocked", 2);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn filters_do_not_raise_the_active_byte_or_file_limit() {
    let repo = Repo::new();
    for i in 0..65 {
        repo.write(&format!("src/code-{i}.py"), "x=1\n");
    }
    repo.run(&[ASK, &["--glob", "*.py"]].concat(), &[])
        .expect("exhausted", 3);
    repo.write("src/huge.ts", vec![b'a'; 129 * 1024]);
    let run = repo.run(&[ASK, &["--glob", "huge.ts"]].concat(), &[]);
    assert_ne!(run.events.last().unwrap()["exit"], 0);
    assert!(!run.events.iter().any(|r| r["event"] == "decision_required"));
    assert!(!repo.state.exists());
}

#[test]
fn validate_the_whole_filter_set_before_opening_any_task() {
    let repo = Repo::new();
    for invalid in [
        "src/**.ts",
        "../*.ts",
        "!src/*",
        "*.ts\nx",
        "[ab]",
        "/src/view.ts",
        "**/.env",
    ] {
        repo.run(&[FIX, &["--glob", invalid]].concat(), &[])
            .expect("blocked", 2);
        repo.run(
            &["search", "Grey", "--context", "src", "--glob", invalid],
            &[],
        )
        .expect("blocked", 2);
    }
    repo.run(&[FIX, &["--glob", "*.ts", "--glob", "*.ts"]].concat(), &[])
        .expect("blocked", 2);
    repo.run(
        &[
            "ask",
            "Locate",
            "--provider",
            "session",
            "--read",
            "src/view.ts",
            "--glob",
            "other*",
        ],
        &[],
    )
    .expect("blocked", 2);
    assert!(!repo.state.exists());
}

#[test]
fn glob_does_not_suppress_directory_boundary_checks() {
    let repo = Repo::new();
    repo.write("src/sub/.git/config", "unselected");
    repo.run(&[ASK, &["--glob", "view.ts"]].concat(), &[])
        .expect("blocked", 2);
    repo.run(
        &["search", "Grey", "--context", "src", "--glob", "view.ts"],
        &[],
    )
    .expect("blocked", 2);
    assert!(!repo.state.exists());
}
