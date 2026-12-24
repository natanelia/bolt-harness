mod common;
use common::*;
use serde_json::json;
use std::fs;

#[test]
fn volatile_lookup_never_opens_state_even_on_error() {
    let r = Repo::new();
    let mut args = ASK.to_vec();
    args.extend(["--no-history", "--bare"]);
    let answer = r.run(&args, &[inspect("src/view.ts"), finish()]);
    answer.expect("answered", 0);
    assert_eq!(answer.receipt()["history"], "none");
    assert_eq!(answer.receipt()["limits"]["no_history"], true);
    assert!(!answer.text.contains("journal_open"));
    assert!(!r.state.exists());
    let error = r.run(&args, &[json!({"op":"run"}), json!({"op":"change"})]);
    assert_ne!(error.code, 0);
    assert!(!r.state.exists());
    fs::write(&r.state, "existing file").unwrap();
    r.run(&args, &[inspect("src/view.ts"), finish()])
        .expect("answered", 0);
    assert_eq!(fs::read_to_string(&r.state).unwrap(), "existing file");
    assert_eq!(r.source(), SRC);
}

#[test]
fn no_history_refuses_mutation_and_provider_access_before_setup() {
    let r = Repo::new();
    for args in [
        FIX,
        &[
            "ask",
            "read",
            "--provider",
            "chatgpt",
            "--read",
            "src/view.ts",
        ],
        &["tasks"],
        &["chat"],
    ] {
        let mut args = args.to_vec();
        args.push("--no-history");
        let result = r.run(&args, &[]);
        result.expect("blocked", 2);
        assert!(result.text.contains("--no-history"));
        assert!(!r.state.exists());
    }
    r.run(&["--no-history", "read", "src/view.ts"], &[])
        .expect("answered", 0);
    assert!(!r.state.exists());
    let normal = r.run(ASK, &[inspect("src/view.ts"), finish()]);
    normal.expect("answered", 0);
    assert_eq!(normal.receipt()["history"], "journal");
    assert!(r.state.join(format!("{}.bolt", normal.task())).exists());
}
