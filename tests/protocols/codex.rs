#![cfg(unix)]
use crate::common::*;
use std::{fs, os::unix::fs::PermissionsExt, path::PathBuf, process::Command};

fn clear_ci(cmd: &mut Command) {
    for key in [
        "CI",
        "GITHUB_ACTIONS",
        "GITLAB_CI",
        "BUILDKITE",
        "CIRCLECI",
        "JENKINS_URL",
        "TF_BUILD",
    ] {
        cmd.env_remove(key);
    }
}

fn client(repo: &Repo, name: &str, ask: bool) -> (Command, PathBuf) {
    let path = repo.outside(name);
    fs::write(
        &path,
        include_str!("../fixtures/codex_cli.py")
            .replace("bolt-codex-", "nymcode-codex-")
            .replace("BOLT_TEST_SENTINEL", "NYMCODE_TEST_SENTINEL"),
    )
    .unwrap();
    fs::set_permissions(&path, fs::Permissions::from_mode(0o700)).unwrap();
    let mut cmd = repo.command();
    // Only the test peer is exercised here. No real Codex CLI is involved.
    clear_ci(&mut cmd);
    cmd.args([
        if ask { "ask" } else { "fix" },
        "Use Gray in the label",
        "--file",
        "src/view.ts",
        "--model",
        "test-coding",
        "--provider",
        "codex",
        "--codex",
    ])
    .arg(&path)
    .env("OPENAI_API_KEY", "unused-test-data")
    .env("NYMCODE_TEST_SENTINEL", "unused-test-data")
    .env("CODEX_API_KEY", "unused-test-data")
    .env("HTTPS_PROXY", "unused-test-data");
    if !ask {
        cmd.args(["--contract", "cases.json"]);
    }
    (cmd, path.with_extension("audit"))
}

#[test]
fn codex_route_runs_from_an_empty_staging_directory_and_tracks_reported_tokens() {
    let repo = Repo::new();
    repo.write("outside.ts", "never-share-this");
    let (cmd, log) = client(&repo, "retry", false);
    let r = execute(cmd, &[]);
    r.expect("verified", 0);
    assert_eq!(fs::read_to_string(log).unwrap(), "r0\nr0\nr1\nr1\n");
    let path = &r.receipt()["critical_path"];
    let timing = &path["included_in_model"];
    assert_eq!(timing["samples"], 4);
    assert!(
        timing["observed_first_byte_us"].as_u64().unwrap()
            <= path["model_request_us"].as_u64().unwrap()
    );
    assert!(timing["first_decoded_text_us"].is_null());
    let trace = repo.run(&["explain", r.task()], &[]);
    let mut count = 0;
    for event in trace
        .events
        .iter()
        .filter(|ev| ev["operation"] == "timing" && ev["data"]["operation"] == "codex")
    {
        let s = &event["data"];
        assert_eq!(s["metrics"]["response_clock"], "cli_stdout");
        assert!(
            s["metrics"]["first_byte_us"].as_u64().unwrap()
                <= s["finish_us"].as_u64().unwrap() - s["start_us"].as_u64().unwrap()
        );
        count += 1;
    }
    assert_eq!(count, 4);
    let usage = &r.receipt()["usage"];
    for (field, count) in [
        ("decisions", 4),
        ("codex_invocations", 4),
        ("reported_turns", 4),
        ("input_tokens", 480),
        ("cached_input_tokens", 240),
        ("output_tokens", 96),
        ("edits", 2),
        ("checks", 3),
        ("api_key_calls", 0),
    ] {
        assert_eq!(usage[field], count, "{field}");
    }
    assert!(usage["billed_microusd"].is_null());
    assert_eq!(usage["new_input_tokens"], 240);
    assert!(usage["reasoning_tokens"].is_null());
    assert_eq!(usage["token_coverage"]["effective_cached_share"], 0.5);
    assert_eq!(usage["token_coverage"]["complete"], true);
    assert_eq!(usage["token_coverage"]["source"], "CLI");
    assert_eq!(repo.source(), SRC);
    assert!(!r.text.contains("never-share-this") && !r.text.contains("unused-test-data"));
}

#[test]
fn one_invalid_proposal_can_be_corrected_but_repetition_stops() {
    let repo = Repo::new();
    let (cmd, log) = client(&repo, "corrected", true);
    let r = execute(cmd, &[]);
    r.expect("answered", 0);
    assert_eq!(r.receipt()["usage"]["invalid_actions"], 1);
    assert_eq!(fs::read_to_string(log).unwrap().lines().count(), 3);
    let (mut cmd, log) = client(&repo, "guided", true);
    cmd.args(["--help-level", "guided"]);
    let guided = execute(cmd, &[]);
    guided.expect("answered", 0);
    assert_eq!(
        guided.receipt()["usage"]["decisions"],
        r.receipt()["usage"]["decisions"]
    );
    assert_eq!(guided.receipt()["interventions"][0]["action"], "included");
    assert_eq!(fs::read_to_string(log).unwrap().lines().count(), 3);
    let (cmd, log) = client(&repo, "invalid", true);
    let r = execute(cmd, &[]);
    r.expect("partial", 5);
    assert_eq!(r.receipt()["usage"]["invalid_actions"], 2);
    assert_eq!(fs::read_to_string(log).unwrap().lines().count(), 2);
}

