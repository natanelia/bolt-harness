mod common;
use common::*;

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
