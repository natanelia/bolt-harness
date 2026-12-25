mod common;
use common::*;
use serde_json::json;

#[test]
fn changed_counts_require_writable_selection_before_starting_the_guest() {
    let repo = Repo::new();
    repo.write("src/double.py", "def double(x):\n    return x + x\n");
    let mut plan = json!({"kind":"function", "entry":"src/double.py", "function":"double", "purpose":"equivalence",
        "cases":[{"name":"zero","args":[0],"before":0,"after":0},{"name":"one","args":[1],"before":2,"after":2}],
        "structure":[{"name":"old","path":"src/double.py","literal":"x + x","before":1,"after":0}]
    });
    let run = |plan: &serde_json::Value| {
        repo.write("cases.json", plan.to_string());
        let result = repo.run(
            &[
                "fix",
                "Refactor",
                "--provider",
                "session",
                "--file",
                "src/view.ts",
                "--read",
                "src/double.py",
                "--contract",
                "cases.json",
            ],
            &[],
        );
        result.expect("blocked", 2);
        assert!(
            !result
                .events
                .iter()
                .any(|e| e["operation"] == "baseline" || e["event"] == "decision")
        );
        result.text
    };
    assert!(run(&plan).contains("editable path"));
    plan["cases"][0]["after"] = json!(7);
    assert!(run(&plan).contains("Equivalence needs"));
    plan["purpose"] = json!("feature");
    plan["cases"][1]["after"] = json!(4);
    assert!(run(&plan).contains("adjacent behavior"));
    plan["cases"][0].as_object_mut().unwrap().remove("after");
    assert!(run(&plan).contains("example 1 (zero)"));
    assert_eq!(repo.source(), SRC);
}

#[test]
fn stale_structure_blocks_a_baseline_without_guest_or_model_and_replays() {
    let repo = Repo::new();
    repo.write("src/double.py", "def double(x):\n    return x + x\n");
    let plan = json!({"kind":"function", "entry":"src/double.py", "function":"double", "purpose":"equivalence",
        "cases":[{"name":"zero","args":[0],"before":0,"after":0},{"name":"one","args":[1],"before":2,"after":2}],
        "structure":[{"name":"old","path":"src/double.py","literal":"x + x","before":2,"after":0},
                     {"name":"protected","path":"src/view.ts","measure":"presence","before":1,"after":1}]
    });
    repo.write("cases.json", plan.to_string());
    let run = repo.run(FIX, &[]);
    run.expect("partial", 5);
    let receipt = run.receipt();
    assert_eq!(receipt["usage"]["decisions"], 0);
    assert_eq!(receipt["usage"]["edits"], 0);
    assert_eq!(receipt["usage"]["guest_attempts"], 0);
    assert_eq!(receipt["usage"]["checks"], 1);
    assert_eq!(receipt["before"]["not_run"], json!(["zero", "one"]));
    assert_eq!(receipt["before"]["failures"], json!(["old"]));
    assert_eq!(receipt["before"]["passed"], 1);
    assert_eq!(receipt["before"]["example"]["actual"], 1);
    assert!(receipt["after"].is_null());
    assert_eq!(receipt["unresolved_effects"], json!([]));
    let explanation = repo.run(&["explain", run.task()], &[]);
    explanation.expect("partial", 5);
    assert_eq!(explanation.receipt()["before"], receipt["before"]);
    let obligation = |name: &str| {
        &explanation
            .events
            .iter()
            .find(|e| e["operation"] == "obligation" && e["data"]["id"] == name)
            .unwrap()["data"]
    };
    for id in ["baseline.1", "baseline.2", "candidate.1", "candidate.3"] {
        assert_eq!(obligation(id)["state"], "unavailable");
        assert_eq!(obligation(id)["evidence_refs"], json!([]));
    }
    assert_eq!(obligation("baseline.3")["state"], "contradicted");
    assert_eq!(obligation("baseline.4")["state"], "supported");
    let recovered = repo.run(&["recover", run.task()], &[]);
    assert_eq!(recovered.code, 0);
    let events = recovered.last()["result"]["events"].as_array().unwrap();
    assert_eq!(
        events
            .iter()
            .filter(|e| e["kind"] == "check" && e["host_rejection"] == true)
            .count(),
        1
    );
    assert!(!events.iter().any(|e| e["kind"] == "intent"));
    assert_eq!(repo.source(), SRC);
}
