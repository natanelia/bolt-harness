use crate::common::*;
use serde_json::{Value, json};
use std::{
    fs,
    io::{BufRead, BufReader, Write},
    process::Command,
};

const ENV: &str = "NYMCODE_MANAGED_POLICY";

fn rules(r: &Repo) -> Value {
    json!({
        "schema":"bolt.policy/1","version":1,"expires_ms":4_000_000_000_000u64,
        "projects":[r.work.canonicalize().unwrap()],"require_contract":true,
        "allow":["read","edit","session"],"seconds":40,"memory_mib":800,
        "max_edits":2,"max_decisions":4
    })
}
fn command(r: &Repo, rule: &Value, args: &[&str]) -> Command {
    let path = r.outside("policy.json");
    fs::write(&path, rule.to_string()).unwrap();
    let mut c = r.command();
    c.env(ENV, &path).args(args);
    c
}
fn run(r: &Repo, rule: &Value, args: &[&str], actions: &[Value]) -> Run {
    execute(command(r, rule, args), actions)
}

#[test]
fn local_named_calls_need_read_and_extensions_but_no_freeform_grant() {
    let r = Repo::new();
    let path = r.outside("source.json");
    fs::write(&path, include_str!("../../examples/addons/source.json")).unwrap();
    let base = [
        "code",
        "--extension",
        path.to_str().unwrap(),
        "--read",
        "src/view.ts",
    ];
    let mut named = base.to_vec();
    named.extend([
        "--call",
        "source.definition",
        "--input",
        r#"{"query":"Grey"}"#,
    ]);
    let mut wrapped = base.to_vec();
    wrapped.extend([
        "--program",
        r#"return await tools.extension({name:"source.definition",input:{query:"Grey"}});"#,
    ]);
    let mut rule = rules(&r);
    for allow in [
        json!(["extensions", "code_mode"]),
        json!(["read", "code_mode"]),
        json!(["read"]),
    ] {
        rule["allow"] = allow;
        for args in [&named, &wrapped] {
            let denied = run(&r, &rule, args, &[]);
            denied.expect("blocked", 2);
            assert!(!denied.text.contains("export const"));
        }
    }
    rule["allow"] = json!(["read", "extensions"]);
    run(&r, &rule, &named, &[]).expect("answered", 0);
    run(&r, &rule, &wrapped, &[]).expect("blocked", 2);
    rule["allow"] = json!(["read", "extensions", "code_mode"]);
    run(&r, &rule, &wrapped, &[]).expect("answered", 0);
    assert!(!r.state.exists());
    assert_eq!(r.source(), SRC);
}

#[test]
fn clamps_limits_pins_digest_and_rechecks_for_disclosure() {
    let r = Repo::new();
    let mut rule = rules(&r);
    let mut args = FIX.to_vec();
    args.extend(["--bare", "--print", "--max-decisions", "3"]);
    let done = run(
        &r,
        &rule,
        &args,
        &[inspect("src/view.ts"), change("r0", "s1", "Grey", "Gray")],
    );
    done.expect("verified", 0);
    let limits = &done.receipt()["limits"];
    assert_eq!(limits["max_changes"], 2);
    assert_eq!(limits["max_model_calls"], 3);
    assert_eq!(limits["seconds"], 40);
    assert_eq!(limits["memory_mib"], 800);
    assert_eq!(limits["bare"], true);
    assert!(limits["policy_id"].as_str().is_some_and(|s| s.len() == 64));
    let id = done.task();
    run(&r, &rule, &["review", id], &[]).expect("verified", 0);
    let out = r.outside("export");
    run(&r, &rule, &["apply", id, "--preview"], &[]).expect("answered", 0);
    run(&r, &rule, &["apply", id], &[]).expect("blocked", 2);
    let fallback = run(
        &r,
        &rule,
        &["apply", id, "--export-only", out.to_str().unwrap()],
        &[],
    );
    fallback.expect("blocked", 2);
    assert_eq!(fallback.events.len(), 1);
    assert!(!out.exists());
    run(
        &r,
        &rule,
        &["export", id, "--out", out.to_str().unwrap()],
        &[],
    )
    .expect("blocked", 2);
    assert!(!out.exists());
    r.run(&["review", id], &[]).expect("blocked", 2);
    rule["version"] = json!(2);
    rule["allow"] = json!(["read", "edit", "session", "export"]);
    for op in ["review", "revisions", "explain"] {
        let fail = run(&r, &rule, &[op, id], &[]);
        fail.expect("blocked", 2);
        assert!(!fail.text.contains("Grey"));
    }
    run(
        &r,
        &rule,
        &["export", id, "--out", out.to_str().unwrap()],
        &[],
    )
    .expect("blocked", 2);
    assert!(!out.exists());
    assert_eq!(r.source(), SRC);
}

