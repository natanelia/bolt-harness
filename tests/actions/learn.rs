#![cfg(unix)]
use crate::common::*;
use serde_json::json;
use std::fs;

const CODE: &str = "from legacy import X as Y\nprint(Y)\n";
fn setup() -> (Repo, Run, Run) {
    let r = Repo::new();
    r.write("src/a.py", CODE);
    r.write("migration.json",json!({"kind":"text","cases":[
        {"name":"redirect","path":"src/a.py","literal":"from current import","before":0,"after":1},
        {"name":"keep","path":"src/a.py","literal":"X as Y","before":1,"after":1}
    ]}).to_string());
    let shared = &["--file", "src/a.py", "--contract", "migration.json"][..];
    let control = r.run(
        &[&["fix", "redirect", "--provider", "session"][..], shared].concat(),
        &[inspect("src/a.py"), change("r0", "s1", "legacy", "current")],
    );
    control.expect("verified", 0);
    let args = [
        &["recipe", "imports", "--old", "legacy", "--new", "current"][..],
        shared,
    ]
    .concat();
    let preview = r.run(&args, &[]);
    let key = preview.last()["result"]["approval"].as_str().unwrap();
    let task = r.run(&[&args[..], &["--approve", key]].concat(), &[]);
    task.expect("verified", 0);
    assert_eq!(task.revision(), control.revision());
    (r, task, control)
}
fn review(r: &Repo, task: &Run, choice: &str, time: &str) {
    r.run(
        &[
            "review",
            task.task(),
            "--record",
            choice,
            "--revision",
            task.revision(),
            "--review-ms",
            time,
        ],
        &[],
    )
    .expect("verified", 0);
}
fn propose(r: &Repo, id: &str) -> Run {
    r.run(
        &[
            "learn",
            "propose",
            id,
            "--owner",
            "developer",
            "--experiment",
            "dev-7",
            "--discovery-ms",
            "1000",
            "--preview-ms",
            "175",
        ],
        &[],
    )
}

#[test]
fn only_consented_examples_can_be_compared_and_one_pair_never_promotes() {
    let (r, task, control) = setup();
    let id = task.task();
    propose(&r, id).expect("blocked", 2);
    review(&r, &task, "accept", "2000");
    let result = propose(&r, id);
    result.expect("answered", 0);
    assert_eq!(result.last()["result"]["enabled_by_default"], false);
    assert_eq!(result.last()["result"]["provider_calls"], 0);
    let args = ["learn", "compare", id, "--control", control.task()];
    r.run(&args, &[]).expect("blocked", 2);
    review(&r, &control, "accept", "3000");
    let comparison = r.run(&args, &[]);
    comparison.expect("answered", 0);
    let view = &comparison.last()["result"];
    assert_eq!(view["promoted"], false);
    assert_eq!(view["recipe"]["review_ms"], 2000);
    assert_eq!(view["control"]["review_ms"], 3000);
    for arm in ["control", "recipe"] {
        assert_eq!(view[arm]["review_time_source"], "reported");
    }
    assert_eq!(view["control"]["decisions"], 2);
    assert!(view["control"]["billed_microusd"].is_null());
    assert_eq!(view["recipe"]["billed_microusd"], 0);
    assert_eq!(view["recipe"]["preparation_ms"], 175);
    assert_eq!(view["discovery_ms"], 1000);
    assert_eq!(view["decision"], "experimental");
    assert!(!comparison.text.contains("print(Y)"));
    r.run(&["learn", "compare", id, "--control", id], &[])
        .expect("blocked", 2);
    r.run(&["learn", "show", id], &[]).expect("answered", 0);
    r.write("src/a.py", format!("{CODE}# edited"));
    r.run(&["learn", "show", id], &[]).expect("stale", 5);
    r.run(&args, &[]).expect("stale", 5);
    r.run(&["learn", "revert", id], &[]).expect("answered", 0);
    r.write("src/a.py", CODE);
    r.run(&["learn", "show", id], &[]).expect("blocked", 2);
    propose(&r, id).expect("blocked", 2);
    assert!(!r.state.join(format!("{id}.learn")).exists());
    assert!(r.state.join(format!("{id}.revoked")).exists());
    assert!(r.state.join(format!("{id}.review")).exists());
    assert!(r.state.join(format!("{id}.nymcode")).exists());
}

#[test]
fn rejection_is_never_a_learning_example() {
    let (r, task, control) = setup();
    review(&r, &task, "reject", "1234");
    propose(&r, task.task()).expect("blocked", 2);
    review(&r, &control, "accept", "1200");
    propose(&r, control.task()).expect("blocked", 2);
    assert!(!r.state.join(format!("{}.learn", task.task())).exists());
}

#[test]
fn remove_derived_data_with_the_origin_and_bind_cleanup_to_each_preimage() {
    let (r, task, _) = setup();
    let id = task.task();
    review(&r, &task, "accept", "400");
    let args = &["gc", "--task", id, "--forget"][..];
    let old = r.run(args, &[]);
    propose(&r, id).expect("answered", 0);
    let current = r.run(args, &[]);
    let get_key = |v: &Run| {
        v.last()["result"]["tasks"][0]["confirm"]
            .as_str()
            .unwrap()
            .to_string()
    };
    assert_ne!(get_key(&old), get_key(&current));
    assert_eq!(current.last()["result"]["tasks"][0]["derived_files"], 1);
    r.run(&[args, &["--confirm", &get_key(&old)]].concat(), &[])
        .expect("blocked", 2);
    r.run(&[args, &["--confirm", &get_key(&current)]].concat(), &[])
        .expect("answered", 0);
    for kind in ["nymcode", "review", "learn", "revoked"] {
        assert!(!r.state.join(format!("{id}.{kind}")).exists());
    }
    assert_eq!(fs::read_to_string(r.work.join("src/a.py")).unwrap(), CODE);
}
