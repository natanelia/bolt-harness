use crate::common::*;

const ASK_AWS: &[&str] = &[
    "ask",
    "Find the label",
    "--read",
    "src/view.ts",
    "--provider",
    "bedrock",
];
const SELECT: &[&str] = &["--region", "us-east-1", "--model", "amazon.example-v1:0"];

#[test]
fn require_both_metered_consent_and_explicit_destination() {
    for args in [
        SELECT,
        &["--allow-metered", "--model", "example"],
        &["--allow-metered", "--region", "us-east-1"],
        &[
            "--allow-metered",
            "--region",
            "us-east-1",
            "--model",
            "example",
            "--account",
            "other",
        ],
    ] {
        let repo = Repo::new();
        let mut cmd = repo.command();
        cmd.env_remove("AWS_BEARER_TOKEN_BEDROCK")
            .args(ASK_AWS)
            .args(args);
        execute(cmd, &[]).expect("blocked", 2);
        assert!(!repo.state.exists());
    }
    let repo = Repo::new();
    for flag in [["--region", "us-east-1"].as_slice(), &["--allow-metered"]] {
        repo.run(&[ASK, flag].concat(), &[]).expect("blocked", 2);
    }
}

#[test]
fn missing_key_never_inherits_a_different_identity() {
    let repo = Repo::new();
    let mut cmd = repo.command();
    cmd.args(ASK_AWS)
        .args(SELECT)
        .arg("--allow-metered")
        .env_remove("AWS_BEARER_TOKEN_BEDROCK")
        .env("AWS_ACCESS_KEY_ID", "irrelevant-key")
        .env("AWS_SECRET_ACCESS_KEY", "irrelevant-secret")
        .env("OPENAI_API_KEY", "irrelevant-key");
    let result = execute(cmd, &[]);
    result.expect("provider", 4);
    assert!(!result.text.contains("irrelevant-"));
    let receipt = result.receipt();
    assert_eq!(receipt["usage"]["api_key_calls"], 0);
    assert_eq!(receipt["usage"]["decisions"], 0);
    assert_eq!(receipt["bedrock"]["region"], "us-east-1");
    assert_eq!(receipt["bedrock"]["model"], SELECT[3]);
    assert_eq!(
        receipt["limits"]["paid_api_limit_microusd"],
        serde_json::Value::Null
    );
    assert_eq!(repo.source(), SRC);
}

#[test]
fn profiles_never_run_a_project_helper_or_select_a_fallback_account() {
    for source in ["outside", "project", "missing"] {
        let repo = Repo::new();
        let config = if source == "project" {
            repo.work.join("config")
        } else {
            repo.outside("config")
        };
        let creds = repo.outside("credentials");
        std::fs::write(
            &config,
            "[profile dev]\nregion = us-east-1\ncredential_process = untrusted-tool\n",
        )
        .unwrap();
        let mut cmd = repo.command();
        cmd.env("AWS_CONFIG_FILE", &config)
            .env("AWS_SHARED_CREDENTIALS_FILE", creds)
            .env("AWS_ACCESS_KEY_ID", "irrelevant")
            .env("AWS_BEARER_TOKEN_BEDROCK", "synthetic-fallback-only")
            .args(ASK_AWS)
            .args([
                "--allow-metered",
                "--aws-profile",
                if source == "missing" { "other" } else { "dev" },
                "--model",
                "amazon.example-v1:0",
            ]);
        let result = execute(cmd, &[]);
        if source == "missing" {
            result.expect("provider", 4);
        } else {
            result.expect("blocked", 2);
        }
        assert!(
            !result.text.contains("untrusted-tool")
                && !result.text.contains("synthetic-fallback-only")
        );
        assert!(!repo.state.exists());
    }
}
