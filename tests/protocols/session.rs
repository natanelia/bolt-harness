use crate::common::*;
use serde_json::{Value, json};
use std::{fs, path::PathBuf};

fn create(repo: &Repo) -> String {
    let result = repo.run(&["session", "new"], &[]);
    result.expect("answered", 0);
    let v = &result.last()["result"];
    assert_eq!(v["schema"], "bolt.session/1");
    assert_eq!(v["turns"], 0);
    assert!(v["latest"].is_null());
    v["session"].as_str().unwrap().to_string()
}
fn file(repo: &Repo, id: &str) -> PathBuf {
    repo.state.join(format!("session-{id}.bin"))
}
fn ask(repo: &Repo, id: &str) -> Run {
    repo.run(
        &[ASK, &["--session", id]].concat(),
        &[inspect("src/view.ts"), finish()],
    )
}
fn show(repo: &Repo, id: &str) -> Value {
    let out = repo.run(&["session", id], &[]);
    out.expect("answered", 0);
    let v = &out.last()["result"];
    assert_eq!(v["session"], id);
    assert_eq!(v["current"], false);
    assert_eq!(v["grants_restored"], 0);
    assert_eq!(v["effects_replayed"], 0);
    assert_eq!(v["context_restored"], false);
    v.clone()
}

#[test]
fn session_pages_are_locators_and_never_copy_goals_or_permissions() {
    let repo = Repo::new();
    let id = create(&repo);
    let mut tasks = vec![];
    for n in 1..=15 {
        let turn = ask(&repo, &id);
        turn.expect("answered", 0);
        let plan = &turn.events[0]["session"];
        assert_eq!(plan["id"], id);
        assert_eq!(plan["turn"], n);
        assert_eq!(plan["prior"], json!(tasks.last()));
        assert_eq!(plan["grants_restored"], 0);
        assert_ne!(tasks.last().map(String::as_str), Some(turn.task()));
        tasks.push(turn.task().to_owned());
    }
    let bytes = fs::read(file(&repo, &id)).unwrap();
    assert_eq!(bytes.len(), 72 + 15 * 48);
    for forbidden in [
        "Where is the colour?",
        "view.ts",
        "Grey",
        "exported label",
        "checkout",
    ] {
        assert!(!String::from_utf8_lossy(&bytes).contains(forbidden));
    }
    let page = show(&repo, &id);
    assert_eq!(page["entries"][0], json!({"task":tasks[3],"turn":4}));
    assert_eq!(page["latest"], tasks[14]);
    assert_eq!(page["recorded"], "answered");
    assert_eq!(page["through"], 15);
    assert_eq!(page["more"], false);
    for after in [0, 10, 12, 15] {
        let page = repo.run(&["session", &id, "--after", &after.to_string()], &[]);
        page.expect("answered", 0);
        let v = &page.last()["result"];
        let rows = tasks
            .iter()
            .enumerate()
            .skip(after)
            .take(12)
            .map(|(i, t)| json!({"turn":i+1,"task":t}))
            .collect::<Vec<_>>();
        assert_eq!(v["entries"], json!(rows));
        assert_eq!(v["more"], after + 12 < tasks.len());
    }
    repo.run(&["session", &id, "--after", "16"], &[])
        .expect("blocked", 2);
    repo.run(
        &["ask", "Again", "--provider", "session", "--session", &id],
        &[],
    )
    .expect("blocked", 2);
    repo.run(&[ASK, &["--session", &id, "--no-history"]].concat(), &[])
        .expect("blocked", 2);
    assert_eq!(fs::read(file(&repo, &id)).unwrap(), bytes);
}

#[test]
fn second_writer_cannot_bypass_an_active_or_crashed_turn() {
    let repo = Repo::new();
    let id = create(&repo);
    let mut client = repo.duplex(&[ASK, &["--session", &id]].concat());
    let task = client.wait_for("decision_required")["task"]
        .as_str()
        .unwrap()
        .to_owned();
    let path = file(&repo, &id);
    let attached = fs::read(&path).unwrap();
    assert_eq!(attached.len(), 72 + 48);
    let second = ask(&repo, &id);
    second.expect("blocked", 2);
    assert_eq!(second.events.len(), 1);
    repo.run(&["session", &id], &[]).expect("unresolved", 6);
    client.child.kill().unwrap();
    client.child.wait().unwrap();
    let blocked = ask(&repo, &id);
    blocked.expect("unresolved", 6);
    assert_eq!(blocked.events.len(), 1);
    assert!(blocked.text.contains(&task));
    repo.run(&["session", &id, "--forget"], &[])
        .expect("unresolved", 6);
    assert_eq!(fs::read(&path).unwrap(), attached);
    let info = repo.run(&["recover", &task], &[]);
    info.expect("unresolved", 6);
    assert_eq!(info.last()["result"]["state"], "incomplete");
    assert_eq!(info.last()["result"]["watermark"], 1);
    assert_eq!(
        fs::read_dir(&repo.state)
            .unwrap()
            .filter_map(|f| f.ok())
            .filter(|e| e.path().extension().is_some_and(|p| p == "nymcode"))
            .count(),
        1
    );
}

