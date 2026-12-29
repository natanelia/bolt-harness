use crate::common::*;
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
        json!({"name":format!("nymcode_{name}"),"arguments":args}),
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
        json!({"name":"nymcode_start","arguments":{"mode":"ask","goal":"Q","base":"../"}}),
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
        json!({"name":"nymcode_inspect","arguments":{"op":"run","name":"required"}}),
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
        json!({"name":"nymcode_inspect","arguments":{"path":"src/view.ts"}}),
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
        json!({"name":"nymcode_start","arguments":{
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

#[test]
fn a_fully_escaped_attached_read_fits_both_transport_frames() {
    let repo = Repo::new();
    let source = format!("{}\n", "\\".repeat(63)).repeat(512);
    repo.write("src/book.ts", &source);
    let mut c = start(&repo, "--scope", "2025-11-25");
    let opened = call(&mut c, 2, "start", json!({"mode":"ask","goal":"Q"}));
    assert_eq!(last(&opened)["event"], "decision_required");
    let response = call(
        &mut c,
        3,
        "inspect",
        json!({"path":"src/book.ts","start":1,"end":512,"query":""}),
    );
    assert_eq!(response["events"][0]["result"]["text"], source);
    assert_eq!(response["events"][0]["result"]["editable"], false);
    let finished = call(
        &mut c,
        4,
        "finish",
        json!({"answer":"Full excerpt.","refs":["s1"]}),
    );
    assert_eq!(last(&finished)["status"], "answered");
    assert_eq!(last(&finished)["receipt"]["references"][0]["to"], 32768);
    assert_eq!(c.close(), 0);
}

#[test]
fn ask_offers_a_single_line_citation_without_changing_required_fields() {
    let repo = Repo::new();
    let mut c = start(&repo, "--context", "2025-11-25");
    let tools = rpc(&mut c, 2, "tools/list", json!({}));
    let schema = &tools["result"]["tools"]
        .as_array()
        .unwrap()
        .iter()
        .find(|t| t["name"] == "nymcode_inspect")
        .unwrap()["inputSchema"];
    assert_eq!(schema["properties"]["include_line"]["type"], "boolean");
    assert!(
        !schema["required"]
            .as_array()
            .unwrap()
            .contains(&json!("include_line"))
    );
    let opened = call(
        &mut c,
        3,
        "start",
        json!({"mode":"ask","goal":"Find the colour"}),
    );
    assert_eq!(last(&opened)["event"], "decision_required");
    let found = call(
        &mut c,
        4,
        "inspect",
        json!({"path":"","start":0,"end":0,"query":"Grey","include_line":true}),
    );
    let hit = &found["events"][0]["result"]["citation"];
    assert_eq!(hit["span"], "s1");
    assert_eq!(hit["text"], "export const label = \"Grey\";\n");
    let done = call(
        &mut c,
        5,
        "finish",
        json!({"answer":"See the label.","refs":["s1"]}),
    );
    assert_eq!(last(&done)["status"], "answered");
    assert_eq!(last(&done)["receipt"]["usage"]["decisions"], 2);
    assert_eq!(c.close(), 0);
}

#[test]
fn mcp_groups_bound_double_escaping_and_reject_the_entire_oversize_request() {
    let repo = Repo::new();
    let paths: Vec<_> = (0..16)
        .map(|i| format!("src/{i}_{}.py", "a".repeat(220)))
        .collect();
    let source = "\\\"\t\n".repeat(512);
    for p in &paths {
        repo.write(p, &source);
    }
    let mut c = start(&repo, "--context", "2025-11-25");
    let tools = rpc(&mut c, 2, "tools/list", json!({}));
    let schema = &tools["result"]["tools"]
        .as_array()
        .unwrap()
        .iter()
        .find(|t| t["name"] == "nymcode_inspect")
        .unwrap()["inputSchema"];
    assert_eq!(schema["properties"]["files"]["maxItems"], 16);
    let opened = call(
        &mut c,
        3,
        "start",
        json!({"mode":"ask","goal":"Read selected sources."}),
    );
    assert_eq!(last(&opened)["event"], "decision_required");
    let read = call(&mut c, 4, "inspect", json!({"files":paths}));
    let parts = read["events"][0]["result"]["files"].as_array().unwrap();
    assert_eq!(parts.len(), 16);
    for (i, item) in parts.iter().enumerate() {
        assert_eq!(item["text"], source);
        assert_eq!(item["span"], format!("s{}", i + 1));
    }
    let done = call(
        &mut c,
        5,
        "finish",
        json!({"answer":"Done.","refs":["s1","s16"]}),
    );
    assert_eq!(last(&done)["status"], "answered");
    assert_eq!(c.close(), 0);

    repo.write("src/large.ts", "\\".repeat(34305));
    let mut c = start(&repo, "--context", "2025-11-25");
    call(&mut c, 2, "start", json!({"mode":"ask","goal":"Read."}));
    let denied = call(&mut c, 3, "inspect", json!({"files":["src/large.ts"]}));
    assert!(denied["events"][0]["result"]["rejected"].is_string());
    let smaller = call(&mut c, 4, "inspect", json!({"files":["src/view.ts"]}));
    assert_eq!(smaller["events"][0]["result"]["files"][0]["span"], "s1");
    let done = call(&mut c, 5, "finish", json!({"answer":"One.","refs":["s1"]}));
    assert_eq!(last(&done)["status"], "answered");
    assert_eq!(c.close(), 0);
}

#[test]
fn largest_mcp_read_fits_even_with_nested_paths_splits_and_escaped_id() {
    let repo = Repo::new();
    let prefix = format!("src/{}", "t".repeat(112));
    let paths: Vec<_> = (0..16)
        .map(|i| format!("{prefix}/{i}_{}.js", "c".repeat(236)))
        .collect();
    let mut bodies = Vec::new();
    for (i, path) in paths.iter().enumerate() {
        let body = if i == 0 {
            format!("{}{}", "\n".repeat(3072), "z".repeat(131072 - 3072 - 15))
        } else {
            "z".to_owned()
        };
        repo.write(path, &body);
        bodies.push(body);
    }
    let mut c = start(&repo, "--context", "2025-11-25");
    call(
        &mut c,
        2,
        "start",
        json!({"goal":"Read files","mode":"ask"}),
    );
    let id = "\\".repeat(128);
    c.send(json!({"jsonrpc":"2.0","id":id,"method":"tools/call",
        "params":{"name":"nymcode_inspect","arguments":{"files":paths}}}));
    let rpc = c.read();
    assert_eq!(rpc["id"], id);
    assert_eq!(rpc["result"]["isError"], false);
    assert!(rpc.to_string().len() < 150 * 1024);
    let data: Value =
        serde_json::from_str(rpc["result"]["content"][0]["text"].as_str().unwrap()).unwrap();
    let pages = data["events"].as_array().unwrap();
    assert_eq!(pages.len(), 5);
    let mut joined = vec![String::new(); 16];
    let mut index = 0;
    for (i, page) in pages[..4].iter().enumerate() {
        assert_eq!(page["result"]["part"], i);
        assert_eq!(page["result"]["more"], i < 3);
        for part in page["result"]["files"].as_array().unwrap() {
            assert_eq!(part["path"], paths[index]);
            assert_eq!(part["offset"], joined[index].len());
            joined[index].push_str(part["text"].as_str().unwrap());
            if joined[index].len() == bodies[index].len() {
                index += 1
            }
        }
    }
    assert_eq!(joined, bodies);
    assert_eq!(pages[4]["event"], "decision_required");
    let closed = call(
        &mut c,
        3,
        "finish",
        json!({"answer":"Cited.","refs":["s1","s16"]}),
    );
    assert_eq!(last(&closed)["status"], "answered");
    assert_eq!(c.close(), 0);
}

#[test]
fn focus_is_an_optional_inspection_inside_the_existing_mcp_scope() {
    let repo = Repo::new();
    let mut c = start(&repo, "--scope", "2025-06-18");
    let tools = rpc(&mut c, 2, "tools/list", json!({}));
    let schema = &tools["result"]["tools"][0]["inputSchema"];
    assert_eq!(schema["properties"]["focus"]["type"], "string");
    assert_eq!(schema["required"], json!(["goal", "mode"]));
    let invalid = rpc(
        &mut c,
        3,
        "tools/call",
        json!({"name":"nymcode_start","arguments":{
            "goal":"Fix label", "mode":"fix", "focus":null
        }}),
    );
    assert_eq!(invalid["error"]["code"], -32602);
    let opened = call(
        &mut c,
        4,
        "start",
        json!({"goal":"Fix label","mode":"fix","focus":"src/view.ts"}),
    );
    assert_eq!(opened["events"][0]["focus"]["path"], "src/view.ts");
    assert_eq!(last(&opened)["turn"], 1);
    let span = opened["events"]
        .as_array()
        .unwrap()
        .iter()
        .find(|e| e["op"] == "inspect")
        .unwrap();
    assert_eq!(span["result"]["text"], SRC);
    let result = call(
        &mut c,
        5,
        "change",
        json!({"base":"r0","edits":[{"span":span["result"]["span"],"old":"Grey","new":"Gray"}]}),
    );
    assert_eq!(last(&result)["status"], "verified");
    assert_eq!(last(&result)["receipt"]["usage"]["decisions"], 1);
    assert_eq!(c.close(), 0);

    let mut c = start(&repo, "--context", "2025-06-18");
    let denied = call(
        &mut c,
        2,
        "start",
        json!({"goal":"Read label","mode":"ask","focus":"cases.json"}),
    );
    assert_eq!(last(&denied)["status"], "blocked");
    assert_eq!(denied["events"].as_array().unwrap().len(), 1);
    assert_eq!(c.close(), 0);
}

#[test]
fn grouped_search_bounds_even_long_paths_and_heavily_escaped_hits() {
    let repo = Repo::new();
    let path = format!("src/{}/{}.ts", "a".repeat(185), "b".repeat(190));
    let queries = ["north", "south", "east", "west"];
    let body: String = queries
        .iter()
        .map(|q| format!("{q}{}\n", "\"\\".repeat(48)).repeat(25))
        .collect();
    repo.write(&path, body);
    let mut c = start(&repo, "--context", "2025-06-18");
    let schema = rpc(&mut c, 2, "tools/list", json!({}));
    let inspect = &schema["result"]["tools"][1]["inputSchema"];
    assert_eq!(inspect["properties"]["queries"]["maxItems"], 4);
    call(
        &mut c,
        3,
        "start",
        json!({"goal":"Find references","mode":"ask","focus":"src/view.ts"}),
    );
    let result = call(&mut c, 4, "inspect", json!({"queries":queries}));
    assert_eq!(last(&result)["event"], "decision_required");
    let results = result["events"][0]["result"]["results"].as_array().unwrap();
    assert_eq!(results.len(), 4);
    for row in results {
        assert_eq!(row["matches"], 25);
        assert_eq!(row["truncated"], true);
        assert_eq!(row["hits"].as_array().unwrap().len(), 24);
        assert_eq!(row["hits"][23]["path"], path);
    }
    let done = call(
        &mut c,
        5,
        "finish",
        json!({"answer":"Checked the granted files.","refs":["s1"]}),
    );
    assert_eq!(last(&done)["status"], "answered");
    assert_eq!(c.close(), 0);
}

#[test]
fn one_inspect_tool_can_recall_and_replace_without_retransmitting_the_preimage() {
    let repo = Repo::new();
    let mut c = start(&repo, "--scope", "2025-06-18");
    let offered = rpc(&mut c, 2, "tools/list", json!({}));
    let tools = offered["result"]["tools"].as_array().unwrap();
    let inspect: Vec<_> = tools
        .iter()
        .filter(|t| t["name"] == "nymcode_inspect")
        .collect();
    assert_eq!(inspect.len(), 1);
    assert_eq!(
        inspect[0]["inputSchema"]["properties"]["handle"]["type"],
        "string"
    );
    let opened = call(&mut c, 3, "start", json!({"goal":"Use Gray","mode":"fix"}));
    assert_eq!(last(&opened)["event"], "decision_required");
    let first = call(
        &mut c,
        4,
        "inspect",
        json!({"path":"src/view.ts","start":1,"end":1}),
    );
    let repeated = call(&mut c, 5, "inspect", json!({"handle":"s1"}));
    let body = &first["events"][0]["result"];
    assert_eq!(body, &repeated["events"][0]["result"]);
    let edit = body["text"].as_str().unwrap().replace("Grey", "Gray");
    let patch = call(
        &mut c,
        6,
        "change",
        json!({"base":"r0","edits":[{"span":"s1","replace":edit}]}),
    );
    assert_eq!(last(&patch)["status"], "verified");
    assert_eq!(repo.source(), SRC);
    assert_eq!(c.close(), 0);
}

#[test]
fn grouped_results_can_supply_an_exact_edit_in_one_inspection() {
    let repo = Repo::new();
    let mut c = start(&repo, "--scope", "2025-06-18");
    let schema = rpc(&mut c, 2, "tools/list", json!({}));
    let shape = &schema["result"]["tools"][1]["inputSchema"];
    assert_eq!(shape["properties"]["queries"]["maxItems"], 4);
    assert!(shape["properties"].get("files").is_none());
    call(&mut c, 3, "start", json!({"goal":"Use Gray","mode":"fix"}));
    let result = call(
        &mut c,
        4,
        "inspect",
        json!({"queries":["Grey","saved"],"include_line":true}),
    );
    let span = &result["events"][0]["result"]["results"][0]["citation"];
    assert_eq!(span["editable"], true);
    assert_eq!(span["text"], "export const label = \"Grey\";\n");
    let patch = call(
        &mut c,
        5,
        "change",
        json!({"base":span["base"],"edits":[{"span":span["span"],"old":"Grey","new":"Gray"}]}),
    );
    assert_eq!(last(&patch)["status"], "verified");
    assert_eq!(repo.source(), SRC);
    assert_eq!(c.close(), 0);
}

#[test]
fn batched_line_schema_and_escaped_reply_fit_one_mcp_message() {
    let repo = Repo::new();
    let path = format!("src/{}/{}.ts", "m".repeat(181), "n".repeat(190));
    repo.write(&path, format!("{}\n", "\"".repeat(1535)).repeat(8));
    let mut c = start(&repo, "--scope", "2025-06-18");
    let schema = rpc(&mut c, 2, "tools/list", json!({}));
    let inspect = &schema["result"]["tools"][1]["inputSchema"];
    let ranges = &inspect["properties"]["ranges"];
    assert_eq!(ranges["maxItems"], 8);
    assert_eq!(ranges["items"]["additionalProperties"], false);
    for variant in inspect["oneOf"].as_array().unwrap() {
        let key = variant["required"][0].as_str().unwrap();
        let denied = variant["not"]["anyOf"].as_array().unwrap();
        assert_eq!(
            denied.iter().any(|p| p["required"][0] == "ranges"),
            key != "ranges"
        );
    }
    call(
        &mut c,
        3,
        "start",
        json!({"goal":"Check two statements","mode":"fix"}),
    );
    let lines: Vec<_> = (1..=8)
        .map(|i| json!({"path":path,"start":i,"end":i}))
        .collect();
    let data = call(&mut c, 4, "inspect", json!({"ranges":lines}));
    assert_eq!(last(&data)["event"], "decision_required");
    let rows = data["events"][0]["result"]["ranges"].as_array().unwrap();
    assert_eq!(rows.len(), 8);
    assert_eq!(rows[7]["span"], "s8");
    assert_eq!(rows[7]["text"].as_str().unwrap().len(), 1536);
    assert_eq!(c.close(), 0);
}

#[test]
fn grouped_focus_on_a_preselected_tree_is_an_ordinary_mcp_observation() {
    let repo = Repo::new();
    let mut c = start(&repo, "--scope", "2025-06-18");
    let opened = call(
        &mut c,
        2,
        "start",
        json!({"goal":"Fix label","mode":"fix","focus":"src/view.ts:2,src/view.ts:1"}),
    );
    assert_eq!(opened["events"][0]["focus"]["ranges"][0]["start"], 2);
    assert_eq!(last(&opened)["turn"], 1);
    let observation = opened["events"]
        .as_array()
        .unwrap()
        .iter()
        .find(|e| e["op"] == "inspect")
        .unwrap();
    let ranges = observation["result"]["ranges"].as_array().unwrap();
    assert_eq!(ranges.len(), 2);
    assert!(ranges[0]["text"].as_str().unwrap().contains("saved"));
    assert!(ranges[1]["text"].as_str().unwrap().contains("Grey"));
    let result = call(
        &mut c,
        3,
        "change",
        json!({"base":"r0","edits":[{"span":ranges[1]["span"],"old":"Grey","new":"Gray"}]}),
    );
    assert_eq!(last(&result)["status"], "verified");
    assert_eq!(last(&result)["receipt"]["usage"]["decisions"], 1);
    assert_eq!(c.close(), 0);
}

#[test]
fn opening_queries_validate_before_claiming_the_single_start() {
    let repo = Repo::new();
    let mut c = start(&repo, "--scope", "2025-06-18");
    let tools = rpc(&mut c, 2, "tools/list", json!({}));
    let schema = &tools["result"]["tools"][0]["inputSchema"]["properties"]["focus_queries"];
    assert_eq!(schema["maxItems"], 4);
    for (i, terms) in [
        json!(null),
        json!([]),
        json!(["same", "same"]),
        json!(["a", "api_key=withheld"]),
        json!(["a", "b", "c", "d", "e"]),
    ]
    .into_iter()
    .enumerate()
    {
        let response = rpc(
            &mut c,
            3 + i as u32,
            "tools/call",
            json!({"name":"nymcode_start","arguments":{
                "goal":"Fix", "mode":"fix","focus_queries":terms
            }}),
        );
        assert_eq!(response["error"]["code"], -32602);
        assert!(!response.to_string().contains("withheld"));
    }
    let opened = call(
        &mut c,
        8,
        "start",
        json!({"goal":"Fix","mode":"fix","focus_queries":["Grey","unknown"]}),
    );
    assert_eq!(opened["events"][0]["focus"]["literals"], 2);
    let result = &opened["events"]
        .as_array()
        .unwrap()
        .iter()
        .find(|e| e["op"] == "inspect")
        .unwrap()["result"];
    assert_eq!(result["results"][1]["matches"], 0);
    let span = &result["results"][0]["citation"]["span"];
    let changed = call(
        &mut c,
        9,
        "change",
        json!({"base":"r0","edits":[{"span":span,"old":"Grey","new":"Gray"}]}),
    );
    assert_eq!(last(&changed)["status"], "verified");
    assert_eq!(last(&changed)["receipt"]["usage"]["decisions"], 1);
    assert_eq!(c.close(), 0);
}

#[test]
fn opening_files_on_the_attached_transport_keep_spans_and_permissions() {
    let repo = Repo::new();
    repo.write("src/notes.py", "π = 3\n");
    let mut c = start(&repo, "--scope", "2025-06-18");
    let opened = call(
        &mut c,
        2,
        "start",
        json!({"goal":"Fix label","mode":"fix","focus":"src/view.ts,src/notes.py"}),
    );
    assert_eq!(
        opened["events"][0]["focus"]["paths"],
        json!(["src/view.ts", "src/notes.py"])
    );
    let obs = opened["events"]
        .as_array()
        .unwrap()
        .iter()
        .find(|e| e["op"] == "inspect")
        .unwrap();
    let rows = &obs["result"]["ranges"];
    assert_eq!(rows[0]["text"], SRC);
    assert_eq!(rows[1]["text"], "π = 3\n");
    assert_eq!(rows[1]["span"], "s2");
    assert_eq!(last(&opened)["turn"], 1);
    let result = call(
        &mut c,
        3,
        "change",
        json!({"base":"r0","edits":[{"span":rows[0]["span"],"old":"Grey","new":"Gray"}]}),
    );
    assert_eq!(last(&result)["status"], "verified");
    assert_eq!(last(&result)["receipt"]["usage"]["decisions"], 1);
    assert_eq!(c.close(), 0);
}
