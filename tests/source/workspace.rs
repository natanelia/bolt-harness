use crate::common::*;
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

#[test]
fn each_byte_counts_once_at_the_full_selection_limit() {
    const FILE: usize = 128 * 1024;
    let repo = Repo::new();
    repo.write("src/a.py", " ".repeat(FILE));
    repo.write("src/b.py", " ".repeat(FILE));
    // The last two existing paths add up to exactly one more file.
    repo.write("src/c.py", " ".repeat(FILE - SRC.len()));
    let answer = repo.run(ASK, &[inspect("src/view.ts"), finish()]);
    answer.expect("answered", 0);
    let patch = repo.fix();
    patch.expect("verified", 0);
    repo.run(&["review", patch.task()], &[])
        .expect("verified", 0);
    assert_eq!(repo.source(), SRC);

    repo.write("src/c.py", " ".repeat(FILE - SRC.len() + 1));
    for args in [ASK, FIX] {
        let too_large = repo.run(args, &[]);
        too_large.expect("exhausted", 3);
        assert_eq!(too_large.events.len(), 1);
        assert!(too_large.text.contains("384 KiB"));
    }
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
        let path = repo.state.join(format!("{}.nymcode", run.task()));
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
fn restart_at_each_frame_withholds_incomplete_results() {
    let repo = Repo::new();
    let run = repo.fix();
    let file = repo.state.join(format!("{}.nymcode", run.task()));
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
        if payload["event"] == "check" {
            // Model a lost provisional observation with later writes present.
            // Neither a missing frame nor a zero-filled hole can authorize use.
            let mut hole = raw.clone();
            hole[offset..end].fill(0);
            let missing = [&raw[..offset], &raw[end..]].concat();
            for bytes in [hole, missing] {
                fs::write(&file, bytes).unwrap();
                repo.run(&["review", run.task()], &[])
                    .expect("unresolved", 6);
                let out = repo.outside("missing-observation");
                repo.run(&["export", run.task(), "--out", out.to_str().unwrap()], &[])
                    .expect("unresolved", 6);
                assert!(!out.exists());
            }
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
    fs::write(repo.state.join(format!("{}.nymcode", run.task())), "broken").unwrap();
    let now = repo.run(&["tasks"], &[]);
    assert_eq!(now.last()["result"]["tasks"][0]["recorded"], "unknown");
}

#[test]
fn guard_rechecks_every_byte_even_when_length_and_timestamp_match() {
    use std::io::{Seek, SeekFrom, Write};
    // Exercise boundaries on both sides of the comparison buffer and EOF.
    let input = "// reviewed helper\n".repeat(4000);
    for offset in [0, 16_383, 16_384, input.len() - 1] {
        let repo = Repo::new();
        repo.write("src/other.ts", &input);
        let path = repo.work.join("src/other.ts");
        let timestamp = fs::metadata(&path).unwrap().modified().unwrap();
        let mut c = repo.duplex(FIX);
        c.wait_for("decision_required");
        c.send(inspect("src/view.ts"));
        c.wait_for("decision_required");
        let mut f = fs::OpenOptions::new().write(true).open(&path).unwrap();
        f.seek(SeekFrom::Start(offset as u64)).unwrap();
        f.write_all(b"!").unwrap();
        f.set_modified(timestamp).unwrap();
        drop(f);
        assert_eq!(fs::metadata(&path).unwrap().len(), input.len() as u64);
        assert_eq!(fs::metadata(&path).unwrap().modified().unwrap(), timestamp);
        c.send(change("r0", "s1", "Grey", "Gray"));
        let e = c.wait_for("terminal");
        assert_eq!(e["status"], "stale", "{offset}: {e}");
        assert_eq!(e["receipt"]["usage"]["edits"], 0);
        assert_eq!(c.close(), 5);
        assert_eq!(repo.source(), SRC);
        assert_eq!(fs::read(&path).unwrap()[offset], b'!');
    }
}

#[test]
fn guard_rejects_a_new_identity_with_identical_bytes() {
    let repo = Repo::new();
    let mut c = repo.duplex(ASK);
    c.wait_for("decision_required");
    c.send(inspect("src/view.ts"));
    c.wait_for("decision_required");
    fs::rename(repo.work.join("src/view.ts"), repo.outside("previous")).unwrap();
    repo.write("src/view.ts", SRC);
    c.send(finish());
    assert_eq!(c.wait_for("terminal")["status"], "stale");
    assert_eq!(c.close(), 5);
}

#[cfg(unix)]
#[test]
fn guard_rejects_a_mode_change_or_an_added_link_between_turns() {
    use std::os::unix::fs::PermissionsExt;
    for hard_link in [false, true] {
        let repo = Repo::new();
        let path = repo.work.join("src/view.ts");
        let mut c = repo.duplex(ASK);
        c.wait_for("decision_required");
        c.send(inspect("src/view.ts"));
        c.wait_for("decision_required");
        if hard_link {
            fs::hard_link(&path, repo.outside("alias")).unwrap();
        } else {
            let mode = fs::metadata(&path).unwrap().permissions().mode();
            fs::set_permissions(&path, fs::Permissions::from_mode(mode ^ 0o100)).unwrap();
        }
        c.send(finish());
        assert_eq!(c.wait_for("terminal")["status"], "stale");
        assert_eq!(c.close(), 5);
    }
}

#[test]
fn unordered_edits_are_applied_together_after_rejecting_an_overlap() {
    let repo = Repo::new();
    let text = "// header\nexport const label = \"Grey\";\nexport const saved = 42;\n// end\n";
    repo.write("src/view.ts", text);
    let run = repo.run(
        FIX,
        &[
            inspect("src/view.ts"),
            json!({"op":"change","base":"r0","edits":[
            {"span":"s1","old":"Grey","new":"Gray"},
            {"span":"s1","old":"rey","new":"abc"}]}),
            json!({"op":"change","base":"r0","edits":[
            {"span":"s1","old":"// end","new":"// end of label"},
            {"span":"s1","old":"Grey","new":"Gray"},
            {"span":"s1","old":"// header\n","new":""}]}),
        ],
    );
    run.expect("verified", 0);
    assert_eq!(run.receipt()["usage"]["invalid_actions"], 1);
    assert_eq!(run.receipt()["usage"]["edits"], 1);
    assert_eq!(run.receipt()["usage"]["checks"], 2);
    assert_eq!(repo.source(), text);
    let out = repo.outside("edits");
    repo.run(&["export", run.task(), "--out", out.to_str().unwrap()], &[])
        .expect("answered", 0);
    repo.check(&out.join("change.patch"), Some(run.revision()))
        .expect("verified", 0);
}

#[test]
fn patch_cursor_checks_hunk_positions_and_untouched_gaps() {
    let repo = Repo::new();
    let mut text = SRC.to_string();
    text.push_str(&"// unrelated\n".repeat(80));
    text.push_str("// tail");
    repo.write("src/view.ts", &text);
    let patch = repo.outside("two.patch");
    let body = "--- a/src/view.ts\n+++ b/src/view.ts\n@@ -1 +1 @@\n-export const label = \"Grey\";\n+export const label = \"Gray\";\n@@ -83 +83 @@\n-// tail\n\\ No newline at end of file\n+// new tail\n\\ No newline at end of file\n";
    fs::write(&patch, body).unwrap();
    let run = repo.check(&patch, None);
    run.expect("verified", 0);
    repo.run(&["review", run.task()], &[]).expect("verified", 0);
    // A no-newline marker on an interior line is malformed. Offset
    // mismatches and a nonexistent source line are preimage conflicts.
    for (wrong, status, code) in [
        ("-82 +82", "blocked", 2),
        ("-83 +84", "stale", 5),
        ("-84 +84", "stale", 5),
    ] {
        fs::write(&patch, body.replace("-83 +83", wrong)).unwrap();
        let refused = repo.check(&patch, None);
        refused.expect(status, code);
        assert_eq!(refused.receipt()["usage"]["checks"], 0);
    }
    assert_eq!(repo.source(), text);
}

#[test]
fn unchanged_neighbors_cannot_hide_a_credential_formed_by_joining_two_edits() {
    let repo = Repo::new();
    repo.write("src/view.ts", format!("{SRC}// firstsecond\n"));
    let run = repo.run(
        FIX,
        &[
            inspect("src/view.ts"),
            json!({"op":"change","base":"r0","edits":[
            {"span":"s1","old":"Grey","new":"Gray"},
            {"span":"s1","old":"first","new":"api_"},
            {"span":"s1","old":"second","new":"key="}]}),
        ],
    );
    run.expect("blocked", 2);
    assert_eq!(run.receipt()["usage"]["edits"], 0);
    assert_eq!(run.receipt()["usage"]["checks"], 1);
    assert_eq!(repo.source(), format!("{SRC}// firstsecond\n"));
}

#[test]
fn grouped_read_receipts_require_every_frame_and_the_current_source() {
    let repo = Repo::new();
    repo.write("src/sibling.ts", "export const neighbour = 1;\n");
    let run = repo.run(ASK, &[inspect("src/view.ts"), finish()]);
    run.expect("answered", 0);
    let file = repo.state.join(format!("{}.nymcode", run.task()));
    let raw = fs::read(&file).unwrap();
    let mut offset = 0;
    for label in ["start", "prepared", "delivery"] {
        let size = u32::from_le_bytes(raw[offset + 8..offset + 12].try_into().unwrap()) as usize;
        let payload: serde_json::Value =
            serde_json::from_slice(&raw[offset + 44..offset + 44 + size]).unwrap();
        assert_eq!(payload["event"], label);
        let end = offset + 48 + size;
        let mut hole = raw.clone();
        hole[offset..end].fill(0);
        for bytes in [
            &raw[..offset],
            &raw[..end - 1],
            &hole,
            &[&raw[..offset], &raw[end..]].concat(),
        ] {
            fs::write(&file, bytes).unwrap();
            let review = repo.run(&["review", run.task()], &[]);
            review.expect("unresolved", 6);
            assert!(review.last()["receipt"].is_null());
        }
        offset = end;
    }
    assert_eq!(offset, raw.len());
    fs::write(&file, raw).unwrap();
    repo.run(&["review", run.task()], &[]).expect("answered", 0);
    repo.write("src/sibling.ts", "export const neighbour = 2;\n");
    repo.run(&["review", run.task()], &[]).expect("stale", 5);
}

#[test]
fn approved_siblings_are_checked_after_each_wait_including_finish() {
    for wait in 0..3 {
        let repo = Repo::new();
        repo.write("src/sub/z.ts", "live");
        repo.write("src/sub/a.ts", "different");
        let mut c = repo.duplex(ASK);
        c.wait_for("decision_required");
        for path in ["src/view.ts", "src/sub/a.ts"].iter().take(wait) {
            c.send(inspect(path));
            c.wait_for("decision_required");
        }
        repo.write("src/sub/z.ts", "gone");
        c.send(if wait == 2 {
            finish()
        } else {
            inspect("src/view.ts")
        });
        let next = c.read();
        assert_eq!(next["event"], "terminal", "{next}");
        assert_eq!(next["status"], "stale");
        assert_eq!(next["receipt"]["references"], json!([]));
        assert_eq!(next["receipt"]["answer"], "");
        assert_eq!(c.close(), 5);
    }
}

#[test]
fn concurrent_review_cannot_accept_a_delivery_before_the_writer_releases_it() {
    let repo = Repo::new();
    let run = repo.fix();
    run.expect("verified", 0);
    let path = repo.state.join(format!("{}.nymcode", run.task()));
    let file = fs::OpenOptions::new()
        .read(true)
        .write(true)
        .open(&path)
        .unwrap();
    let before = fs::read(&path).unwrap();
    file.try_lock().unwrap();
    repo.run(&["review", run.task()], &[])
        .expect("unresolved", 6);
    let dest = repo.outside("busy");
    repo.run(
        &["export", run.task(), "--out", dest.to_str().unwrap()],
        &[],
    )
    .expect("unresolved", 6);
    assert!(!dest.exists());
    drop(file);
    assert_eq!(before, fs::read(&path).unwrap());
    repo.run(&["review", run.task()], &[]).expect("verified", 0);
}

#[test]
fn attached_finish_checks_every_input_before_durable_or_volatile_delivery() {
    for volatile in [false, true] {
        for valid in [true, false] {
            let repo = Repo::new();
            repo.write("src/peer.py", "version=1");
            let mut args = ASK.to_vec();
            if volatile {
                args.push("--no-history");
            }
            let mut c = repo.duplex(&args);
            c.wait_for("decision_required");
            c.send(inspect("src/view.ts"));
            c.wait_for("decision_required");
            repo.write("src/peer.py", "version=2");
            let mut answer = finish();
            if !valid {
                answer["refs"] = json!(["s999"]);
            }
            c.send(answer);
            let t = c.read();
            assert_eq!(t["event"], "terminal");
            assert_eq!(t["status"], "stale");
            assert_eq!(t["receipt"]["references"], json!([]));
            assert_eq!(t["receipt"]["answer"], "");
            assert_eq!(c.close(), 5);
            if !volatile {
                let review = repo.run(&["review", t["task"].as_str().unwrap()], &[]);
                review.expect("stale", 5);
                assert_eq!(review.receipt()["answer"], "");
                assert_eq!(review.receipt()["references"], json!([]));
            } else {
                assert!(!repo.state.exists());
            }
        }
    }
}

#[test]
fn bounded_history_breaks_timestamp_ties_and_skips_symlinks_and_directories() {
    let repo = Repo::new();
    let task = repo.fix();
    task.expect("verified", 0);
    #[cfg(unix)]
    let latest = repo.state.join(format!("{}.nymcode", task.task()));
    let earlier = std::time::UNIX_EPOCH + std::time::Duration::from_secs(900);
    for i in 1..=1025 {
        let f = fs::File::create(repo.state.join(format!("{i:032x}.nymcode"))).unwrap();
        f.set_modified(earlier).unwrap();
    }
    fs::create_dir(repo.state.join(format!("{}.nymcode", "f".repeat(32)))).unwrap();
    #[cfg(unix)]
    std::os::unix::fs::symlink(
        &latest,
        repo.state.join(format!("{}.nymcode", "e".repeat(32))),
    )
    .unwrap();
    for n in [1, 2, 10, 50] {
        let page = repo.run(&["tasks", "--limit", &n.to_string()], &[]);
        page.expect("answered", 0);
        let rows = page.last()["result"]["tasks"].as_array().unwrap();
        assert_eq!(rows.len(), n);
        assert_eq!(rows[0]["task"], task.task());
        assert_eq!(rows[0]["recorded"], "verified");
        for (idx, row) in rows.iter().skip(1).enumerate() {
            assert_eq!(row["task"], format!("{:032x}", 1025 - idx));
            assert_eq!(row["recorded"], "unknown");
        }
    }
}
