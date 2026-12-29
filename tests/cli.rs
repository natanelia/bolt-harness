//! Process tests never execute repository code or need a live Docker daemon.
use serde_json::Value;
use std::{fs, path::Path, process::Command};
use tempfile::{TempDir, tempdir};

// The portability lab runs these same assertions against the packaged CLI
// inside an isolated test machine. Only the trusted build can select its path.
const CLI: &str = match option_env!("BOLT_RELOCATED_TEST_CLI") {
    Some(path) => path,
    None => env!("CARGO_BIN_EXE_bh"),
};

fn run(home: &Path, args: &[&str], code: i32) -> Value {
    let out = Command::new(CLI)
        .current_dir(home)
        .args(["--state", "receipts", "--json"])
        .args(args)
        .output()
        .unwrap();
    let raw = String::from_utf8(out.stdout).unwrap();
    assert_eq!(
        out.status.code(),
        Some(code),
        "args={args:?} output={raw}, error={}",
        String::from_utf8_lossy(&out.stderr)
    );
    let lines: Vec<Value> = raw
        .lines()
        .map(|line| serde_json::from_str(line).unwrap())
        .collect();
    assert!(!lines.is_empty());
    for (i, item) in lines.iter().enumerate() {
        assert_eq!(item["seq"], i + 1);
        assert_eq!(item["schema"], "bolt.event/1");
        assert_eq!(item["event"] == "terminal", i == lines.len() - 1);
    }
    let terminal = lines.last().unwrap();
    assert_eq!(terminal["exit"], code);
    terminal.clone()
}

fn fixture() -> TempDir {
    let home = tempdir().unwrap();
    run(home.path(), &["fixture", "--out", "work"], 0);
    home
}

