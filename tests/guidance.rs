mod common;
use common::*;
use serde_json::{Value, json};

fn choose<'a>(argv: &'a [&'a str], level: &'a str) -> Vec<&'a str> {
    [argv, &["--help-level", level]].concat()
}

fn hints(run: &Run) -> Vec<(&Value, &Value)> {
    run.events
        .iter()
        .filter(|e| e["event"] == "decision_required" && e.get("guidance").is_some())
        .map(|e| (&e["turn"], &e["guidance"]))
        .collect()
}

#[test]
fn errors_are_mandatory_guidance_is_optional_and_cost_is_distinct() {
    for (level, action) in [
        ("minimal", "minimal"),
        ("auto", "uncalibrated"),
        ("guided", "included"),
    ] {
        let repo = Repo::new();
        let run = repo.run(
            &choose(ASK, level),
            &[
                json!({"op":"missing","private":"user-annotation-only"}),
                inspect("src/view.ts"),
                finish(),
            ],
        );
        run.expect("answered", 0);
        assert!(run.text.contains("Decision rejected"));
        assert!(!run.text.contains("user-annotation-only"));
        assert_eq!(run.receipt()["usage"]["decisions"], 3);
        let notes = run.receipt()["interventions"].as_array().unwrap();
        assert_eq!(notes.len(), 1);
        let n = &notes[0];
        assert_eq!(n["class"], "invalid_request");
        assert_eq!(n["decision"], 1);
        assert_eq!(n["additional_requests"], 0);
        assert_eq!(n["action"], action);
        if level == "guided" {
            assert_eq!(hints(&run), vec![(&json!(2), &n["guidance"])]);
            let bytes = serde_json::to_vec(&json!({"guidance":n["guidance"]}))
                .unwrap()
                .len()
                - 1;
            assert_eq!(n["context_bytes"], bytes);
            assert!(n["incremental_tokens"].is_null() && n["incremental_microusd"].is_null());
        } else {
            assert!(hints(&run).is_empty());
            assert_eq!(n["context_bytes"], 0);
            assert!(n["guidance"].is_null());
        }
        let replay = repo.run(&["explain", run.task()], &[]);
        replay.expect("answered", 0);
        assert_eq!(run.receipt(), replay.receipt());
        assert!(
            replay
                .events
                .iter()
                .any(|item| item["operation"] == "intervention" && item["data"] == *n)
        );
    }
}

#[test]
fn repeated_lookup_only_offers_one_next_turn_and_no_extra_requests() {
    let repo = Repo::new();
    let read = inspect("src/view.ts");
    let out = repo.run(
        &choose(ASK, "guided"),
        &[read.clone(), read.clone(), read, finish()],
    );
    out.expect("partial", 5);
    assert_eq!(out.receipt()["usage"]["decisions"], 3);
    assert_eq!(out.receipt()["interventions"].as_array().unwrap().len(), 1);
    assert_eq!(
        out.receipt()["interventions"][0]["class"],
        "repeated_lookup"
    );
    assert_eq!(hints(&out).len(), 1);
    assert_eq!(*hints(&out)[0].0, 3);
    let bad = repo.run(
        &[&choose(ASK, "guided")[..], &["--max-decisions", "1"]].concat(),
        &[json!({"op":"bad"})],
    );
    bad.expect("exhausted", 3);
    assert_eq!(
        bad.receipt()["interventions"][0]["action"],
        "no_next_request"
    );
    assert!(hints(&bad).is_empty());
}

#[test]
fn help_does_not_expand_authority_or_rerun_checks() {
    let repo = Repo::new();
    let get = json!({"op":"run","name":"required"});
    let out = repo.run(&choose(FIX, "guided"), &[get.clone(), get.clone(), get]);
    out.expect("partial", 5);
    assert_eq!(out.receipt()["usage"]["checks"], 1);
    assert_eq!(
        out.receipt()["interventions"][0]["class"],
        "unchanged_check"
    );
    let denied = repo.run(
        &choose(ASK, "guided"),
        &[json!({"op":"run","name":"required"})],
    );
    denied.expect("blocked", 2);
    assert!(hints(&denied).is_empty());
    let out = repo.run(
        &choose(FIX, "guided"),
        &[
            inspect("src/view.ts"),
            change("r0", "s1", "not here", "Gray"),
            change("r0", "s1", "Grey", "Gray"),
        ],
    );
    out.expect("verified", 0);
    assert_eq!(out.receipt()["interventions"][0]["class"], "edit_conflict");
    assert_eq!(out.receipt()["usage"]["edits"], 1);
    assert_eq!(out.receipt()["usage"]["checks"], 2);
}

#[test]
fn one_hint_when_distinct_edits_show_the_identical_failure() {
    let repo = Repo::new();
    let out = repo.run(
        &choose(FIX, "guided"),
        &[
            inspect("src/view.ts"),
            change("r0", "s1", "Grey", "Blue"),
            change("r1", "s2", "Blue", "Pink"),
            change("r2", "s3", "Pink", "Gray"),
        ],
    );
    out.expect("verified", 0);
    assert_eq!(
        out.receipt()["interventions"][0]["class"],
        "repeated_failure"
    );
    assert_eq!(out.receipt()["interventions"][0]["decision"], 3);
    assert_eq!(out.receipt()["usage"]["checks"], 4);
    assert_eq!(out.receipt()["usage"]["decisions"], 4);
    assert_eq!(*hints(&out)[0].0, 4);
    assert_eq!(repo.source(), SRC);
}