#[test]
fn denied_before_read_or_dispatch_even_in_bare_print_mode() {
    let r = Repo::new();
    let mut rule = rules(&r);
    for args in [
        &[
            "fix",
            "change",
            "--provider",
            "session",
            "--file",
            "src/view.ts",
        ][..],
        &[
            "fix",
            "change",
            "--test",
            "test.py",
            "--provider",
            "session",
            "--file",
            "src/view.ts",
        ],
        &[
            "ask",
            "read",
            "--provider",
            "chatgpt",
            "--account",
            "named",
            "--read",
            "src/view.ts",
        ],
    ] {
        let fail = run(&r, &rule, args, &[]);
        fail.expect("blocked", 2);
        assert!(fail.text.contains("Managed policy"));
    }
    for allow in [
        json!(["session", "read"]),
        json!(["read", "edit"]),
        json!(["session", "edit"]),
    ] {
        rule["allow"] = allow;
        run(&r, &rule, FIX, &[]).expect("blocked", 2);
    }
    for args in [
        ASK,
        &["--bare", "-p", "read", "src/view.ts"],
        &["search", "--context", "src", "Grey"],
    ] {
        let fail = run(&r, &rule, args, &[]);
        fail.expect("blocked", 2);
        assert!(!fail.text.contains("saved ="));
    }
    assert!(!r.state.exists());
    for args in [&["--bare", "login", "status"][..], &["--bare", "models"]] {
        let denied = r.run(args, &[]);
        denied.expect("blocked", 2);
        assert!(denied.text.contains("--account"));
    }
    for provider in ["codex", "chatgpt"] {
        let fail = r.run(
            &[
                "--bare",
                "ask",
                "read",
                "--provider",
                provider,
                "--read",
                "src/view.ts",
            ],
            &[],
        );
        fail.expect("blocked", 2);
        assert!(fail.text.contains("--bare"));
    }
}

#[test]
fn rejects_invalid_or_repository_controlled_restrictions() {
    let r = Repo::new();
    for (key, value) in [
        ("version", json!(0)),
        ("expires_ms", json!(1)),
        ("projects", json!([])),
        ("projects", json!(["."])),
        ("allow", json!(["read", "anything"])),
        ("unknown", json!(true)),
        ("schema", json!("bolt.policy/9")),
    ] {
        let mut bad = rules(&r);
        bad[key] = value;
        run(&r, &bad, ASK, &[]).expect("blocked", 2);
    }
    let mut c = r.command();
    r.write("policy.json", rules(&r).to_string());
    c.env(ENV, r.work.join("policy.json")).args(ASK);
    execute(c, &[]).expect("blocked", 2);
    assert!(!r.state.exists());
}

