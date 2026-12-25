use crate::common::*;
use serde_json::Value;
use std::fs;

fn ask(repo: &Repo, limit: &str) -> Run {
    repo.run(
        &[ASK, &["--pool-mib", limit]].concat(),
        &[inspect("src/view.ts"), finish()],
    )
}

fn wait(repo: &Repo, limit: &str) -> (Client, Value) {
    let mut client = repo.duplex(&[ASK, &["--pool-mib", limit]].concat());
    let plan = client.wait_for("plan");
    client.wait_for("decision_required");
    (client, plan)
}

#[test]
fn a_larger_request_cannot_override_the_smallest_existing_ceiling() {
    let repo = Repo::new();
    let (first, plan) = wait(&repo, "192");
    assert_eq!(plan["pool"]["participants_before"], 0, "{plan}");
    assert_eq!(plan["pool"]["reserved_mib"], 32);
    let (second, plan) = wait(&repo, "4096");
    assert_eq!(plan["pool"]["participants_before"], 1);
    assert_eq!(plan["pool"]["committed_before_mib"], 32);
    assert_eq!(plan["pool"]["effective_limit_mib"], 192);
    assert_eq!(plan["pool"]["safety_margin_mib"], 128);
    let blocked = ask(&repo, "4096");
    blocked.expect("exhausted", 3);
    assert_eq!(blocked.events.len(), 1);
    assert!(blocked.text.contains("2 participants"));
    // Drop kills a waiting client. Its receipt cannot be reused, and only
    // its scheduling capacity is reclaimed after process termination.
    drop(first);
    let third = ask(&repo, "4096");
    third.expect("answered", 0);
    let observed = &third.receipt()["memory"]["pool"];
    assert_eq!(observed["effective_limit_mib"], 4096);
    assert_eq!(observed["participants_before"], 1);
    assert_eq!(third.receipt()["memory"]["aggregate_enforced"], false);
    drop(second);
    let final_run = ask(&repo, "160");
    final_run.expect("answered", 0);
    assert_eq!(
        final_run.receipt()["memory"]["pool"]["participants_before"],
        0
    );
    let replay = repo.run(&["explain", third.task()], &[]);
    replay.expect("answered", 0);
    assert_eq!(&replay.receipt()["memory"]["pool"], observed);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn keep_individual_limits_and_volatile_reads_outside_the_pool() {
    let repo = Repo::new();
    repo.run(&[ASK, &["--pool-mib", "500", "--no-history"]].concat(), &[])
        .expect("blocked", 2);
    repo.run(&["read", "src/view.ts", "--pool-mib", "500"], &[])
        .expect("blocked", 2);
    assert!(!repo.state.exists());
    let normal = repo.run(ASK, &[inspect("src/view.ts"), finish()]);
    normal.expect("answered", 0);
    assert!(normal.receipt()["memory"].get("pool").is_none());
    assert!(!repo.state.join("memory-pool-v1").exists());
    ask(&repo, "159").expect("exhausted", 3);
    repo.run(
        &[ASK, &["--pool-mib", "4096", "--memory-mib", "159"]].concat(),
        &[],
    )
    .expect("exhausted", 3);
    let (one, _) = wait(&repo, "800");
    ask(&repo, "160").expect("exhausted", 3);
    drop(one);
    ask(&repo, "160").expect("answered", 0);
}

#[test]
fn reject_uncertain_files_and_busy_gate_before_any_dispatch() {
    let repo = Repo::new();
    ask(&repo, "160").expect("answered", 0);
    let folder = repo.state.join("memory-pool-v1");
    let gate = fs::File::open(folder.join("gate")).unwrap();
    gate.try_lock().unwrap();
    ask(&repo, "512").expect("exhausted", 3);
    drop(gate);
    let foreign = folder.join("unexpected");
    fs::write(&foreign, "keep me").unwrap();
    ask(&repo, "512").expect("blocked", 2);
    assert_eq!(fs::read_to_string(&foreign).unwrap(), "keep me");
    fs::remove_file(foreign).unwrap();
    let lease = folder.join(format!("{}.160.32.lease", "b".repeat(32)));
    fs::write(&lease, "keep me too").unwrap();
    ask(&repo, "512").expect("blocked", 2);
    assert_eq!(fs::read_to_string(&lease).unwrap(), "keep me too");
}

#[cfg(unix)]
#[test]
fn never_reclaim_or_lock_an_alias_to_a_user_file() {
    use std::os::unix::fs::symlink;
    let repo = Repo::new();
    ask(&repo, "160").expect("answered", 0);
    let folder = repo.state.join("memory-pool-v1");
    let target = repo.outside("empty");
    fs::write(&target, b"").unwrap();
    let lease = folder.join(format!("{}.160.32.lease", "a".repeat(32)));
    for hard in [false, true] {
        if hard {
            fs::hard_link(&target, &lease).unwrap()
        } else {
            symlink(&target, &lease).unwrap()
        }
        ask(&repo, "512").expect("blocked", 2);
        assert!(target.exists() && lease.exists());
        fs::remove_file(&lease).unwrap();
    }
    let gate = folder.join("gate");
    fs::remove_file(&gate).unwrap();
    symlink(&target, &gate).unwrap();
    ask(&repo, "512").expect("blocked", 2);
    assert!(target.exists());
}

#[test]
fn concurrent_reservations_never_exceed_a_single_margin_and_three_controllers() {
    let repo = Repo::new();
    // Warm the private state parent to separate directory initialization
    // from competition for the very first pool lease.
    repo.run(ASK, &[inspect("src/view.ts"), finish()])
        .expect("answered", 0);
    let clients: Vec<_> = (0..12)
        .map(|_| repo.duplex(&[ASK, &["--pool-mib", "224"]].concat()))
        .collect();
    let mut admitted = vec![];
    let mut seen = vec![];
    for mut client in clients {
        let event = client.read();
        if event["event"] == "plan" {
            client.wait_for("decision_required");
            seen.push(event["pool"]["committed_before_mib"].as_u64().unwrap());
            admitted.push(client);
        } else {
            assert_eq!(event["event"], "terminal", "{event}");
            assert_eq!(event["status"], "exhausted", "{event}");
            assert_eq!(client.close(), 3);
        }
    }
    assert!((1..=3).contains(&admitted.len()));
    seen.sort_unstable();
    assert_eq!(seen, [0, 32, 64][..admitted.len()]);
    while admitted.len() < 3 {
        admitted.push(wait(&repo, "224").0);
    }
    ask(&repo, "4096").expect("exhausted", 3);
    drop(admitted);
    ask(&repo, "160").expect("answered", 0);
    assert_eq!(
        fs::read_dir(repo.state.join("memory-pool-v1"))
            .unwrap()
            .count(),
        2
    );
}

#[test]
fn a_required_guest_is_reserved_before_a_runner_or_a_model_can_start() {
    let repo = Repo::new();
    repo.write("graph.py", include_str!("../fixtures/lanes/graph.py"));
    repo.write(
        "contract.json",
        include_str!("../fixtures/lanes/acceptance.json"),
    );
    repo.write(
        "delta.patch",
        include_str!("../fixtures/lanes/correct.patch"),
    );
    let run = repo.run(
        &[
            "check",
            "--file",
            "graph.py",
            "--contract",
            "contract.json",
            "--patch",
            "delta.patch",
            "--pool-mib",
            "767",
        ],
        &[],
    );
    run.expect("exhausted", 3);
    assert_eq!(run.events.len(), 1);
    assert!(run.text.contains("640 MiB plus 128 MiB"), "{}", run.text);
    assert_eq!(fs::read_dir(&repo.state).unwrap().count(), 1);
}
