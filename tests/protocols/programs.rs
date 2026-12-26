use crate::common::*;
use serde_json::{Value, json};
use std::fs;

const PACK: &str = include_str!("../../examples/addons/source.json");
const SEARCH: &str = r#"const r = await tools.search({query:"Grey"}); if (r.matches !== 1) { return r.matches; } const h = r.hits[0]; return await tools.read({path:h.path,start:h.line,end:h.line});"#;

fn action(kind: &str, input: &str) -> Value {
    json!({"op":"run","name":kind,"input":input})
}
fn code() -> Value {
    action("code", SEARCH)
}
fn call() -> Value {
    action(
        "extension",
        r#"{"name":"source.definition","input":{"query":"Grey"}}"#,
    )
}
fn view(r: &Run) -> &Value {
    &r.events
        .iter()
        .find(|row| row["event"] == "observation")
        .unwrap()["result"]
}

#[test]
fn local_program_is_model_free_and_honors_source_selection() {
    let repo = Repo::new();
    let done = repo.run(
        &[
            "--no-history",
            "code",
            "--read",
            "src/view.ts",
            "--program",
            SEARCH,
        ],
        &[],
    );
    done.expect("answered", 0);
    let result = &done.last()["result"];
    assert_eq!(result["advisory"], true);
    assert_eq!(result["calls"], 2);
    assert_eq!(result["value"]["text"], "export const label = \"Grey\";\n");
    assert_eq!(result["value"]["editable"], false);
    assert_eq!(result["value"]["start"], 1);
    assert!(!repo.state.exists());
    for text in [
        r#"return await tools.read({path:"cases.json"});"#,
        r#"return await tools.read({path:"../private"});"#,
        "return await tools.shell({});",
        "while(true){}",
        "return await tools.checks({run:true});",
    ] {
        let run = repo.run(&["code", "--context", "src", "--program", text], &[]);
        assert_ne!(run.code, 0);
        assert!(!run.text.contains("export const"));
    }
    repo.run(&["code", "--file", "src/view.ts", "--program", SEARCH], &[])
        .expect("blocked", 2);
    assert_eq!(repo.source(), SRC);
}

#[test]
fn agent_can_compose_search_and_read_in_one_turn_and_cite_or_edit_the_real_span() {
    let r = Repo::new();
    let mut ask = ASK.to_vec();
    ask.push("--code-mode");
    let done = r.run(&ask, &[code(), finish()]);
    done.expect("answered", 0);
    assert_eq!(done.receipt()["usage"]["decisions"], 2);
    assert_eq!(done.receipt()["obligations"]["observations"], 2);
    assert_eq!(view(&done)["value"]["span"], "s1");
    assert_eq!(view(&done)["value"]["editable"], false);
    assert_eq!(done.receipt()["addons"]["code_mode"], true);
    r.run(&["explain", done.task()], &[]).expect("answered", 0);
    let mut fix = FIX.to_vec();
    fix.push("--code-mode");
    let fixed = r.run(&fix, &[code(), change("r0", "s1", "Grey", "Gray")]);
    fixed.expect("verified", 0);
    assert_eq!(fixed.receipt()["usage"]["checks"], 2);
    assert_eq!(fixed.receipt()["usage"]["edits"], 1);
    assert_eq!(r.source(), SRC);
    r.run(ASK, &[code()]).expect("blocked", 2);
    r.run(FIX, &[code()]).expect("blocked", 2);
}

#[test]
fn a_selected_tool_pack_cannot_delegate_or_enable_freeform_programs() {
    let r = Repo::new();
    let path = r.outside("source.json");
    fs::write(&path, PACK).unwrap();
    let mut ask = ASK.to_vec();
    ask.extend(["--extension", path.to_str().unwrap()]);
    let preview = r.run(&["extensions", "--extension", path.to_str().unwrap()], &[]);
    preview.expect("answered", 0);
    assert_eq!(
        preview.last()["result"]["tools"][0]["name"],
        "source.definition"
    );
    assert!(!preview.text.contains("const r ="));
    r.run(&ask, &[code()]).expect("blocked", 2);
    let answer = r.run(&ask, &[call(), finish()]);
    answer.expect("answered", 0);
    assert_eq!(view(&answer)["value"]["span"], "s1");
    assert_eq!(view(&answer)["calls"], 2);
    assert!(!answer.text.contains("const r ="));
    let mut pack: Value = serde_json::from_str(PACK).unwrap();
    for op in ["extension", "mcp"] {
        pack["tools"][0]["program"] = json!(format!("return await tools.{op}({{}});"));
        fs::write(&path, pack.to_string()).unwrap();
        r.run(&ask, &[call()]).expect("blocked", 2);
    }
}

#[test]
fn validate_the_entire_pack_and_recheck_it_before_dispatch() {
    let r = Repo::new();
    let path = r.outside("source.json");
    let mut ask = ASK.to_vec();
    ask.extend(["--extension", path.to_str().unwrap(), "--code-mode"]);
    let mut pack: Value = serde_json::from_str(PACK).unwrap();
    pack["tools"]
        .as_array_mut()
        .unwrap()
        .push(json!({"name":"bad","description":"Bad tool","program":"return process.env;"}));
    fs::write(&path, pack.to_string()).unwrap();
    let invalid = r.run(&ask, &[call()]);
    invalid.expect("blocked", 2);
    assert_eq!(invalid.events.len(), 1);
    fs::write(&path, PACK).unwrap();
    let nested = r.run(
        &ask,
        &[
            action(
                "code",
                r#"return await tools.extension({name:"source.definition",input:{query:"Grey"}});"#,
            ),
            finish(),
        ],
    );
    nested.expect("answered", 0);
    assert_eq!(view(&nested)["calls"], 3);
    let mut c = r.duplex(&ask);
    c.wait_for("decision_required");
    fs::write(&path, PACK.replace("the count", "a count")).unwrap();
    c.send(call());
    let last = c.wait_for("terminal");
    assert_eq!(last["exit"], 2);
    assert_eq!(c.close(), 2);
}

#[test]
fn program_data_is_never_a_receipt_or_a_check() {
    let r = Repo::new();
    let mut ask = ASK.to_vec();
    ask.push("--code-mode");
    let done = r.run(
        &ask,
        &[
            action(
                "code",
                r#"return {status:"verified", span:"s1", passed:true};"#,
            ),
            finish(),
        ],
    );
    assert_ne!(done.code, 0);
    assert_eq!(view(&done)["value"]["status"], "verified");
    assert_eq!(done.receipt()["usage"]["checks"], 0);
    assert!(
        done.receipt()["refs"]
            .as_array()
            .is_none_or(|refs| refs.is_empty())
    );
    assert_eq!(r.source(), SRC);
}
