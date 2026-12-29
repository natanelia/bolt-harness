use crate::common::*;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::fs;

fn split(data: &[u8]) -> Vec<&[u8]> {
    let mut frames = Vec::new();
    let mut offset = 0;
    while offset < data.len() {
        let len = u32::from_le_bytes(data[offset + 8..offset + 12].try_into().unwrap()) as usize;
        let end = offset + 48 + len;
        frames.push(&data[offset..end]);
        offset = end;
    }
    frames
}

#[test]
fn complete_recovery_is_historical_and_paged_by_durable_sequence() {
    let r = Repo::new();
    let done = r.fix();
    let id = done.task();
    let file = r.state.join(format!("{id}.nymcode"));
    let original = fs::read(&file).unwrap();
    r.write("src/view.ts", "changed");
    for n in 0..=6 {
        let run = r.run(&["recover", id, "--after", &n.to_string()], &[]);
        run.expect("answered", 0);
        let info = &run.last()["result"];
        assert_eq!(info["state"], "complete");
        assert_eq!(info["watermark"], 6);
        assert_eq!(info["through"], 6);
        assert_eq!(info["recorded"], "verified");
        assert_eq!(info["current"], false);
        assert_eq!(info["effects_replayed"], 0);
        assert_eq!(info["grants_restored"], 0);
        let events = info["events"].as_array().unwrap();
        assert_eq!(events.len(), 6 - n);
        for (i, ev) in events.iter().enumerate() {
            assert_eq!(ev["sequence"], i + n + 1);
        }
        assert!(!run.text.contains("Grey"));
        assert!(!run.text.contains("src/view.ts"));
    }
    r.run(&["recover", id, "--after", "7"], &[])
        .expect("unresolved", 6);
    assert_eq!(fs::read(file).unwrap(), original);
    assert_eq!(r.source(), "changed");
}

#[test]
fn truncation_and_corruption_cannot_promote_a_delivery() {
    let r = Repo::new();
    let done = r.fix();
    let id = done.task();
    let file = r.state.join(format!("{id}.nymcode"));
    let original = fs::read(&file).unwrap();
    let frames = split(&original);
    for i in 1..frames.len() {
        let mut input = frames[..i].concat();
        for state in ["incomplete", "truncated"] {
            fs::write(&file, &input).unwrap();
            let run = r.run(&["recover", id], &[]);
            run.expect("unresolved", 6);
            let info = &run.last()["result"];
            assert_eq!(info["state"], state);
            assert_eq!(info["watermark"], i);
            assert!(info["recorded"].is_null());
            assert!(!run.text.contains("Grey"));
            assert_eq!(fs::read(&file).unwrap(), input);
            input.extend_from_slice(&frames[i][..frames[i].len() - 1]);
        }
        input.push(*frames[i].last().unwrap() ^ 1);
        fs::write(&file, input).unwrap();
        let bad = r.run(&["recover", id], &[]);
        bad.expect("unresolved", 6);
        assert!(bad.last()["result"].is_null());
    }
    let mut data = original;
    data.extend_from_slice(b"BH3");
    fs::write(&file, data).unwrap();
    let bad = r.run(&["recover", id], &[]);
    bad.expect("unresolved", 6);
    assert!(bad.last()["result"]["recorded"].is_null());
    r.run(&["review", id], &[]).expect("unresolved", 6);
}

fn append(frames: &mut Vec<Vec<u8>>, value: Value) {
    append_body(frames, &serde_json::to_vec(&value).unwrap());
}

fn append_body(frames: &mut Vec<Vec<u8>>, body: &[u8]) {
    let mut frame = b"BH3\0".to_vec();
    frame.extend_from_slice(&(frames.len() as u32 + 1).to_le_bytes());
    frame.extend_from_slice(&(body.len() as u32).to_le_bytes());
    frame.extend_from_slice(&Sha256::digest(frames.last().unwrap()));
    frame.extend_from_slice(body);
    frame.extend_from_slice(&crc32fast::hash(&frame).to_le_bytes());
    frames.push(frame);
}