#[test]
fn resumed_review_does_not_change_the_project_or_authorize_an_old_patch() {
    let repo = Repo::new();
    let session = create(&repo);
    let first = ask(&repo, &session);
    first.expect("answered", 0);
    let turn = repo.run(
        &[FIX, &["--session", &session]].concat(),
        &[inspect("src/view.ts"), change("r0", "s1", "Grey", "Gray")],
    );
    turn.expect("verified", 0);
    assert_eq!(turn.events[0]["session"]["prior"], first.task());
    assert_eq!(repo.source(), SRC);
    let before = show(&repo, &session);
    assert_eq!(before["recorded"], "verified");
    assert_eq!(before["latest"], turn.task());
    repo.write("src/view.ts", format!("{SRC}// intervening edit\n"));
    assert_eq!(show(&repo, &session), before);
    repo.run(&["review", turn.task()], &[]).expect("stale", 5);
    let again = ask(&repo, &session);
    again.expect("answered", 0);
    assert_ne!(again.receipt()["base"], first.receipt()["base"]);
    assert_eq!(again.events[0]["session"]["turn"], 3);
    assert!(repo.source().contains("intervening edit"));
}

#[test]
fn any_damaged_checkpoint_or_tail_is_held_even_after_a_prior_delivery() {
    let repo = Repo::new();
    let id = create(&repo);
    ask(&repo, &id).expect("answered", 0);
    let last = ask(&repo, &id);
    last.expect("answered", 0);
    let path = file(&repo, &id);
    let bytes = fs::read(&path).unwrap();
    for end in [0, 1, 71, 72, bytes.len() - 48, bytes.len() - 1] {
        fs::write(&path, &bytes[..end]).unwrap();
        repo.run(&["session", &id], &[]).expect("unresolved", 6);
        ask(&repo, &id).expect("unresolved", 6);
        assert_eq!(fs::read(&path).unwrap(), &bytes[..end]);
    }
    for i in [0, 5, 20, 50, 80, 119, bytes.len() - 1] {
        let mut damaged = bytes.clone();
        damaged[i] ^= 0x80;
        fs::write(&path, &damaged).unwrap();
        ask(&repo, &id).expect("unresolved", 6);
        assert_eq!(fs::read(&path).unwrap(), damaged);
    }
    fs::write(&path, &bytes).unwrap();
    let journal = repo.state.join(format!("{}.nymcode", last.task()));
    let current = fs::read(&journal).unwrap();
    fs::write(&journal, &current[..current.len() - 1]).unwrap();
    let held = repo.run(&["session", &id], &[]);
    held.expect("unresolved", 6);
    assert!(held.text.contains(last.task()));
    ask(&repo, &id).expect("unresolved", 6);
    fs::write(&journal, current).unwrap();
    assert_eq!(show(&repo, &id)["latest"], last.task());
}

#[test]
fn replay_respects_the_session_and_physical_project_identity() {
    let repo = Repo::new();
    let a = create(&repo);
    let b = create(&repo);
    ask(&repo, &a).expect("answered", 0);
    fs::copy(file(&repo, &a), file(&repo, &b)).unwrap();
    repo.run(&["session", &b], &[]).expect("unresolved", 6);
    let other = repo.outside("different");
    fs::create_dir(&other).unwrap();
    repo.run(&["session", &a, "--base", other.to_str().unwrap()], &[])
        .expect("blocked", 2);
    let moved = repo.outside("original");
    fs::rename(&repo.work, &moved).unwrap();
    fs::create_dir_all(repo.work.join("src")).unwrap();
    repo.write("src/view.ts", SRC);
    ask(&repo, &a).expect("blocked", 2);
    repo.run(&["session", &a], &[]).expect("blocked", 2);
    for unsafe_id in ["../directory", "abc", "0123456789012345678901234567890X"] {
        repo.run(&["session", unsafe_id], &[]).expect("blocked", 2);
    }
}