#[test]
fn login_is_checked_again_and_failure_never_selects_another_account() {
    for (mode, calls) in [("wrong-login", 0), ("revoked", 1), ("auth", 1)] {
        let repo = Repo::new();
        let (cmd, log) = client(&repo, mode, true);
        let r = execute(cmd, &[]);
        r.expect("provider", 4);
        assert_eq!(
            fs::read_to_string(log).unwrap_or_default().lines().count(),
            calls
        );
        assert_eq!(r.receipt()["usage"]["api_key_calls"], 0);
        assert!(!r.text.contains("withheld-message"));
        if mode == "revoked" {
            // The first completed turn is still chargeable after a subsequent logout.
            assert_eq!(r.receipt()["usage"]["input_tokens"], 120);
            assert_eq!(r.receipt()["usage"]["reported_turns"], 1);
        } else {
            assert!(r.receipt()["usage"]["input_tokens"].is_null());
        }
    }
}

#[test]
fn missing_or_ambiguous_acknowledgement_blocks_all_further_work() {
    for mode in [
        "lost",
        "duplicate",
        "tail",
        "oversize",
        "unexpected",
        "failed-tail",
        "failed-signal",
        "failed-zero",
        "contradict-exit",
        "bad-id",
        "unfinished",
        "mismatch",
        "dupe-field",
        "deep",
    ] {
        let repo = Repo::new();
        let (cmd, log) = client(&repo, mode, false);
        let run = execute(cmd, &[]);
        run.expect("unresolved", 6);
        assert_eq!(run.receipt()["usage"]["reported_turns"], 0);
        assert!(run.receipt()["usage"]["input_tokens"].is_null());
        assert!(!run.text.contains("withheld-message"));
        let denied = repo.run(
            &[
                "reconcile",
                run.task(),
                "--remove-unstarted",
                &"4".repeat(64),
            ],
            &[],
        );
        denied.expect("unresolved", 6);
        assert!(denied.text.contains("provider"));
        if mode == "lost" {
            let restart = repo.run(
                &[
                    "reconcile",
                    run.task(),
                    "--remove-stopped",
                    &"2".repeat(64),
                    "--observed",
                    &"3".repeat(64),
                ],
                &[],
            );
            restart.expect("unresolved", 6);
            assert!(restart.text.contains("provider"));
            for args in [
                vec!["--remove-stopped", "1"],
                vec!["--observed", "2"],
                vec![
                    "--remove-stopped",
                    "1",
                    "--observed",
                    "2",
                    "--remove-unstarted",
                    "1",
                ],
            ] {
                let mut call = vec!["reconcile", run.task()];
                call.extend(args);
                repo.run(&call, &[]).expect("blocked", 2);
            }
        }
        assert_eq!(fs::read_to_string(log).unwrap(), "r0\n");
        assert_eq!(
            run.receipt()["unresolved_effects"]
                .as_array()
                .unwrap()
                .len(),
            1
        );
        assert_eq!(run.receipt()["usage"]["edits"], 0);
        repo.run(&["review", run.task()], &[])
            .expect("unresolved", 6);
        assert_eq!(repo.source(), SRC);
    }
}

#[test]
fn accepts_complete_frames_and_discards_intermediate_text() {
    let repo = Repo::new();
    let (cmd, log) = client(&repo, "framed", true);
    let run = execute(cmd, &[]);
    run.expect("answered", 0);
    assert_eq!(run.receipt()["usage"]["reported_turns"], 2);
    assert_eq!(fs::read_to_string(log).unwrap().lines().count(), 2);
    assert!(!run.text.contains("withheld-message"));
}

#[test]
fn oversized_diagnostics_do_not_deadlock_a_model_turn() {
    let repo = Repo::new();
    let (cmd, _) = client(&repo, "flood", true);
    let r = execute(cmd, &[]);
    r.expect("answered", 0);
    let trace = repo.run(&["explain", r.task()], &[]);
    let mut count = 0;
    for s in trace
        .events
        .iter()
        .filter(|ev| ev["operation"] == "timing" && ev["data"]["operation"] == "codex")
    {
        let m = &s["data"]["metrics"];
        assert_eq!(m["truncated"], true);
        assert_eq!(m["bytes_err"], 1600000);
        assert_eq!(
            m["diagnostics"]["lost"],
            serde_json::json!([[4096, 1567232]])
        );
        assert!(m["stdout_lost"].is_null());
        count += 1;
    }
    assert_eq!(count, 2);
}

