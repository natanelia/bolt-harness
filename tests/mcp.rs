mod common;
use common::*;
use serde_json::{Value, json};

fn message(id: u32, method: &str, params: Value) -> Value {
    json!({"jsonrpc":"2.0","id":id,"method":method,"params":params})
}
fn rpc(c: &mut Client, id: u32, method: &str, params: Value) -> Value {
    c.send(message(id, method, params));
    let r = c.read();
    assert_eq!(r["id"], id);
    assert_eq!(r["jsonrpc"], "2.0");
    r
}
fn call(c: &mut Client, id: u32, name: &str, args: Value) -> Value {
    let r = rpc(
        c,
        id,
        "tools/call",
        json!({"name":format!("bolt_{name}"),"arguments":args}),
    );
    let text = r["result"]["content"][0]["text"]
        .as_str()
        .unwrap_or_else(|| panic!("{r}"));
    serde_json::from_str(text).unwrap()
}
fn start(repo: &Repo, scope: &str, version: &str) -> Client {
    let mut c = repo.duplex(&["mcp", scope, "src", "--contract", "cases.json"]);
    let init = rpc(
        &mut c,
        1,
        "initialize",
        json!({"protocolVersion":version,"capabilities":{},"clientInfo":{"name":"offline-tests","version":"1"}}),
    );
    assert_eq!(init["result"]["protocolVersion"], version);
    c.send(json!({"jsonrpc":"2.0","method":"notifications/initialized"}));
    c
}
fn last(r: &Value) -> &Value {
    r["events"].as_array().unwrap().last().unwrap()
}