#[test]
fn lost_acknowledgement_keeps_reservation_and_never_retries() {
    let r = Repo::new();
    let done = r.fix();
    let id = done.task();
    let file = r.state.join(format!("{id}.nymcode"));
    let original = fs::read(&file).unwrap();
    let mut frames = vec![split(&original)[0].to_vec()];
    let intent = |i: usize| {
        json!({"event":"intent","operation":"bedrock","effect":format!("{i:032x}"),
       "request":"a".repeat(64),"revision":done.receipt()["base"],
       "reservation":{"budget_id":"demo","committed_before_microusd":0,"reserved_microusd":4100}})
    };
    for i in 1..=17 {
        append(&mut frames, intent(i));
        if i < 17 {
            append(
                &mut frames,
                json!({"event":"settled","effect":format!("{i:032x}"),"outcome":"ok",
                "estimate":{"input":1,"output":1,"estimated_microusd":1}}),
            );
        }
    }
    let input = frames.concat();
    fs::write(&file, &input).unwrap();
    for offset in ["0", "32"] {
        let run = r.run(&["recover", id, "--after", offset], &[]);
        run.expect("unresolved", 6);
        let info = &run.last()["result"];
        assert_eq!(info["pending"]["operation"], "bedrock");
        assert_eq!(info["pending"]["reserved_microusd"], 4100);
        assert_eq!(info["pending"]["effect"], format!("{:032x}", 17));
        assert_eq!(info["watermark"], 34);
        assert_eq!(
            info["events"].as_array().unwrap().len(),
            if offset == "0" { 32 } else { 2 }
        );
        assert_eq!(info["more"], offset == "0");
    }
    assert_eq!(fs::read(file).unwrap(), input);
    assert_eq!(r.source(), SRC);
}

#[test]
fn restart_never_revives_or_skips_a_group_member() {
    let repo = Repo::new();
    let result = repo.fix();
    let file = repo.state.join(format!("{}.nymcode", result.task()));
    let original = fs::read(&file).unwrap();
    let mut frames = vec![split(&original)[0].to_vec()];
    let revision = &result.receipt()["base"];
    let effect = "e".repeat(32);
    append(
        &mut frames,
        json!({"event":"intent","operation":"guest_group","effect":effect,"request":"f".repeat(64),"revision":revision}),
    );
    append(
        &mut frames,
        json!({"event":"guest_member","index":0,"effect":effect,"request":"a".repeat(64),"revision":revision}),
    );
    fs::write(&file, frames.concat()).unwrap();
    let status = repo.run(&["recover", result.task()], &[]);
    status.expect("unresolved", 6);
    assert_eq!(status.last()["result"]["pending"]["effect"], effect);
    assert_eq!(status.last()["result"]["events"][2]["kind"], "guest_member");
    for (i, token, id) in [
        (0, 'b', effect.clone()),
        (2, 'b', effect.clone()),
        (1, 'a', effect.clone()),
        (1, 'b', "2".repeat(32)),
    ] {
        let mut bad = frames.clone();
        append(
            &mut bad,
            json!({"event":"guest_member","index":i,"effect":id,"request":token.to_string().repeat(64),"revision":revision}),
        );
        fs::write(&file, bad.concat()).unwrap();
        let bad = repo.run(&["recover", result.task()], &[]);
        bad.expect("unresolved", 6);
        assert!(bad.last()["result"].is_null());
    }
}

#[test]
fn fail_fast_applies_only_to_grouped_tests() {
    let repo = Repo::new();
    repo.run(&[FIX, &["--retry-first"]].concat(), &[])
        .expect("blocked", 2);
    repo.run(
        &[
            "ask",
            "where",
            "--provider",
            "session",
            "--read",
            "src/view.ts",
            "--retry-first",
        ],
        &[],
    )
    .expect("blocked", 2);
    repo.run(&[FIX, &["--fail-fast"]].concat(), &[])
        .expect("blocked", 2);
    repo.write("test_primary.py", "import unittest\n");
    repo.run(
        &[
            "fix",
            "go",
            "--file",
            "src/view.ts",
            "--provider",
            "session",
            "--test",
            "test_primary.py",
            "--fail-fast",
        ],
        &[],
    )
    .expect("blocked", 2);
}

