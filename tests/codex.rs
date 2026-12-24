#![cfg(unix)]
mod common;
use common::*;
use std::{fs, os::unix::fs::PermissionsExt, path::PathBuf, process::Command};

fn client(repo: &Repo, name: &str, ask: bool) -> (Command, PathBuf) {
    let path = repo.outside(name);
    fs::write(&path, include_bytes!("fixtures/codex_cli.py")).unwrap();
    fs::set_permissions(&path, fs::Permissions::from_mode(0o700)).unwrap();
    let mut cmd = repo.command();
    // Only the test peer is exercised here. No real Codex CLI is involved.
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
    cmd.args([
        if ask { "ask" } else { "fix" },
        "Use Gray in the label",
        "--file",
        "src/view.ts",
        "--model",
        "test-coding",
        "--codex",
    ])
    .arg(&path)
    .env("OPENAI_API_KEY", "unused-test-data")
    .env("BOLT_TEST_SENTINEL", "unused-test-data")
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
    for mode in ["lost", "duplicate", "tail", "oversize", "unexpected"] {
        let repo = Repo::new();
        let (cmd, log) = client(&repo, mode, false);
        let run = execute(cmd, &[]);
        run.expect("unresolved", 6);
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
fn oversized_diagnostics_do_not_deadlock_a_model_turn() {
    let repo = Repo::new();
    let (cmd, _) = client(&repo, "flood", true);
    execute(cmd, &[]).expect("answered", 0);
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