#[test]
fn stdio_client_can_revise_the_patch_and_receive_a_sealed_result() {
    let repo = Repo::new();
    let mut c = start(&repo, "--scope", "2025-06-18");
    let offered = rpc(&mut c, 2, "tools/list", json!({}));
    let tools = offered["result"]["tools"].as_array().unwrap();
    assert_eq!(tools.len(), 6);
    for t in tools {
        assert!(t["inputSchema"]["properties"].get("op").is_none());
        assert!(
            !t["inputSchema"]["required"]
                .as_array()
                .unwrap()
                .contains(&json!("op"))
        );
    }
    let opened = call(
        &mut c,
        3,
        "start",
        json!({"goal":"Fix the label","mode":"fix"}),
    );
    assert_eq!(opened["events"][0]["event"], "plan");
    assert_eq!(last(&opened)["event"], "decision_required");
    let first = call(
        &mut c,
        4,
        "inspect",
        json!({"path":"src/view.ts","start":1,"end":0,"query":""}),
    );
    assert_eq!(first["events"][0]["result"]["span"], "s1");
    let attempt = call(
        &mut c,
        5,
        "change",
        json!({"base":"r0","edits":[{"span":"s1","old":"Grey","new":"Blue"}]}),
    );
    assert_eq!(last(&attempt)["base"], "r1");
    assert!(
        attempt["events"]
            .as_array()
            .unwrap()
            .iter()
            .any(|e| e["data"]["failures"] == json!(["new label"]))
    );
    let focus = attempt["events"]
        .as_array()
        .unwrap()
        .iter()
        .find(|e| e["op"] == "change")
        .unwrap();
    let handle = &focus["result"]["fresh"][0]["span"];
    assert_eq!(handle, "s2");
    let r = call(
        &mut c,
        7,
        "change",
        json!({"base":"r1","edits":[{"span":handle,"old":"Blue","new":"Gray"}]}),
    );
    assert_eq!(last(&r)["status"], "verified");
    assert_eq!(last(&r)["receipt"]["usage"]["decisions"], 3);
    assert!(last(&r)["receipt"]["usage"]["input_tokens"].is_null());
    assert!(
        r["events"]
            .as_array()
            .unwrap()
            .iter()
            .any(|e| e["event"] == "patch")
    );
    let next = call(
        &mut c,
        8,
        "start",
        json!({"goal":"Start a new task","mode":"ask"}),
    );
    assert!(next["rejected"].is_string());
    assert_eq!(c.close(), 0);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn read_only_clients_cannot_widen_scope_or_call_unoffered_tools() {
    let repo = Repo::new();
    let mut c = start(&repo, "--context", "2024-11-05");
    let offered = rpc(&mut c, 2, "tools/list", json!({}));
    assert_eq!(offered["result"]["tools"].as_array().unwrap().len(), 4);
    let spoof = rpc(
        &mut c,
        3,
        "tools/call",
        json!({"name":"bolt_start","arguments":{"mode":"ask","goal":"Q","base":"../"}}),
    );
    assert_eq!(spoof["error"]["code"], -32602);
    let denied = call(&mut c, 4, "start", json!({"goal":"fix","mode":"fix"}));
    assert!(denied["rejected"].is_string());
    let open = call(&mut c, 5, "start", json!({"goal":"tell me","mode":"ask"}));
    assert!(open["events"][0]["contract"].is_null());
    let rejected = call(&mut c, 6, "change", json!({"base":"r0","edits":[]}));
    assert!(rejected["rejected"].is_string());
    let invalid = rpc(
        &mut c,
        7,
        "tools/call",
        json!({"name":"bolt_inspect","arguments":{"op":"run","name":"required"}}),
    );
    assert_eq!(invalid["error"]["code"], -32602);
    let r = call(
        &mut c,
        8,
        "inspect",
        json!({"path":"src/view.ts","start":1,"end":2,"query":""}),
    );
    assert_eq!(r["events"][0]["result"]["editable"], false);
    let replay = rpc(
        &mut c,
        8,
        "tools/call",
        json!({"name":"bolt_inspect","arguments":{"path":"src/view.ts"}}),
    );
    assert!(replay["error"].is_object());
    let r = call(
        &mut c,
        9,
        "finish",
        json!({"refs":["s1"],"answer":"Check the label. Other consumers are outside the selected files."}),
    );
    assert_eq!(last(&r)["status"], "answered");
    assert_eq!(last(&r)["receipt"]["usage"]["decisions"], 2);
    assert_eq!(c.close(), 0);
}

#[test]
fn malformed_calls_are_framed_and_never_start_an_effect() {
    let repo = Repo::new();
    let mut c = repo.duplex(&["mcp", "--scope", "src"]);
    c.send_raw("invalid-json\n");
    assert_eq!(c.read()["error"]["code"], -32700);
    assert_eq!(
        rpc(&mut c, 1, "tools/list", json!({}))["error"]["code"],
        -32600
    );
    let v = rpc(
        &mut c,
        2,
        "initialize",
        json!({"protocolVersion":"unknown"}),
    );
    assert_eq!(v["result"]["protocolVersion"], "2025-11-25");
    c.send(json!({"jsonrpc":"2.0","method":"notifications/initialized"}));
    assert_eq!(rpc(&mut c, 3, "ping", json!({}))["result"], json!({}));
    let bad = rpc(
        &mut c,
        4,
        "tools/call",
        json!({"name":"shell","arguments":{"command":"unapproved"}}),
    );
    assert_eq!(bad["error"]["code"], -32602);
    assert_eq!(c.close(), 0);
    assert!(!repo.state.exists());
}

#[test]
fn disconnect_cancels_the_agent_instead_of_dispatching_an_invented_action() {
    let repo = Repo::new();
    let mut c = start(&repo, "--scope", "2025-11-25");
    let start = call(&mut c, 2, "start", json!({"goal":"fix","mode":"fix"}));
    let id = last(&start)["task"].as_str().unwrap();
    assert_eq!(c.close(), 0);
    let r = repo.run(&["review", id], &[]);
    r.expect("cancelled", 130);
    assert_eq!(r.receipt()["usage"]["edits"], 0);
    assert_eq!(r.receipt()["usage"]["decisions"], 0);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn attaching_with_edit_access_still_supports_a_read_only_question() {
    let repo = Repo::new();
    let mut c = start(&repo, "--scope", "2025-03-26");
    let start = call(&mut c, 2, "start", json!({"goal":"Q","mode":"ask"}));
    assert_eq!(start["events"][0]["selection"][0]["editable"], false);
    assert!(start["events"][0]["contract"].is_null());
    let run = call(&mut c, 3, "run", json!({"name":"required"}));
    assert!(run["rejected"].is_string());
    assert_eq!(c.close(), 0);
}

#[test]
fn explicit_connection_can_fork_a_private_proposal_but_model_arguments_cannot() {
    let repo = Repo::new();
    let failed = repo.run(
        &[FIX, &["--max-edits", "1"]].concat(),
        &[inspect("src/view.ts"), change("r0", "s1", "Grey", "Blue")],
    );
    failed.expect("failed", 1);
    let mut c = repo.duplex(&[
        "mcp",
        "--scope",
        "src",
        "--contract",
        "cases.json",
        "--from",
        failed.task(),
    ]);
    let init = rpc(
        &mut c,
        1,
        "initialize",
        json!({"protocolVersion":"2025-06-18",
        "capabilities":{},"clientInfo":{"name":"offline-tests","version":"1"}}),
    );
    assert_eq!(init["result"]["protocolVersion"], "2025-06-18");
    c.send(json!({"jsonrpc":"2.0","method":"notifications/initialized"}));
    let forged = rpc(
        &mut c,
        2,
        "tools/call",
        json!({"name":"bolt_start","arguments":{
        "goal":"Fix it","mode":"fix","from":"00000000000000000000000000000000"}}),
    );
    assert_eq!(forged["error"]["code"], -32602);
    let opened = call(
        &mut c,
        3,
        "start",
        json!({"goal":"Fix colour","mode":"fix"}),
    );
    assert_eq!(opened["events"][0]["parent"]["task"], failed.task());
    assert_eq!(last(&opened)["base"], "r1");
    let read = call(
        &mut c,
        4,
        "inspect",
        json!({"path":"src/view.ts","start":1,"end":0,"query":""}),
    );
    assert!(
        read["events"][0]["result"]["text"]
            .as_str()
            .unwrap()
            .contains("Blue")
    );
    let fixed = call(
        &mut c,
        5,
        "change",
        json!({"base":"r1","edits":[{
            "span":read["events"][0]["result"]["span"],"old":"Blue","new":"Gray"
        }]}),
    );
    assert_eq!(last(&fixed)["status"], "verified");
    assert_eq!(last(&fixed)["receipt"]["usage"]["checks"], 3);
    assert_eq!(last(&fixed)["receipt"]["usage"]["decisions"], 2);
    assert_eq!(c.close(), 0);
    assert_eq!(repo.source(), SRC);
}
