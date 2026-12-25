mod common;
use common::*;
use serde_json::{Value, json};

const EMPTY: &str = "src/empty.ts";
const NEW: &str = "src/added.ts";

fn count(path: &str, before: u8, after: u8) -> Value {
    json!({"name":path.rsplit('/').next().unwrap(),"path":path,"measure":"presence","before":before,"after":after})
}
fn cases() -> Value {
    json!({"kind":"text","cases":[count(NEW,0,1),count(EMPTY,1,1),
        {"name":"added definition","path":NEW,"literal":"const total = 3","before":0,"after":1}]})
}

#[test]
fn presence_uses_the_sealed_manifest_and_survives_replay() {
    let repo = Repo::new();
    repo.write(EMPTY, "");
    repo.write("cases.json", cases().to_string());
    let result = repo.run(
        &[FIX, &["--create", NEW]].concat(),
        &[
            inspect(NEW),
            change("r0", "s1", "", "export const total = 3;\n"),
        ],
    );
    result.expect("verified", 0);
    assert!(!repo.work.join(NEW).exists());
    assert_eq!(repo.work.join(EMPTY).metadata().unwrap().len(), 0);
    assert_eq!(result.receipt()["before"]["passed"], 3);
    assert_eq!(result.receipt()["after"]["passed"], 3);
    let review = repo.run(&["review", result.task()], &[]);
    review.expect("verified", 0);
    assert_eq!(review.receipt(), result.receipt());
    let saved = repo.run(
        &[
            "check",
            "--scope",
            "src",
            "--create",
            NEW,
            "--contract",
            "cases.json",
            "--candidate",
            result.task(),
        ],
        &[],
    );
    saved.expect("verified", 0);
    assert_eq!(saved.revision(), result.revision());
    repo.write(NEW, "");
    repo.run(&["review", result.task()], &[]).expect("stale", 5);
}

#[test]
fn erasing_bytes_cannot_satisfy_an_absence_claim() {
    let repo = Repo::new();
    repo.write(EMPTY, "");
    let file = "src/view.ts";
    let plan = json!({"kind":"text","cases":[count(file,1,0),count(EMPTY,1,1)]});
    repo.write("cases.json", plan.to_string());
    let r = repo.run(FIX, &[inspect(file), change("r0", "s1", SRC, "")]);
    r.expect("blocked", 2);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn malformed_or_ambiguous_selectors_never_reach_an_agent() {
    let repo = Repo::new();
    repo.write(EMPTY, "");
    for mutation in [
        json!({"measure":"unknown"}),
        json!({"measure":null}),
        json!({"measure":"presence","literal":null}),
        json!({"literal":"abc"}),
        json!({"before":2}),
        json!({"after":2}),
        json!({"path":"missing.ts"}),
        json!({"path":EMPTY}),
    ] {
        let mut plan = cases();
        plan["cases"][0]
            .as_object_mut()
            .unwrap()
            .extend(mutation.as_object().unwrap().clone());
        repo.write("cases.json", plan.to_string());
        let r = repo.run(&[FIX, &["--create", NEW]].concat(), &[]);
        r.expect("blocked", 2);
        assert!(r.events.iter().all(|e| e["event"] != "decision_required"));
    }
}