#[test]
fn doctor_is_local_and_cli_errors_are_framed() {
    let home = tempdir().unwrap();
    let d = run(home.path(), &["doctor"], 0);
    assert_eq!(d["result"]["network_probe"], false);
    assert!(fs::read_dir(home.path()).unwrap().next().is_none());
    run(home.path(), &["unknown-command"], 2);
    run(home.path(), &["check", "--contract", "unknown"], 2);
    run(home.path(), &["apply", "task"], 2);
    run(home.path(), &["demo", "--max-spend", "1.00"], 2);
    assert!(!home.path().join("receipts").exists());
}
#[test]
fn fixture_is_create_only_and_dirty_work_stays_put() {
    let home = fixture();
    let dir = home.path().join("work");
    fs::write(dir.join("note.txt"), b"untouched").unwrap();
    fs::create_dir(dir.join(".git")).unwrap();
    fs::write(dir.join(".git/index"), b"private staged changes").unwrap();
    let original = fs::read(dir.join("graph.py")).unwrap();
    run(home.path(), &["fixture", "--out", "work"], 2);
    let v = run(home.path(), &["fix", "--base", "work", "--timeout", "0"], 3);
    assert_eq!(v["status"], "exhausted");
    assert_eq!(v["receipt"]["usage"]["guest_attempts"], 0);
    assert_eq!(v["receipt"]["usage"]["model_calls"], 0);
    assert!(v["receipt"]["host_changes"].as_array().unwrap().is_empty());
    assert_eq!(fs::read(dir.join("graph.py")).unwrap(), original);
    assert_eq!(fs::read(dir.join("note.txt")).unwrap(), b"untouched");
    assert_eq!(
        fs::read(dir.join(".git/index")).unwrap(),
        b"private staged changes"
    );
    let id = v["task"].as_str().unwrap();
    let r = run(home.path(), &["review", id], 3);
    assert_eq!(r["receipt"], v["receipt"]);
    run(home.path(), &["export", id, "--out", "out"], 3);
    assert!(!home.path().join("out").exists());
}
#[test]
fn changed_test_denied_before_guest_and_never_persisted() {
    let home = fixture();
    let path = home.path().join("work/correct.patch");
    let mut patch = fs::read_to_string(&path).unwrap();
    patch.push_str("--- a/test.py\n+++ b/test.py\n@@ -1 +1 @@\n-assert correct\n+assert True # PRIVATE_SENTINEL\n");
    fs::write(&path, patch).unwrap();
    let result = run(
        home.path(),
        &[
            "check",
            "--base",
            "work",
            "--patch",
            "work/correct.patch",
            "--contract",
            "stale-link",
        ],
        2,
    );
    assert_eq!(result["receipt"]["usage"]["guest_attempts"], 0);
    assert_eq!(result["receipt"]["candidate"], Value::Null);
    assert!(!result.to_string().contains("PRIVATE_SENTINEL"));
    for file in fs::read_dir(home.path().join("receipts")).unwrap() {
        let bytes = fs::read(file.unwrap().path()).unwrap();
        assert!(!String::from_utf8_lossy(&bytes).contains("PRIVATE_SENTINEL"));
    }
}
#[test]
fn stale_patch_and_missing_base_never_run() {
    let home = fixture();
    let path = home.path().join("work/correct.patch");
    let patch = fs::read_to_string(&path).unwrap().replace("-1,2", "-10,2");
    fs::write(&path, patch).unwrap();
    let status = run(
        home.path(),
        &["check", "--base", "work", "--patch", "work/correct.patch"],
        5,
    );
    assert_eq!(status["status"], "stale");
    assert_eq!(status["receipt"]["usage"]["guest_attempts"], 0);
    fs::rename(
        home.path().join("work/graph.py"),
        home.path().join("work/other.py"),
    )
    .unwrap();
    let none = run(home.path(), &["fix", "--base", "work"], 5);
    assert_eq!(none["status"], "partial");
}
#[test]
fn journal_tail_and_damage_never_replay() {
    let home = fixture();
    let v = run(home.path(), &["fix", "--base", "work", "--timeout", "0"], 3);
    let task = v["task"].as_str().unwrap();
    let path = home.path().join(format!("receipts/{task}.bolt"));
    let bytes = fs::read(&path).unwrap();
    for n in [0, 8, 50, bytes.len() - 1] {
        fs::write(&path, &bytes[..n]).unwrap();
        run(home.path(), &["review", task], 6);
    }
    let mut corrupt = bytes.clone();
    corrupt[60] ^= 8;
    fs::write(&path, &corrupt).unwrap();
    run(home.path(), &["explain", task], 6);
    run(home.path(), &["review", "../escape"], 2);
    assert_eq!(fs::read(&path).unwrap(), corrupt);
}
#[test]
fn inspect_is_bounded_escaped_and_non_executing() {
    let home = fixture();
    let path = home.path().join("work/g.py");
    fs::write(
        &path,
        "open('side-effect', 'w')\nkey = '\u{1b}[31m\u{202e}'\n",
    )
    .unwrap();
    let find = || {
        run(
            home.path(),
            &["ask", "--base", "work", "--path", "g.py", "--query", "key"],
            0,
        )
    };
    let v = find();
    let hit = &v["result"]["hits"][0];
    assert_eq!(hit["line"], 2);
    assert!(
        !hit["preview"]
            .as_str()
            .unwrap()
            .contains(['\u{1b}', '\u{202e}'])
    );
    assert!(!home.path().join("side-effect").exists());
    assert!(!home.path().join("work/side-effect").exists());
    fs::write(&path, "key = 1\npassword = 'MUST_REMAIN_LOCAL'\n").unwrap();
    assert_eq!(find()["result"]["hits"][0]["preview"], "[preview withheld]");
    fs::write(&path, "key\n".repeat(80)).unwrap();
    let hits = find();
    assert_eq!(hits["result"]["truncated"], true);
    assert_eq!(hits["result"]["hits"].as_array().unwrap().len(), 40);
    fs::write(&path, vec![b'x'; 512 * 1024 + 1]).unwrap();
    run(
        home.path(),
        &["ask", "--base", "work", "--path", "g.py", "--query", "x"],
        3,
    );
    for file in [
        "/etc/passwd",
        "../other.py",
        ".env",
        ".git/config",
        "C:alternate.py",
        "CON.py",
    ] {
        run(
            home.path(),
            &["ask", "--base", "work", "--path", file, "--query", "key"],
            2,
        );
    }
    assert!(!home.path().join("receipts").exists());
}
#[test]
fn nested_repositories_and_hardlinks_rejected() {
    let home = fixture();
    let dir = home.path().join("work/nested");
    fs::create_dir(&dir).unwrap();
    fs::write(dir.join(".git"), "gitdir: elsewhere").unwrap();
    fs::write(dir.join("g.py"), "ok").unwrap();
    run(
        home.path(),
        &[
            "ask",
            "--base",
            "work",
            "--path",
            "nested/g.py",
            "--query",
            "ok",
        ],
        2,
    );
    fs::hard_link(home.path().join("work/graph.py"), dir.join("dup.py")).unwrap();
    run(home.path(), &["fix", "--base", "work", "--timeout", "0"], 2);
}
#[cfg(unix)]
#[test]
fn directory_links_unsafe_permissions_and_fifos_rejected() {
    use std::os::unix::fs::{PermissionsExt, symlink};
    let home = fixture();
    symlink(home.path().join("work"), home.path().join("other")).unwrap();
    run(
        home.path(),
        &["fix", "--base", "other", "--timeout", "0"],
        2,
    );
    symlink(
        home.path().join("work/graph.py"),
        home.path().join("work/alias.py"),
    )
    .unwrap();
    run(
        home.path(),
        &[
            "ask", "--base", "work", "--path", "alias.py", "--query", "return",
        ],
        2,
    );
    let fifo = home.path().join("work/pipe.py");
    assert!(
        Command::new("mkfifo")
            .arg(&fifo)
            .status()
            .unwrap()
            .success()
    );
    run(
        home.path(),
        &[
            "ask", "--base", "work", "--path", "pipe.py", "--query", "ignore",
        ],
        2,
    );
    fs::create_dir(home.path().join("receipts")).unwrap();
    fs::set_permissions(
        home.path().join("receipts"),
        fs::Permissions::from_mode(0o755),
    )
    .unwrap();
    run(home.path(), &["fix", "--base", "work", "--timeout", "0"], 2);
}