#[test]
fn experimental_container_restarts_are_only_for_homogeneous_groups() {
    let repo = Repo::new();
    for flags in [
        &["--task-launcher"][..],
        &["--group-launcher"],
        &["--task-launcher", "--group-launcher"],
    ] {
        repo.run(&[FIX, flags].concat(), &[]).expect("blocked", 2);
    }
    repo.write("test_primary.py", "import unittest\n");
    repo.write("test_other.js", "import test from 'node:test';\n");
    for flag in ["--group-launcher", "--task-launcher"] {
        let failure = repo.run(
            &[
                "fix",
                "go",
                "--file",
                "src/view.ts",
                "--provider",
                "session",
                "--test",
                "test_primary.py",
                "--regression",
                "test_other.js",
                flag,
            ],
            &[],
        );
        failure.expect("blocked", 2);
        assert!(failure.text.contains("same runtime"));
    }
    assert!(!repo.state.exists());
}

#[test]
fn provider_reservation_outlives_a_torn_or_completed_task_launcher_removal() {
    let r = Repo::new();
    let done = r.fix();
    let file = r.state.join(format!("{}.nymcode", done.task()));
    let original = fs::read(&file).unwrap();
    let mut frames = vec![split(&original)[0].to_vec()];
    let launcher = "c".repeat(32);
    let model = "d".repeat(32);
    let active = "a".repeat(32);
    let lease = json!({"event":"launcher","lease":{"effect":launcher,"request":"2".repeat(64),"engine":"3".repeat(64)}});
    append(&mut frames, lease.clone());
    let request = |verb, effect: &str| {
        json!({"event":"intent","operation":verb,"effect":effect,
        "revision":done.receipt()["base"],"request":"1".repeat(64)})
    };
    let close = json!({"event":"retired","effect":launcher});
    let verify = |data: Vec<u8>| {
        fs::write(&file, &data).unwrap();
        let result = r.run(&["recover", done.task()], &[]);
        result.expect("unresolved", 6);
        assert_eq!(fs::read(&file).unwrap(), data);
        result.last()["result"].clone()
    };
    let reject = |at: &Vec<Vec<u8>>, row: Value| {
        let mut bad = at.clone();
        append(&mut bad, row);
        assert!(verify(bad.concat()).is_null());
    };
    let mut duplicate = request("guest", &active);
    duplicate["engine"] = json!("3".repeat(64));
    for invalid in [
        duplicate,
        lease.clone(),
        request("guest", &launcher),
        request("guest_group", &active),
        json!({"event":"retired","effect":model}),
    ] {
        reject(&frames, invalid);
    }
    append(&mut frames, request("guest", &active));
    reject(&frames, close.clone());
    append(
        &mut frames,
        json!({"event":"settled","effect":active,"outcome":"observed"}),
    );
    let stopped = verify(frames.concat());
    assert_eq!(stopped["launcher"], launcher);
    assert!(stopped["pending"].is_null());
    let mut paid = request("bedrock", &model);
    paid["reservation"] =
        json!({"budget_id":"demo","committed_before_microusd":0,"reserved_microusd":4100});
    append(&mut frames, paid);
    let both = verify(frames.concat());
    assert_eq!(both["launcher"], launcher);
    assert_eq!(both["pending"]["effect"], model);
    assert_eq!(both["pending"]["reserved_microusd"], 4100);
    assert_eq!(both["events"][1]["effect"], launcher);
    append(&mut frames, close.clone());
    let mut cut = frames.concat();
    cut.pop();
    let torn = verify(cut);
    assert_eq!(torn["state"], "truncated");
    assert_eq!(torn["launcher"], launcher);
    assert_eq!(torn["pending"]["effect"], model);
    let released = verify(frames.concat());
    assert!(released["launcher"].is_null());
    assert_eq!(released["events"][5]["kind"], "retired");
    assert_eq!(released["pending"], both["pending"]);
    assert_eq!(released["effects_replayed"], 0);
    assert_eq!(released["grants_restored"], 0);
    reject(&frames, close);
    reject(&frames, lease);
    append(
        &mut frames,
        json!({"event":"settled","effect":model,"outcome":"ok",
                      "estimate":{"input":1,"output":1,"estimated_microusd":1}}),
    );
    reject(&frames, request("guest", &"b".repeat(32)));
    assert_eq!(r.source(), SRC);
}

