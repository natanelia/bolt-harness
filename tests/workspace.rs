mod common;
use common::*;
use serde_json::json;
use std::fs;

#[test]
fn directory_changes_invalidate_absence_claims_before_the_next_action() {
    let repo = Repo::new();
    let mut c = repo.duplex(ASK);
    c.wait_for("decision_required");
    c.send(json!({"op":"inspect","path":"","query":"nothing here"}));
    c.wait_for("decision_required");
    repo.write("src/added.ts", "// nothing here");
    c.send(inspect("src/view.ts"));
    let event = c.wait_for("terminal");
    assert_eq!(event["status"], "stale", "{event}");
    assert_eq!(event["receipt"]["usage"]["edits"], 0);
    assert_eq!(c.close(), 5);
}

#[test]
fn directory_contents_and_modes_are_rechecked_during_review_and_export() {
    let repo = Repo::new();
    let r = repo.fix();
    r.expect("verified", 0);
    repo.write("src/extra.ts", "// new edition\n");
    repo.run(&["review", r.task()], &[]).expect("stale", 5);
    let dest = repo.outside("stale");
    repo.run(&["export", r.task(), "--out", dest.to_str().unwrap()], &[])
        .expect("stale", 5);
    assert!(!dest.exists());
    let fresh = repo.fix();
    fresh.expect("verified", 0);
    repo.write("src/view.ts", "developer changed this file");
    repo.run(&["review", fresh.task()], &[]).expect("stale", 5);
    assert_eq!(repo.source(), "developer changed this file");
}

#[test]
fn tests_and_read_only_overrides_are_never_edit_targets() {
    let repo = Repo::new();
    repo.write("src/view.test.ts", "assert(true)\n");
    repo.write("src/helper.ts", "unrelated\n");
    repo.write("src/.env", "PRIVATE");
    repo.write("src/node_modules/provider/x.ts", "forbidden\n");
    repo.write("src/data.json", "{\"info\":0}");
    for path in ["src/view.test.ts", "src/helper.ts"] {
        let run = repo.run(
            &[FIX, &["--read", "src/helper.ts"]].concat(),
            &[inspect(path), change("r0", "s1", "true", "false")],
        );
        run.expect("blocked", 2);
        let r = run.receipt();
        assert_eq!(r["usage"]["edits"], 0);
        assert_eq!(r["scope"].as_array().unwrap().len(), 3);
        assert_eq!(r["inventory"]["omitted"], 3);
        assert!(!run.text.contains("PRIVATE") && !run.text.contains("forbidden"));
    }
    repo.run(
        &[
            "fix",
            "edit",
            "--provider",
            "session",
            "--file",
            "src/view.test.ts",
        ],
        &[],
    )
    .expect("blocked", 2);
    let patch = repo.outside("bad.patch");
    fs::write(&patch,"--- a/src/view.test.ts\n+++ b/src/view.test.ts\n@@ -1 +1 @@\n-assert(true)\n+assert(false)\n").unwrap();
    repo.check(&patch, None).expect("blocked", 2);
}

#[test]
fn absence_bound_new_file_round_trips_without_a_host_write() {
    let repo = Repo::new();
    let target = "src/palette.ts";
    let cases = json!({"kind":"text","cases":[
        {"name":"new export","path":target,"literal":"const base =","before":0,"after":1},
        {"name":"previous export","path":"src/view.ts","literal":"saved = 42","before":1,"after":1}
    ]});
    repo.write("cases.json", cases.to_string());
    let r = repo.run(
        &[FIX, &["--create", target]].concat(),
        &[
            inspect(target),
            change("r0", "s1", "", "export const base = 12;\n"),
        ],
    );
    r.expect("verified", 0);
    assert!(!repo.work.join(target).exists());
    let dest = repo.outside("new");
    repo.run(&["export", r.task(), "--out", dest.to_str().unwrap()], &[])
        .expect("answered", 0);
    let patch = dest.join("change.patch");
    let diff = fs::read_to_string(&patch).unwrap();
    assert!(diff.starts_with("--- /dev/null\n+++ b/src/palette.ts\n"));
    repo.run(
        &[
            "check",
            "--scope",
            "src",
            "--create",
            target,
            "--contract",
            "cases.json",
            "--patch",
            patch.to_str().unwrap(),
            "--expected-revision",
            r.revision(),
        ],
        &[],
    )
    .expect("verified", 0);
    repo.write(target, "developer's new file");
    repo.run(&["review", r.task()], &[]).expect("stale", 5);
    repo.run(&[FIX, &["--create", target]].concat(), &[])
        .expect("blocked", 2);
    assert_eq!(
        fs::read_to_string(repo.work.join(target)).unwrap(),
        "developer's new file"
    );
}