#[test]
fn requested_state_cannot_appear_inside_the_base() {
    let home = fixture();
    let result = Command::new(CLI)
        .current_dir(home.path())
        .args([
            "--state",
            "work/private",
            "--json",
            "fix",
            "--base",
            "work",
            "--timeout",
            "0",
        ])
        .output()
        .unwrap();
    assert_eq!(result.status.code(), Some(2));
    assert!(!home.path().join("work/private").exists());
}

#[test]
fn batched_literals_equal_independent_searches_with_separate_limits() {
    let home = fixture();
    fs::write(
        home.path().join("work/input.py"),
        "banana\nananas\nλananaλ\n",
    )
    .unwrap();
    let terms = ["ana", "na", "an", "λ", "ana", "absent"];
    let mut args = vec![
        "ask", "--base", "work", "--path", "input.py", "--limit", "2",
    ];
    for term in terms {
        args.extend(["--query", term]);
    }
    let v = run(home.path(), &args, 0);
    let batches = v["result"]["results"].as_array().unwrap();
    assert_eq!(batches.len(), terms.len());
    for (i, term) in terms.iter().enumerate() {
        let result = run(
            home.path(),
            &[
                "ask", "--base", "work", "--path", "input.py", "--query", term, "--limit", "2",
            ],
            0,
        );
        for key in ["matches", "hits", "truncated"] {
            assert_eq!(batches[i][key], result["result"][key], "{term} {key}");
        }
    }
    assert_eq!(batches[0]["matches"], 3);
    assert_eq!(batches[3]["hits"][0]["offset"], 14);
    assert_eq!(batches[3]["hits"][0]["end"], 16);
    assert_eq!(batches[5]["matches"], 0);
}

#[test]
fn memory_admission_is_independent_of_dollar_budget() {
    let home = fixture();
    let expected = if cfg!(all(target_os = "linux", target_arch = "x86_64"))
        && !std::fs::read_to_string("/proc/sys/kernel/osrelease")
            .unwrap_or_default()
            .to_lowercase()
            .contains("microsoft")
    {
        3
    } else {
        2
    };
    let v = run(
        home.path(),
        &[
            "fix",
            "--base",
            "work",
            "--memory-mib",
            "32",
            "--max-spend",
            "0",
            "--bare",
        ],
        expected,
    );
    assert_eq!(v["receipt"]["usage"]["guest_attempts"], 0);
    assert_eq!(v["receipt"]["usage"]["amount_microusd"], 0);
}

#[test]
fn static_preview_is_portable_and_never_verifies_or_persists() {
    let home = tempdir().unwrap();
    for lang in ["python", "javascript", "typescript"] {
        for (example, disagree, outcome) in [
            ("correct", 0, vec!["AC"]),
            ("clear-all", 1, vec![]),
            ("both-removed", 1, vec!["AC"]),
        ] {
            let frame = run(
                home.path(),
                &["preview", "--language", lang, "--example", example],
                0,
            );
            let r = &frame["result"];
            assert_eq!(frame["status"], "answered");
            assert!(frame.get("receipt").is_none() && frame.get("task").is_none());
            assert_eq!(r["schema"], "bolt.preview/1");
            assert_eq!(r["checks_run"], 0);
            assert_eq!(r["model_calls"], 0);
            assert_eq!(r["verification"], "not_run");
            assert_eq!(r["disagreements"], disagree);
            assert_eq!(r["after_removing_b"], serde_json::json!(outcome));
            assert!(r["host_changes"].as_array().unwrap().is_empty());
            assert_eq!(r["rows"].as_array().unwrap().len(), 4);
            assert_eq!(
                r["rows"][3]["predicted"],
                if example == "both-removed" {
                    "keep"
                } else {
                    "remove"
                }
            );
        }
    }
    run(
        home.path(),
        &["preview", "--example", "correct", "--patch", "p.patch"],
        2,
    );
    run(home.path(), &["preview", "--timeout", "0"], 3);
    run(home.path(), &["preview", "--memory-mib", "1"], 3);
    assert!(fs::read_dir(home.path()).unwrap().next().is_none());
}