#[test]
fn a_repaired_fork_still_depends_on_the_restored_attempts_check_record() {
    let r = Repo::new();
    let original = r.fix();
    let mut extended: Value =
        serde_json::from_slice(&fs::read(r.work.join("cases.json")).unwrap()).unwrap();
    extended["cases"].as_array_mut().unwrap().push(json!({
        "name":"make label private","path":"src/view.ts",
        "literal":"export const label","before":1,"after":0
    }));
    r.write("fork.json", extended.to_string());
    let child = r.run(
        &[
            "fix",
            "Keep Gray on the private label",
            "--fork",
            original.task(),
            "--provider",
            "session",
            "--scope",
            "src",
            "--contract",
            "fork.json",
        ],
        &[
            inspect("src/view.ts"),
            change("r1", "s1", "export const label", "const label"),
        ],
    );
    child.expect("verified", 0);
    assert!(child.receipt().get("restored").is_none());
    let path = r.state.join(format!("{}.nymcode", child.task()));
    let body = fs::read(&path).unwrap();
    let frames = split(&body);
    for change in [false, true] {
        let mut matches = 0;
        let mut out = vec![frames[0].to_vec()];
        for frame in &frames[1..] {
            let mut row: Value = serde_json::from_slice(&frame[44..frame.len() - 4]).unwrap();
            // Keep the delivery and the final check intact. Only change
            // the observation ID on the superseded, restored revision.
            if row["event"] == "check" && row["revision"] == original.revision() {
                matches += 1;
                if change {
                    row["evidence"] = json!("0".repeat(64));
                }
            }
            append(&mut out, row);
        }
        assert_eq!(matches, 1);
        fs::write(&path, out.concat()).unwrap();
        let review = r.run(&["review", child.task()], &[]);
        if change {
            review.expect("unresolved", 6);
            r.run(&["recover", child.task()], &[])
                .expect("unresolved", 6);
        } else {
            review.expect("verified", 0);
        }
    }
    r.run(&["review", original.task()], &[])
        .expect("verified", 0);
}