#[cfg(unix)]
#[test]
fn deletion_retains_the_active_tail_and_requires_a_fresh_checkpoint_preview() {
    let repo = Repo::new();
    let id = create(&repo);
    let first = ask(&repo, &id);
    let preview = || {
        let plan = repo.run(&["session", &id, "--forget"], &[]);
        plan.expect("answered", 0);
        plan.last()["result"]["confirm"]
            .as_str()
            .unwrap()
            .to_owned()
    };
    let drop_checkpoint =
        |confirm: &str| repo.run(&["session", &id, "--forget", "--confirm", confirm], &[]);
    let hold = |task: &str| {
        repo.run(&["gc", "--task", task, "--forget"], &[]).last()["result"]["tasks"][0].clone()
    };
    assert_eq!(hold(first.task())["hold"], "session checkpoint");
    let old = preview();
    let second = ask(&repo, &id);
    second.expect("answered", 0);
    assert_eq!(hold(first.task())["action"], "purge");
    assert_eq!(hold(second.task())["hold"], "session checkpoint");
    drop_checkpoint(&old).expect("blocked", 2);
    let key = preview();
    assert_ne!(key, old);
    drop_checkpoint(&key).expect("answered", 0);
    assert!(!file(&repo, &id).exists());
    assert_eq!(hold(second.task())["action"], "purge");
    for task in [first.task(), second.task()] {
        repo.run(&["review", task], &[]).expect("answered", 0);
    }
}

#[test]
fn another_valid_task_binding_does_not_belong_to_this_session() {
    use sha2::{Digest, Sha256};
    let repo = Repo::new();
    let a = create(&repo);
    let b = create(&repo);
    let first = ask(&repo, &a);
    let second = ask(&repo, &b);
    for (turn, id) in [(&first, &a), (&second, &b)] {
        turn.expect("answered", 0);
        assert_eq!(turn.receipt()["session"], json!({"id":id,"turn":1}));
    }
    // Recompute the list checksum so the receipt's independent predecessor
    // binding is the only mismatch. A list digest alone cannot establish it.
    let mut bytes = fs::read(file(&repo, &b)).unwrap();
    bytes[72..].copy_from_slice(&fs::read(file(&repo, &a)).unwrap()[72..]);
    let hash = Sha256::new()
        .chain_update(b"bolt.session-list/1")
        .chain_update(b"BHS1")
        .chain_update(b.as_bytes())
        .chain_update(&bytes[8..40])
        .chain_update(&bytes[72..])
        .chain_update(&bytes[4..8])
        .finalize();
    bytes[40..72].copy_from_slice(&hash);
    fs::write(file(&repo, &b), &bytes).unwrap();
    repo.run(&["session", &b], &[]).expect("unresolved", 6);
    ask(&repo, &b).expect("unresolved", 6);
    assert_eq!(fs::read(file(&repo, &b)).unwrap(), bytes);
    assert_eq!(show(&repo, &a)["latest"], first.task());
}

#[cfg(unix)]
#[test]
fn linked_checkpoints_cannot_be_read_or_extended() {
    use std::os::unix::fs::symlink;
    let repo = Repo::new();
    let id = create(&repo);
    let path = file(&repo, &id);
    let outside = repo.outside("unrelated");
    fs::rename(&path, &outside).unwrap();
    let before = fs::read(&outside).unwrap();
    for hard in [true, false] {
        if hard {
            fs::hard_link(&outside, &path).unwrap();
        } else {
            symlink(&outside, &path).unwrap();
        }
        ask(&repo, &id).expect("blocked", 2);
        repo.run(&["session", &id], &[]).expect("blocked", 2);
        assert_eq!(fs::read(&outside).unwrap(), before);
        fs::remove_file(&path).unwrap();
    }
}

#[test]
fn audit_replays_every_task_and_does_not_need_current_project_bytes() {
    let r = Repo::new();
    let id = create(&r);
    let audit = || r.run(&["session", &id, "--audit"], &[]);
    let empty = audit();
    empty.expect("answered", 0);
    assert_eq!(empty.last()["result"]["journals_checked"], 0);
    let first = ask(&r, &id);
    first.expect("answered", 0);
    let second = ask(&r, &id);
    let third = ask(&r, &id);
    let history = file(&r, &id);
    let checkpoint = fs::read(&history).unwrap();
    fs::remove_file(r.work.join("src/view.ts")).unwrap();
    let audited = audit();
    audited.expect("answered", 0);
    let result = &audited.last()["result"];
    assert_eq!(result["journals_checked"], 3);
    assert_eq!(result["replay"], "all");
    assert_eq!(result["latest"], third.task());
    assert_eq!(result["current"], false);
    assert_eq!(result["grants_restored"], 0);
    assert!(!audited.text.contains("Grey"));
    for task in [first.task(), second.task()] {
        let path = r.state.join(format!("{task}.nymcode"));
        let prior = fs::read(&path).unwrap();
        fs::write(&path, &prior[..prior.len() - 1]).unwrap();
        let available = show(&r, &id);
        assert_eq!(available["journals_checked"], 1);
        assert_eq!(available["replay"], "latest");
        let failed = audit();
        failed.expect("unresolved", 6);
        assert!(failed.text.contains(task));
        assert_eq!(failed.events.len(), 1);
        assert_eq!(fs::read(&history).unwrap(), checkpoint);
        fs::write(&path, prior).unwrap();
    }
    audit().expect("answered", 0);
}