#[test]
fn preview_id_guards_checker_before_dispatch() {
    let home = fixture();
    let base = home.path().join("work/graph.py");
    let old = fs::read(&base).unwrap();
    let reviewed = run(
        home.path(),
        &["preview", "--base", "work", "--patch", "work/correct.patch"],
        0,
    );
    let id = reviewed["result"]["candidate"]["revision"]
        .as_str()
        .unwrap();
    assert_eq!(id.len(), 64);
    assert_eq!(
        reviewed["result"]["patch"],
        fs::read_to_string(home.path().join("work/correct.patch")).unwrap()
    );
    assert!(!home.path().join("receipts").exists());
    let cmd = |patch: &str, hash: &str, timeout: &str, exit: i32| {
        run(
            home.path(),
            &[
                "check",
                "--base",
                "work",
                "--patch",
                patch,
                "--expected-revision",
                hash,
                "--timeout",
                timeout,
                "--memory-mib",
                "128",
            ],
            exit,
        )
    };
    let changed = cmd("work/both-removed.patch", id, "10", 5);
    assert_eq!(changed["receipt"]["usage"]["guest_attempts"], 0);
    assert_eq!(changed["status"], "stale");
    assert!(
        !changed["receipt"]["trace"]["spans"]
            .as_array()
            .unwrap()
            .iter()
            .any(|s| s["operation"] == "isolation")
    );
    let allowed = cmd("work/correct.patch", id, "0", 3);
    assert_eq!(allowed["receipt"]["usage"]["guest_attempts"], 0);
    assert_eq!(allowed["status"], "exhausted");
    cmd("work/correct.patch", &id[..12], "0", 2);
    assert_eq!(old, fs::read(base).unwrap());
}

#[test]
fn preview_preserves_line_endings_and_rejects_unapproved_diffs() {
    let home = fixture();
    let base = home.path().join("work/graph.py");
    let crlf = fs::read_to_string(&base).unwrap().replace('\n', "\r\n");
    fs::write(&base, &crlf).unwrap();
    let sample = run(home.path(), &["preview", "--base", "work"], 0);
    let diff = sample["result"]["patch"].as_str().unwrap();
    assert!(diff.contains("\r\n"));
    assert_eq!(sample["result"]["line_endings"], "CRLF");
    let path = home.path().join("change.patch");
    fs::write(&path, diff).unwrap();
    let show = |p: &str, code: i32| {
        run(
            home.path(),
            &["preview", "--base", "work", "--patch", p],
            code,
        )
    };
    let checked = show("change.patch", 0);
    assert_eq!(
        checked["result"]["candidate"],
        sample["result"]["candidate"]
    );
    show("work/correct.patch", 5);
    fs::write(&path, diff.replace("dst not in gone", "unapproved()")).unwrap();
    show("change.patch", 2);
    fs::write(
        &path,
        format!("{diff}--- a/test.py\n+++ b/test.py\n@@ -1 +1 @@\n-x\n+y\n"),
    )
    .unwrap();
    show("change.patch", 2);
    assert_eq!(crlf, fs::read_to_string(base).unwrap());
    assert!(!home.path().join("receipts").exists());
}

#[cfg(unix)]
#[test]
fn state_directory_aliases_cannot_enter_the_working_tree() {
    use std::os::unix::fs::symlink;
    let home = fixture();
    let project = home.path().join("work");
    fs::create_dir(project.join("nested")).unwrap();
    symlink(&project, home.path().join("alias")).unwrap();
    for dest in ["alias/nested/inside", "work/nested/new/more/state"] {
        let output = Command::new(CLI)
            .current_dir(home.path())
            .args([
                "--state",
                dest,
                "--json",
                "fix",
                "--base",
                "work",
                "--timeout",
                "0",
            ])
            .output()
            .unwrap();
        assert_eq!(output.status.code(), Some(2));
    }
    assert!(
        fs::read_dir(project.join("nested"))
            .unwrap()
            .next()
            .is_none()
    );
}