#[test]
fn project_cannot_supply_credentials_launch_program_or_temp_space() {
    for key in ["CODEX_HOME", "TMPDIR", "HOME"] {
        let repo = Repo::new();
        let (mut cmd, audit) = client(&repo, "eligible", true);
        cmd.env(key, &repo.work);
        execute(cmd, &[]).expect("blocked", 2);
        assert!(!audit.exists());
    }
    let repo = Repo::new();
    let (cmd, audit) = client(&repo, "checkout/bad", true);
    execute(cmd, &[]).expect("blocked", 2);
    assert!(!audit.exists());
    let (mut cmd, audit) = client(&repo, "eligible", true);
    cmd.args(["--memory-mib", "12"]);
    execute(cmd, &[]).expect("exhausted", 3);
    assert!(!audit.exists());
}

#[test]
fn no_subscription_dispatch_in_continuous_integration() {
    let repo = Repo::new();
    let (mut cmd, log) = client(&repo, "eligible", true);
    cmd.env("CI", "true");
    execute(cmd, &[]).expect("blocked", 2);
    assert!(!log.exists());
    assert!(!repo.state.exists());
    repo.fix().expect("verified", 0);
}

#[test]
fn a_focused_approved_file_can_be_fixed_in_one_synthetic_turn() {
    for ask in [true, false] {
        let repo = Repo::new();
        let (mut cmd, log) = client(&repo, "focused", ask);
        cmd.args(["--focus", "src/view.ts", "--max-decisions", "1"]);
        let run = execute(cmd, &[]);
        run.expect(if ask { "answered" } else { "verified" }, 0);
        assert_eq!(fs::read_to_string(log).unwrap(), "r0\n");
        let usage = &run.receipt()["usage"];
        assert_eq!(usage["reported_turns"], 1);
        assert_eq!(usage["codex_invocations"], 1);
        assert_eq!(usage["decisions"], 1);
        assert_eq!(usage["checks"], if ask { 0 } else { 2 });
        assert_eq!(usage["api_key_calls"], 0);
        assert_eq!(repo.source(), SRC);
    }
}

fn direct(repo: &Repo) -> Command {
    let mut cmd = repo.command();
    clear_ci(&mut cmd);
    cmd.env("HOME", repo.outside("private-home"))
        .env("PATH", repo.outside("bin"))
        .env("CODEX_HOME", repo.work.join(".codex"))
        .env("OPENAI_API_KEY", "withheld-demo")
        .env("CODEX_API_KEY", "withheld-demo")
        .env("OPENAI_BASE_URL", "http://127.0.0.1:1");
    cmd
}

#[test]
fn chatgpt_is_direct_by_default_without_codex_cli_mcp_or_api_keys() {
    for explicit in [true, false] {
        let repo = Repo::new();
        let mut cmd = direct(&repo);
        cmd.args(["ask", "Find the label", "--read", "src/view.ts"]);
        if explicit {
            cmd.args(["--provider", "chatgpt"]);
        }
        let r = execute(cmd, &[]);
        r.expect("provider", 4);
        assert!(r.text.contains("nymcode login"));
        assert!(!r.text.contains("withheld-demo"));
        assert_eq!(r.receipt()["provider"], "chatgpt");
        for key in [
            "codex_invocations",
            "api_key_calls",
            "decisions",
            "chatgpt_requests",
        ] {
            assert_eq!(r.receipt()["usage"][key], 0);
        }
        assert!(!repo.work.join(".codex").exists());
        assert_eq!(repo.source(), SRC);
    }
}

#[test]
fn sign_in_status_is_local_and_never_contacts_a_cli() {
    let repo = Repo::new();
    let mut cmd = direct(&repo);
    cmd.args(["login", "status"]);
    let r = execute(cmd, &[]);
    r.expect("provider", 4);
    let result = &r.last()["result"];
    assert_eq!(result["login"], "signed_out");
    assert_eq!(result["credential_owner"], "nymcode");
    for k in ["inference", "codex_cli", "api_key_route", "mcp"] {
        assert_eq!(result[k], false);
    }
    assert!(!repo.state.exists() && !repo.outside("private-home").exists());
}

