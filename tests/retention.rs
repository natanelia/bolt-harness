#![cfg(unix)]
mod common;
use common::*;
use serde_json::Value;
use std::{fs, path::PathBuf};

fn plan(r: &Repo, id: &str) -> Value {
    let gc = r.run(&["gc", "--task", id, "--forget"], &[]);
    gc.expect("answered", 0);
    assert_eq!(gc.last()["result"]["dry_run"], true);
    gc.last()["result"]["tasks"][0].clone()
}
fn remove(r: &Repo, id: &str, preview: &Value) -> Run {
    r.run(
        &[
            "gc",
            "--task",
            id,
            "--forget",
            "--confirm",
            preview["confirm"].as_str().unwrap(),
        ],
        &[],
    )
}
fn path(r: &Repo, id: &str) -> PathBuf {
    r.state.join(format!("{id}.bolt"))
}

#[test]
fn preview_is_inert_and_exact_for_history_and_review() {
    let r = Repo::new();
    let task = r.fix();
    let id = task.task();
    let log = path(&r, id);
    let before = fs::read(&log).unwrap();
    let other = r.state.join("personal");
    fs::write(&other, "preserve").unwrap();
    let initial = r.run(&["gc"], &[]);
    initial.expect("answered", 0);
    assert_eq!(initial.last()["result"]["tasks"][0]["action"], "keep");
    let early = plan(&r, id);
    assert_eq!(early["action"], "purge");
    assert_eq!(fs::read(&log).unwrap(), before);
    r.run(&["pin", id], &[]).expect("answered", 0);
    let hold = plan(&r, id);
    assert_eq!(hold["hold"], "pinned");
    assert!(hold["confirm"].is_null());
    remove(&r, id, &early).expect("blocked", 2);
    r.run(&["unpin", id], &[]).expect("answered", 0);
    r.run(
        &[
            "review",
            id,
            "--record",
            "accept",
            "--revision",
            task.revision(),
            "--review-ms",
            "1100",
        ],
        &[],
    )
    .expect("verified", 0);
    let new = plan(&r, id);
    assert_ne!(new["confirm"], early["confirm"]);
    assert_eq!(new["feedback"], true);
    remove(&r, id, &early).expect("blocked", 2);
    assert_eq!(fs::read(&log).unwrap(), before);
    remove(&r, id, &new).expect("answered", 0);
    assert!(!log.exists());
    assert!(!r.state.join(format!("{id}.review")).exists());
    assert_eq!(fs::read_to_string(other).unwrap(), "preserve");
    assert_eq!(r.source(), SRC);
    remove(&r, id, &new).expect("blocked", 2);
}

#[test]
fn active_writer_blocks_cleanup_without_a_timeout_or_revived_grant() {
    let r = Repo::new();
    let done = r.fix();
    let id = done.task();
    let initial = plan(&r, id);
    let mut client = r.duplex(ASK);
    client.wait_for("decision_required");
    remove(&r, id, &initial).expect("blocked", 2);
    r.run(&["pin", id], &[]).expect("blocked", 2);
    assert!(path(&r, id).exists());
    client.send(inspect("src/view.ts"));
    client.wait_for("decision_required");
    client.send(finish());
    client.wait_for("terminal");
    assert_eq!(client.close(), 0);
    r.run(&["pin", id], &[]).expect("answered", 0);
}

#[test]
fn keep_parent_while_child_is_live_or_cannot_be_read() {
    let r = Repo::new();
    let task = r.run(
        &[FIX, &["--max-edits", "1"]].concat(),
        &[inspect("src/view.ts"), change("r0", "s1", "Grey", "Blue")],
    );
    task.expect("failed", 1);
    let id = task.task();
    let early = plan(&r, id);
    let child = r.run(
        &[FIX, &["--from", id]].concat(),
        &[inspect("src/view.ts"), change("r1", "s1", "Blue", "Gray")],
    );
    child.expect("verified", 0);
    let protected = plan(&r, id);
    assert_eq!(protected["hold"], "private branch");
    remove(&r, id, &early).expect("blocked", 2);
    let file = path(&r, child.task());
    let data = fs::read(&file).unwrap();
    fs::write(&file, &data[..data.len() - 2]).unwrap();
    assert!(
        plan(&r, id)["hold"]
            .as_str()
            .unwrap()
            .contains("unreadable")
    );
    remove(&r, id, &early).expect("blocked", 2);
    fs::write(&file, &data).unwrap();
    remove(&r, child.task(), &plan(&r, child.task())).expect("answered", 0);
    assert!(plan(&r, id)["hold"].is_null());
}

#[test]
fn never_follow_or_delete_links_or_accept_a_changed_confirmation() {
    let r = Repo::new();
    let task = r.fix();
    let id = task.task();
    let preview = plan(&r, id);
    let note = r.state.join(format!("{id}.review"));
    let target = r.outside("keep");
    fs::write(&target, "valuable").unwrap();
    std::os::unix::fs::symlink(&target, &note).unwrap();
    assert_ne!(remove(&r, id, &preview).code, 0);
    assert!(note.is_symlink());
    assert!(path(&r, id).exists());
    assert_eq!(fs::read_to_string(target).unwrap(), "valuable");
}
