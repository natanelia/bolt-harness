use crate::common::*;
use std::fs;

#[test]
fn local_report_and_mutually_exclusive_explicit_probes() {
    let repo = Repo::new();
    let ready = repo.run(&["doctor"], &[]);
    ready.expect("answered", 0);
    let result = &ready.last()["result"];
    assert_eq!(result["inference"], false);
    assert_eq!(result["entitlement"], "unknown");
    assert_eq!(result["codex_required"], false);
    for args in [
        &["doctor", "--probe-guest", "."][..],
        &["doctor", "--probe-chatgpt", "demo"],
        &[
            "doctor",
            "--live",
            "--probe-guest",
            ".",
            "--probe-local",
            "model.json",
        ],
        &[
            "doctor",
            "--live",
            "--probe-chatgpt",
            "default",
            "--probe-local",
            "model.json",
        ],
    ] {
        repo.run(args, &[]).expect("blocked", 2);
    }
    assert!(!repo.state.exists());
}

#[test]
fn catalog_probe_does_not_imply_inference_entitlement_or_select_a_fallback() {
    let repo = Repo::new();
    let mut cmd = repo.command();
    cmd.args(["doctor", "--live", "--probe-chatgpt", "fixture"])
        .env("HOME", repo.outside("user"))
        .env("LOCALAPPDATA", repo.outside("user"))
        .env("XDG_STATE_HOME", repo.outside("user"))
        .env("CI", "true")
        .env("OPENAI_API_KEY", "fixture-only");
    let r = execute(cmd, &[]);
    r.expect("blocked", 2);
    assert!(!r.text.contains("fixture-only"));
    assert!(!repo.state.exists());
}

#[test]
fn probe_rejects_changed_fixture_bytes_before_any_guest_or_provider() {
    for bad in ["graph.py", "acceptance.json", "correct.patch"] {
        let repo = Repo::new();
        for (name, contents) in [
            ("graph.py", include_str!("../fixtures/lanes/graph.py")),
            (
                "acceptance.json",
                include_str!("../fixtures/lanes/acceptance.json"),
            ),
            (
                "correct.patch",
                include_str!("../fixtures/lanes/correct.patch"),
            ),
        ] {
            repo.write(
                name,
                format!("{contents}{}", if name == bad { "\n" } else { "" }),
            );
        }
        let result = repo.run(&["doctor", "--live", "--probe-guest", "."], &[]);
        result.expect("blocked", 2);
        assert!(result.text.contains("fixture"), "{}", result.text);
        assert!(!result.text.contains("\"operation\":\"isolation\""));
        if let Some(r) = result.last().get("receipt") {
            assert_eq!(r["usage"]["guest_attempts"], 0);
            assert_eq!(r["usage"]["decisions"], 0);
        }
        assert!(
            fs::read_to_string(repo.work.join("graph.py"))
                .unwrap()
                .contains("edge[0]")
        );
    }
}