#[test]
fn failed_or_replaced_preimages_do_not_allow_a_patch() {
    let repo = Repo::new();
    let patch = repo.outside("mismatch.patch");
    for (p, status, code) in [
        (
            "--- a/src/other.ts\n+++ b/src/other.ts\n@@ -1 +1 @@\n-Grey\n+Gray\n",
            "blocked",
            2,
        ),
        (
            "--- a/src/view.ts\n+++ b/src/view.ts\n@@ -1 +1 @@\n-different\n+Gray\n",
            "stale",
            5,
        ),
        (
            "--- a/src/view.ts\n+++ b/src/view.ts\n@@ -3 +3 @@\n-export const label = \"Grey\";\n+Gray\n",
            "stale",
            5,
        ),
        (
            "--- /dev/null\n+++ b/src/view.ts\n@@ -0,0 +1 @@\n+new\n",
            "blocked",
            2,
        ),
        (
            "diff --git a/src/view.ts b/src/view.ts\nold mode 100644\nnew mode 100755\n",
            "blocked",
            2,
        ),
        ("GIT binary patch\n", "blocked", 2),
    ] {
        fs::write(&patch, p).unwrap();
        let r = repo.check(&patch, None);
        r.expect(status, code);
        assert_eq!(r.receipt()["usage"]["checks"], 0);
        assert_eq!(r.receipt()["usage"]["edits"], 0);
    }
}

