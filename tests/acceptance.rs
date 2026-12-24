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