#[test]
fn login_never_runs_with_redirected_output_or_in_ci() {
    for args in [
        &["login"][..],
        &["login", "--no-browser"],
        &["login", "--passphrase"],
        &["login", "--device-auth"],
        &["login", "--device-auth", "status"],
        &["login", "--with-api-key"],
        &["login", "--with-access-token"],
    ] {
        let repo = Repo::new();
        let mut command = repo.command();
        clear_ci(&mut command);
        command.args(args);
        execute(command, &[]).expect("blocked", 2);
        assert!(!repo.state.exists());
    }
    let repo = Repo::new();
    let mut command = repo.command();
    command.env("CI", "true").args(["login", "status"]);
    execute(command, &[]).expect("blocked", 2);
    assert!(!repo.state.exists());
}

#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
#[test]
fn missing_login_stops_new_standalone_repairs_before_guest_setup() {
    if fs::read_to_string("/proc/sys/kernel/osrelease")
        .unwrap_or_default()
        .to_lowercase()
        .contains("microsoft")
    {
        return;
    }
    let repo = Repo::new();
    let mut cmd = direct(&repo);
    cmd.args([
        "fix",
        "Fix the price",
        "--file",
        "src/view.ts",
        "--contract",
        "cases.json",
    ]);
    repo.write(
        "cases.json",
        serde_json::json!({"kind":"function","entry":"src/view.ts","function":"price",
        "cases":[{"name":"bug","args":[1],"before":0,"after":1},
                 {"name":"preserve","args":[2],"before":2,"after":2}]})
        .to_string(),
    );
    let result = execute(cmd, &[]);
    result.expect("provider", 4);
    let usage = &result.receipt()["usage"];
    assert_eq!(usage["guest_attempts"], 0);
    assert_eq!(usage["checks"], 0);
    assert_eq!(usage["codex_invocations"], 0);
    assert!(
        result.receipt()["unresolved_effects"]
            .as_array()
            .unwrap()
            .is_empty()
    );
    assert_eq!(usage["chatgpt_requests"], 0);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn direct_login_rejects_project_storage_and_untrusted_account_names() {
    let repo = Repo::new();
    let mut cmd = direct(&repo);
    cmd.args(["ask", "Locate the label", "--read", "src/view.ts"])
        .env("HOME", &repo.work);
    execute(cmd, &[]).expect("blocked", 2);
    assert!(!repo.work.join(".nymcode-auth").exists());
    for name in [
        "../escape",
        "/tmp",
        "x.y",
        "work space",
        "",
        "Personal",
        "a/../b",
    ] {
        let mut cmd = direct(&repo);
        cmd.args(["login", "status", "--account", name]);
        execute(cmd, &[]).expect("blocked", 2);
    }
}

#[test]
fn direct_provider_never_starts_a_configured_cli() {
    let repo = Repo::new();
    let mut cmd = direct(&repo);
    cmd.args([
        "ask",
        "Locate the label",
        "--read",
        "src/view.ts",
        "--codex",
    ])
    .arg(repo.outside("other"));
    execute(cmd, &[]).expect("blocked", 2);
    assert!(!repo.state.exists());
}

#[test]
fn fresh_model_context_keeps_unaffected_reads_and_retires_changed_handles() {
    let repo = Repo::new();
    repo.write("src/util.py", "stable_source = 1\n");
    let (mut cmd, _) = client(&repo, "preserve", false);
    cmd.args(["--read", "src/util.py"]);
    let r = execute(cmd, &[]);
    r.expect("verified", 0);
    assert_eq!(r.receipt()["usage"]["decisions"], 4);
    assert_eq!(r.receipt()["obligations"]["stale"], 1);
}

#[cfg(any(target_os = "linux", target_os = "macos"))]
#[test]
fn parent_exit_cannot_leave_an_inherited_pipe_or_silently_repeat_a_turn() {
    use std::time::{Duration, Instant};
    let repo = Repo::new();
    let (mut cmd, log) = client(&repo, "left-4", true);
    cmd.args(["--timeout", "8"]);
    let start = Instant::now();
    let run = execute(cmd, &[]);
    run.expect("unresolved", 6);
    assert!(start.elapsed() < Duration::from_secs(6));
    assert_eq!(run.receipt()["usage"]["codex_invocations"], 1);
    assert_eq!(
        run.receipt()["unresolved_effects"]
            .as_array()
            .unwrap()
            .len(),
        1
    );
    assert_eq!(fs::read_to_string(&log).unwrap(), "r0\n");
    let lease = fs::File::open(log.with_extension("lease")).unwrap();
    let poll = Instant::now();
    while lease.try_lock().is_err() {
        assert!(
            poll.elapsed() < Duration::from_secs(1),
            "The CLI child retained the lock"
        );
        std::thread::sleep(Duration::from_millis(5));
    }
    repo.run(&["review", run.task()], &[])
        .expect("unresolved", 6);
    assert_eq!(fs::read_to_string(&log).unwrap(), "r0\n");
}