#[test]
fn contract_input_is_frozen_before_decisions() {
    let repo = Repo::new();
    let mut c = repo.duplex(FIX);
    c.wait_for("decision_required");
    c.send(inspect("src/view.ts"));
    c.wait_for("decision_required");
    repo.write("cases.json", "{}");
    c.send(change("r0", "s1", "Grey", "Gray"));
    let event = c.wait_for("terminal");
    assert_eq!(event["status"], "stale");
    assert_eq!(event["receipt"]["usage"]["edits"], 0);
    assert_eq!(c.close(), 5);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn crlf_utf8_missing_final_newline_and_ambiguous_edits() {
    let repo = Repo::new();
    let crlf = "// 蜂 🐝\r\nconst label = 'Grey';\r\nconst saved = 42;";
    repo.write("src/view.ts", crlf);
    let run = repo.run(
        FIX,
        &[
            inspect("src/view.ts"),
            change("r0", "s1", "Grey", "A\nGray"),
            change("r0", "s1", "Grey", "Gray"),
        ],
    );
    run.expect("verified", 0);
    assert_eq!(run.receipt()["usage"]["invalid_actions"], 1);
    let review = repo.run(&["review", run.task()], &[]);
    assert!(review.text.contains("No newline at end of file"));
    assert_eq!(repo.source(), crlf);
}

#[test]
fn unsafe_selections_fail_before_approval_or_egress() {
    let repo = Repo::new();
    for name in [
        ".env",
        "../outside.ts",
        "/etc/passwd",
        "src/../x.py",
        "src/nul.ts",
        "src/credentials.json",
        "src/key.pem",
        "src/.git/config",
        "src\\file.ts",
    ] {
        let result = repo.run(&["ask", "Q", "--provider", "session", "--file", name], &[]);
        result.expect("blocked", 2);
        assert_eq!(result.events.len(), 1);
    }
    for data in [
        "hello\0world",
        "Bearer fake-unusable-marker",
        "ABC\u{202e}txt",
        "github_pat_TEST_ONLY",
        "exit\u{1b}[31m",
    ] {
        repo.write("src/view.ts", data);
        let r = repo.run(ASK, &[]);
        r.expect("blocked", 2);
        assert!(!r.text.contains("fake-unusable-marker") && !r.text.contains("TEST_ONLY"));
    }
    repo.write("src/view.ts", "a".repeat(128 * 1024 + 1));
    repo.run(ASK, &[]).expect("exhausted", 3);
}

#[cfg(unix)]
#[test]
fn links_aliases_and_nested_repositories_are_denied() {
    use std::os::unix::fs::symlink;
    for kind in 0..6 {
        let repo = Repo::new();
        let dest = repo.work.join("src/alias.ts");
        match kind {
            0 => symlink(repo.work.join("src/view.ts"), &dest).unwrap(),
            1 => fs::hard_link(repo.work.join("src/view.ts"), &dest).unwrap(),
            2 => symlink(&repo.work, &dest).unwrap(),
            3 => repo.write("src/nested/.git/config", "x"),
            4 => repo.write("src/VIEW.ts", "x"),
            _ => repo.write("src/inner/.git", "gitdir: ../outside"),
        }
        repo.run(ASK, &[]).expect("blocked", 2);
    }
}

#[test]
fn torn_and_modified_journals_cannot_restore_success() {
    for corrupt in [true, false] {
        let repo = Repo::new();
        let run = repo.fix();
        let path = repo.state.join(format!("{}.bolt", run.task()));
        let mut raw = fs::read(&path).unwrap();
        if corrupt {
            raw[80] ^= 1;
        } else {
            raw.pop();
        }
        fs::write(path, raw).unwrap();
        repo.run(&["review", run.task()], &[])
            .expect("unresolved", 6);
        let out = repo.outside("out");
        repo.run(&["export", run.task(), "--out", out.to_str().unwrap()], &[])
            .expect("unresolved", 6);
        assert!(!out.exists());
    }
}

#[test]
fn restart_at_each_durable_boundary_withholds_incomplete_results() {
    let repo = Repo::new();
    let run = repo.fix();
    let file = repo.state.join(format!("{}.bolt", run.task()));
    let raw = fs::read(&file).unwrap();
    let mut labels = Vec::new();
    let mut offset = 0;
    while offset < raw.len() {
        let size = u32::from_le_bytes(raw[offset + 8..offset + 12].try_into().unwrap()) as usize;
        let payload: serde_json::Value =
            serde_json::from_slice(&raw[offset + 44..offset + 44 + size]).unwrap();
        labels.push(payload["event"].as_str().unwrap().to_owned());
        let end = offset + 48 + size;
        for cut in [offset, offset + 16, end - 1] {
            fs::write(&file, &raw[..cut]).unwrap();
            let review = repo.run(&["review", run.task()], &[]);
            review.expect("unresolved", 6);
            assert!(review.last()["receipt"].is_null());
        }
        offset = end;
    }
    assert_eq!(
        labels,
        [
            "start", "check", "revision", "check", "prepared", "delivery"
        ]
    );
    fs::write(&file, &raw).unwrap();
    repo.run(&["review", run.task()], &[]).expect("verified", 0);
    assert_eq!(repo.source(), SRC);
}

#[cfg(unix)]
#[test]
fn interrupt_at_a_decision_has_a_recoverable_cancelled_result() {
    let repo = Repo::new();
    let mut client = repo.duplex(FIX);
    let first = client.wait_for("decision_required");
    let pid = client.child.id() as i32;
    // SAFETY: the ID belongs to this test's live child process.
    assert_eq!(unsafe { libc::kill(pid, libc::SIGINT) }, 0);
    let last = client.wait_for("terminal");
    assert_eq!(last["status"], "cancelled");
    assert_eq!(client.close(), 130);
    let r = repo.run(&["review", first["task"].as_str().unwrap()], &[]);
    r.expect("cancelled", 130);
    assert_eq!(r.receipt()["usage"]["edits"], 0);
    assert_eq!(r.receipt()["usage"]["decisions"], 0);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn private_history_does_not_rerun_tools_or_present_stale_results_as_current() {
    let repo = Repo::new();
    let empty = repo.run(&["tasks"], &[]);
    empty.expect("answered", 0);
    assert_eq!(empty.last()["result"]["tasks"], json!([]));
    assert!(!repo.state.exists());
    let run = repo.fix();
    repo.write("src/view.ts", "changed by the developer");
    let one = repo.run(&["list", "--limit", "1"], &[]);
    assert_eq!(one.last()["result"]["tasks"][0]["task"], run.task());
    assert_eq!(one.last()["result"]["freshness"], "historical");
    assert_eq!(one.last()["result"]["project_access"], false);
    assert!(!one.text.contains("changed by the developer"));
    repo.run(&["review", run.task()], &[]).expect("stale", 5);
    fs::write(repo.state.join(format!("{}.bolt", run.task())), "broken").unwrap();
    let now = repo.run(&["tasks"], &[]);
    assert_eq!(now.last()["result"]["tasks"][0]["recorded"], "unknown");
}
