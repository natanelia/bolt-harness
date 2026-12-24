mod common;
use common::*;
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
    let file = r.state.join(format!("{id}.bolt"));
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
    let file = r.state.join(format!("{id}.bolt"));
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
    let mut frame = b"BH3\0".to_vec();
    let body = serde_json::to_vec(&value).unwrap();
    frame.extend_from_slice(&(frames.len() as u32 + 1).to_le_bytes());
    frame.extend_from_slice(&(body.len() as u32).to_le_bytes());
    frame.extend_from_slice(&Sha256::digest(frames.last().unwrap()));
    frame.extend_from_slice(&body);
    frame.extend_from_slice(&crc32fast::hash(&frame).to_le_bytes());
    frames.push(frame);
}

#[test]
fn lost_acknowledgement_keeps_reservation_and_never_retries() {
    let r = Repo::new();
    let done = r.fix();
    let id = done.task();
    let file = r.state.join(format!("{id}.bolt"));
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