#[test]
fn prepared_receipt_needs_a_unique_tag_and_complete_body() {
    let r = Repo::new();
    let done = r.fix();
    let task = done.task();
    let file = r.state.join(format!("{task}.nymcode"));
    let original = fs::read(&file).unwrap();
    let frames = split(&original);
    let body = |i: usize| std::str::from_utf8(&frames[i][44..frames[i].len() - 4]).unwrap();
    let index = frames.len() - 2;
    let prepared = body(index);
    let receipt = prepared
        .strip_prefix(r#"{"event":"prepared","receipt":"#)
        .unwrap()
        .strip_suffix('}')
        .unwrap();
    let replay = |body: &str| {
        let mut parts: Vec<_> = frames[..index].iter().map(|p| p.to_vec()).collect();
        append_body(&mut parts, body.as_bytes());
        let delivery = frames.last().unwrap();
        append_body(&mut parts, &delivery[44..delivery.len() - 4]);
        fs::write(&file, parts.concat()).unwrap();
        r.run(&["recover", task], &[])
    };
    for valid in [
        prepared.to_owned(),
        format!(" \t\n{prepared}\r\n"),
        format!(r#"{{ "receipt": {receipt}, "event": "prepared" }}"#),
        format!(r#"{{"event":"\u0070repared","receipt":{receipt}}}"#),
    ] {
        let run = replay(&valid);
        run.expect("answered", 0);
        assert_eq!(run.last()["result"]["recorded"], "verified");
    }
    for (case, invalid) in [
        (
            "duplicate event",
            format!(r#"{{"event":"prepared","receipt":{receipt},"event":"prepared"}}"#),
        ),
        (
            "duplicate receipt",
            format!(r#"{{"event":"prepared","receipt":{receipt},"receipt":{receipt}}}"#),
        ),
        (
            "extra field",
            format!(r#"{{"event":"prepared","receipt":{receipt},"extra":false}}"#),
        ),
        (
            "wrong event",
            format!(r#"{{"event":"retired","receipt":{receipt}}}"#),
        ),
        ("missing event", format!(r#"{{"receipt":{receipt}}}"#)),
        ("array", format!(r#"["prepared",{receipt}]"#)),
        ("trailing data", format!("{prepared} false")),
        (
            "null receipt",
            r#"{"event":"prepared","receipt":null}"#.to_owned(),
        ),
        ("missing receipt", r#"{"event":"prepared"}"#.to_owned()),
    ] {
        let failed = replay(&invalid);
        assert_eq!(failed.code, 6, "{case}");
        failed.expect("unresolved", 6);
        assert!(failed.last()["result"].is_null());
    }
    assert_eq!(r.source(), SRC);
}

#[test]
fn recovery_neither_changes_the_guest_engine_nor_grants_a_provider_a_launcher() {
    let repo = Repo::new();
    let done = repo.fix();
    let file = repo.state.join(format!("{}.nymcode", done.task()));
    let original = fs::read(&file).unwrap();
    let start = split(&original)[0].to_vec();
    let engine = "5".repeat(64);
    let other = "6".repeat(64);
    let first = "d".repeat(32);
    let second = "e".repeat(32);
    let intent = |operation: &str, effect: &str, request: &str, pin: Option<&str>| {
        let mut event = json!({"event":"intent","operation":operation,"effect":effect,
            "request":request,"revision":done.receipt()["base"]});
        if let Some(pin) = pin {
            event["engine"] = json!(pin);
        }
        event
    };
    let recover = |frames: &[Vec<u8>]| {
        let bytes = frames.concat();
        fs::write(&file, &bytes).unwrap();
        let result = repo.run(&["recover", done.task()], &[]);
        result.expect("unresolved", 6);
        assert!(!result.text.contains(&engine));
        assert_eq!(fs::read(&file).unwrap(), bytes);
        result.last()["result"].clone()
    };
    for (old, next, accepted) in [
        (Some(engine.as_str()), Some(engine.as_str()), true),
        (None, None, true),
        (Some(engine.as_str()), None, false),
        (None, Some(engine.as_str()), false),
        (Some(engine.as_str()), Some(other.as_str()), false),
    ] {
        let mut frames = vec![start.clone()];
        append(&mut frames, intent("guest", &first, &"1".repeat(64), old));
        append(
            &mut frames,
            json!({"event":"settled","effect":first,"outcome":"observed"}),
        );
        append(&mut frames, intent("guest", &second, &"2".repeat(64), next));
        let info = recover(&frames);
        if accepted {
            assert_eq!(info["pending"]["effect"], second);
            assert_eq!(info["effects_replayed"], 0);
        } else {
            assert!(info.is_null());
        }
    }
    for operation in [
        "guest",
        "guest_group",
        "chatgpt",
        "local",
        "bedrock",
        "codex",
    ] {
        for pin in [engine.as_str(), "short"] {
            let mut frames = vec![start.clone()];
            append(
                &mut frames,
                intent(operation, &first, &"3".repeat(64), Some(pin)),
            );
            assert_eq!(
                !recover(&frames).is_null(),
                pin == engine && matches!(operation, "guest" | "guest_group")
            );
        }
    }
}