#[test]
fn revocation_during_a_wait_prevents_the_next_observation() {
    let r = Repo::new();
    let mut rule = rules(&r);
    let mut child = command(&r, &rule, ASK).spawn().unwrap();
    let mut lines = BufReader::new(child.stdout.take().unwrap()).lines();
    let mut input = child.stdin.take().unwrap();
    loop {
        let v: Value = serde_json::from_str(&lines.next().unwrap().unwrap()).unwrap();
        if v["event"] == "decision_required" {
            break;
        }
        assert_ne!(v["event"], "terminal", "{v}");
    }
    rule["allow"] = json!([]);
    fs::write(r.outside("policy.json"), rule.to_string()).unwrap();
    writeln!(input, "{}", inspect("src/view.ts")).unwrap();
    drop(input);
    let remaining: Vec<_> = lines
        .map(|line| serde_json::from_str::<Value>(&line.unwrap()).unwrap())
        .collect();
    assert_eq!(child.wait().unwrap().code(), Some(2));
    assert_eq!(remaining.len(), 1, "{remaining:?}");
    assert_eq!(remaining[0]["event"], "terminal");
    assert_eq!(remaining[0]["status"], "blocked");
    assert!(!remaining[0].to_string().contains("Grey"));
}

#[test]
fn session_ids_never_restore_permissions_or_cross_a_policy_change() {
    let r = Repo::new();
    let mut rule = rules(&r);
    run(&r, &rule, &["session", "new"], &[]).expect("blocked", 2);
    assert!(!r.state.exists());
    rule["allow"] = json!(["read", "session", "retain"]);
    let setup = run(&r, &rule, &["session", "new"], &[]);
    setup.expect("answered", 0);
    let id = setup.last()["result"]["session"].as_str().unwrap();
    let args = [ASK, &["--session", id]].concat();
    let first = run(&r, &rule, &args, &[inspect("src/view.ts"), finish()]);
    first.expect("answered", 0);
    let path = r.state.join(format!("session-{id}.bin"));
    let before = fs::read(&path).unwrap();
    // Even a policy change that leaves all rights intact stops the old ID.
    rule["seconds"] = json!(35);
    run(&r, &rule, &["session", id], &[]).expect("blocked", 2);
    let wrong = run(&r, &rule, &args, &[]);
    wrong.expect("blocked", 2);
    assert_eq!(wrong.events.len(), 1);
    r.run(&["session", id], &[]).expect("blocked", 2);
    assert_eq!(fs::read(&path).unwrap(), before);
}

#[test]
fn grouped_guest_permission_does_not_grant_cross_revision_launcher_holds() {
    let r = Repo::new();
    let mut rule = rules(&r);
    rule["allow"] = json!(["read", "edit", "session", "guest", "group_launcher"]);
    let args = [FIX, &["--task-launcher", "--bare"]].concat();
    let denied = run(&r, &rule, &args, &[]);
    denied.expect("blocked", 2);
    assert!(denied.text.contains("Managed policy denied"));
    assert!(!r.state.exists());
    rule["allow"] = json!(["read", "edit", "session", "guest", "task_launcher"]);
    let non_guest = run(&r, &rule, &args, &[]);
    non_guest.expect("blocked", 2);
    assert!(non_guest.text.contains("requires guest checks"));
    assert!(!r.state.exists());
}

#[test]
fn ordinary_managed_edit_access_never_authorizes_file_removal() {
    let repo = Repo::new();
    let path = "src/obsolete.ts";
    repo.write(path, "export const gone = true;\n");
    repo.write(
        "cases.json",
        json!({"kind":"text","cases":[
            {"name":"remove","path":path,"measure":"presence","before":1,"after":0},
            {"name":"keep","path":"src/view.ts","measure":"presence","before":1,"after":1}
        ]})
        .to_string(),
    );
    let mut policy = rules(&repo);
    let args = [FIX, &["--delete", path]].concat();
    let actions = [
        inspect(path),
        json!({"op":"change","base":"r0","edits":[{"span":"s1","delete":true}]}),
    ];
    let denied = run(&repo, &policy, &args, &actions);
    denied.expect("blocked", 2);
    assert!(
        denied
            .events
            .iter()
            .all(|event| event["event"] != "decision_required")
    );
    policy["allow"]
        .as_array_mut()
        .unwrap()
        .push(json!("delete"));
    let ok = run(&repo, &policy, &args, &actions);
    ok.expect("verified", 0);
    let restricted = run(&repo, &rules(&repo), &["review", ok.task()], &[]);
    restricted.expect("blocked", 2);
    assert!(!restricted.text.contains("const gone"));
    assert!(repo.work.join(path).is_file());
}
