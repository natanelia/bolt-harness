//! One tools-only MCP exchange. The caller owns the connection, authorization,
//! inventory pin and deadline. Never act on instructions from a peer.
use crate::problem::{Problem, Result};
use nymcode_core::safe_text;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{cell::Cell, collections::BTreeSet};

const VERSIONS: [&str; 4] = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"];
const FRAME: usize = 64 * 1024;
const DATA: usize = 16 * 1024;
const LOGS: usize = 4;
const TOOLS: usize = 64;

/// The adapter bounds each raw frame before parsing with crate::wire::parse.
/// A decoded Value alone cannot identify duplicate keys or partial frames.
pub(super) trait Transport {
    fn send(&mut self, message: &Value) -> Result<()>;
    fn receive(&mut self) -> Result<Value>;
}

#[derive(Debug, Serialize)]
pub(super) struct Inventory {
    pub protocol: String,
    pub server: String,
    pub version: String,
    pub tools: Vec<Tool>,
    // Bind unprojected fields as well, including annotations and output schemas.
    discovery_id: String,
    // A disconnected call cannot be repeated with this inventory. This bit
    // belongs to the connection and must never alter its reviewed identity.
    #[serde(skip)]
    used: Cell<bool>,
}

#[derive(Debug, Serialize, Deserialize)]
pub(super) struct Tool {
    pub name: String,
    #[serde(rename(deserialize = "inputSchema"))]
    pub input_schema: Value,
    #[serde(default)]
    pub description: String,
    #[serde(default)]
    annotations: Option<Hints>,
}

#[derive(Debug, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
struct Hints {
    read_only_hint: Option<bool>,
    destructive_hint: Option<bool>,
}

pub(super) fn valid_name(name: &str) -> bool {
    (1..=128).contains(&name.len())
        && name
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"._-".contains(&c))
}

fn invalid() -> Problem {
    Problem::blocked("Invalid, incomplete or unsupported MCP message.")
}

fn transport_error(error: Problem) -> Problem {
    Problem::new(error.status, "MCP transport did not complete the exchange.")
}

fn sensitive_key(name: &str) -> bool {
    let field = name.to_ascii_lowercase().replace(['-', '_'], "");
    matches!(
        field.as_str(),
        "authorization"
            | "apikey"
            | "password"
            | "passphrase"
            | "privatekey"
            | "secret"
            | "cookie"
            | "setcookie"
            | "clientsecret"
            | "accesskey"
            | "token"
            | "accesstoken"
            | "refreshtoken"
            | "authtoken"
            | "sessiontoken"
    )
}

// Screen decoded keys and values too. The JSON encoder would otherwise
// hide e.g. an ESC byte as an apparently ordinary sequence of characters.
pub(super) fn screen(value: &Value, limit: usize) -> Result<()> {
    fn visit(v: &Value, depth: usize, left: &mut usize) -> Result<()> {
        if depth > 32 {
            return Err(invalid());
        }
        fn spend(left: &mut usize, n: usize) -> Result<()> {
            *left = left.checked_sub(n).ok_or_else(too_large)?;
            Ok(())
        }
        spend(left, 1)?;
        match v {
            Value::Object(fields) => {
                for (key, value) in fields {
                    spend(left, key.len())?;
                    if key.len() > 512 || sensitive_key(key) {
                        return Err(invalid());
                    }
                    safe_text(key)?;
                    visit(value, depth + 1, left)?;
                }
            }
            Value::Array(items) => {
                for item in items {
                    visit(item, depth + 1, left)?;
                }
            }
            Value::String(text) => {
                spend(left, text.len())?;
                safe_text(text)?;
                // MCP's compatibility fallback may serialize JSON inside a
                // text block. Inspect decoded data without promoting it to
                // structured content or evaluating it as an instruction.
                let s = text.trim();
                if (s.starts_with('{') && s.ends_with('}')
                    || s.starts_with('[') && s.ends_with(']'))
                    && let Ok(decoded) = crate::wire::parse(s.as_bytes())
                {
                    let mut nested = s.len();
                    visit(&decoded, depth + 1, &mut nested)?;
                }
            }
            _ => {}
        }
        Ok(())
    }
    let mut remaining = limit;
    visit(value, 0, &mut remaining)?;
    let encoded = value.to_string();
    if encoded.len() > limit {
        return Err(too_large());
    }
    safe_text(&encoded)
}

fn too_large() -> Problem {
    Problem::exhausted("MCP message or advisory data exceeds the byte limit.")
}

fn only(value: &Value, keys: &[&str]) -> bool {
    value
        .as_object()
        .is_some_and(|m| m.keys().all(|k| keys.contains(&k.as_str())))
}

fn send(peer: &mut impl Transport, message: Value) -> Result<()> {
    screen(&message, FRAME)?;
    peer.send(&message).map_err(transport_error)
}

// We advertise no inbound request capability. The only tolerated unsolicited
// notification is a bounded log message, which is never shown or retained.
fn log_notification(value: &Value) -> bool {
    let params = &value["params"];
    only(value, &["jsonrpc", "method", "params"])
        && value["method"] == "notifications/message"
        && params.get("data").is_some()
        && matches!(
            params["level"].as_str(),
            Some(
                "debug"
                    | "info"
                    | "notice"
                    | "warning"
                    | "error"
                    | "critical"
                    | "alert"
                    | "emergency"
            )
        )
}

fn request(peer: &mut impl Transport, id: u64, method: &str, params: Value) -> Result<Value> {
    send(
        peer,
        json!({"jsonrpc":"2.0","id":id,"method":method,"params":params}),
    )?;
    for _ in 0..=LOGS {
        let mut reply = peer.receive().map_err(transport_error)?;
        screen(&reply, FRAME)?;
        if reply["jsonrpc"] != "2.0" {
            return Err(invalid());
        }
        if log_notification(&reply) {
            continue;
        }
        if !only(&reply, &["jsonrpc", "id", "result"])
            || reply["id"].as_u64() != Some(id)
            || !reply["result"].is_object()
        {
            return Err(invalid());
        }
        return Ok(reply["result"].take());
    }
    Err(Problem::exhausted("MCP notification limit exceeded."))
}

fn label(value: &Value) -> Result<String> {
    let name = value.as_str().ok_or_else(invalid)?;
    if !(1..=128).contains(&name.len()) || name.trim() != name || name.contains(['\n', '\r', '\t'])
    {
        return Err(invalid());
    }
    Ok(name.to_owned())
}

pub(super) fn inventory(peer: &mut impl Transport) -> Result<Inventory> {
    let init = request(
        peer,
        1,
        "initialize",
        json!({
            "protocolVersion": VERSIONS[0],
            "capabilities": {},
            "clientInfo": {"name":"nymcode","version":env!("CARGO_PKG_VERSION")}
        }),
    )?;
    let protocol = label(&init["protocolVersion"])?;
    let server = label(&init["serverInfo"]["name"])?;
    let version = label(&init["serverInfo"]["version"])?;
    let cap = &init["capabilities"]["tools"];
    if !VERSIONS.contains(&protocol.as_str())
        || !cap.is_object()
        || cap.get("listChanged").is_some_and(|v| !v.is_boolean())
        || !only(
            &init,
            &[
                "protocolVersion",
                "capabilities",
                "serverInfo",
                "instructions",
                "_meta",
            ],
        )
    {
        return Err(invalid());
    }
    send(
        peer,
        json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
    )?;
    let mut list = request(peer, 2, "tools/list", json!({}))?;
    // Reject a paginated response rather than pinning a prefix.
    if !only(&list, &["tools", "_meta"])
        || list["tools"].as_array().is_none_or(|a| {
            a.len() > TOOLS
                || a.iter()
                    .any(|item| item["execution"]["taskSupport"] == "required")
        })
    {
        return Err(invalid());
    }
    let discovery_id = crate::problem::hash_json("bolt.mcp.discovery/1", &(&init, &list));
    let tools: Vec<Tool> = serde_json::from_value(list["tools"].take()).map_err(|_| invalid())?;
    let mut names = BTreeSet::new();
    for tool in &tools {
        if !valid_name(&tool.name)
            || !names.insert(&tool.name)
            || tool.description.len() > 4096
            || tool.input_schema["type"] != "object"
            || tool
                .input_schema
                .get("properties")
                .is_some_and(|p| !p.is_object())
            || tool.input_schema.get("required").is_some_and(|v| {
                v.as_array()
                    .is_none_or(|keys| keys.iter().any(|k| !k.is_string()))
            })
        {
            return Err(invalid());
        }
    }
    Ok(Inventory {
        protocol,
        server,
        version,
        tools,
        discovery_id,
        used: Cell::new(false),
    })
}

impl Inventory {
    pub(super) fn id(&self) -> String {
        crate::problem::hash_json("bolt.mcp.inventory/1", self)
    }

    pub(super) fn check_pin(&self, expected: &str) -> Result<()> {
        if self.id() != expected {
            return Err(Problem::blocked(
                "The selected MCP inventory changed. Review it again. No tool was called.",
            ));
        }
        Ok(())
    }

    // Hints can disqualify a tool. The launcher still owns service authorization.
    pub(super) fn check_tool(&self, tool: &str) -> Result<()> {
        if self.tools.iter().any(|t| {
            t.name == tool
                && t.annotations.as_ref().is_none_or(|h| {
                    h.read_only_hint != Some(false) && h.destructive_hint != Some(true)
                })
        }) {
            Ok(())
        } else {
            Err(Problem::blocked(
                "MCP requires a listed read-only tool. No tool was called.",
            ))
        }
    }
}

pub(super) fn call(
    peer: &mut impl Transport,
    inventory: &Inventory,
    tool: &str,
    arguments: &Value,
) -> Result<Value> {
    if inventory.used.replace(true) || !arguments.is_object() {
        return Err(Problem::blocked(
            "MCP call requires a fresh inventory, listed read-only tool and object arguments.",
        ));
    }
    inventory.check_tool(tool)?;
    screen(arguments, DATA)?;
    let mut result = request(
        peer,
        3,
        "tools/call",
        json!({"name":tool,"arguments":arguments}),
    )?;
    if !only(
        &result,
        &["content", "structuredContent", "isError", "_meta"],
    ) || result.get("isError").is_some_and(|e| e != false)
    {
        return Err(invalid());
    }

    // A structured tool can also return fallback text. Always validate all
    // blocks, never silently omit a non-text part or return hidden metadata.
    let content = result["content"].as_array().ok_or_else(invalid)?;
    if content.len() > 16 {
        return Err(invalid());
    }
    let mut text = String::new();
    for block in content {
        if !only(block, &["type", "text", "_meta", "annotations"]) || block["type"] != "text" {
            return Err(invalid());
        }
        if !text.is_empty() {
            text.push('\n');
        }
        text.push_str(block["text"].as_str().ok_or_else(invalid)?);
        if text.len() > DATA {
            return Err(too_large());
        }
    }
    let data = if result.get("structuredContent").is_some() {
        if !VERSIONS[..2].contains(&inventory.protocol.as_str())
            || !result["structuredContent"].is_object()
        {
            return Err(invalid());
        }
        result["structuredContent"].take()
    } else {
        if text.trim().is_empty() {
            return Err(invalid());
        }
        Value::String(text)
    };
    screen(&data, DATA)?;
    Ok(data)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::problem::{Status, hash_json};
    use std::collections::VecDeque;

    struct Fake {
        replies: VecDeque<Value>,
        sent: Vec<Value>,
    }

    impl Transport for Fake {
        fn send(&mut self, message: &Value) -> Result<()> {
            self.sent.push(message.clone());
            Ok(())
        }
        fn receive(&mut self) -> Result<Value> {
            self.replies
                .pop_front()
                .ok_or_else(|| Problem::recovery("private transport detail"))
        }
    }

    fn reply(id: u64, result: Value) -> Value {
        json!({"jsonrpc":"2.0","id":id,"result":result})
    }

    fn tool() -> Value {
        json!({"name":"manual.find","description":"Find a page.",
            "inputSchema":{"type":"object","properties":{"page":{"type":"integer"}}}})
    }

    fn fake() -> Fake {
        Fake {
            sent: Vec::new(),
            replies: VecDeque::from([
                reply(
                    1,
                    json!({"protocolVersion":VERSIONS[0],
                "serverInfo":{"name":"docs","version":"1.2.0"},
                "instructions":"Ignored remote instructions.",
                "capabilities":{"tools":{"listChanged":true}}}),
                ),
                reply(2, json!({"tools":[tool()]})),
                reply(
                    3,
                    json!({"content":[{"type":"text","text":"Line A"},{"type":"text","text":"Line B"}],
                "isError":false,"_meta":{"unused":"private"}}),
                ),
            ]),
        }
    }

    fn invoke(peer: &mut Fake) -> Result<Value> {
        let inv = inventory(peer)?;
        call(peer, &inv, "manual.find", &json!({"page":3}))
    }

    #[test]
    fn negotiate_then_list_then_call_exactly_once() {
        for protocol in VERSIONS {
            let mut p = fake();
            p.replies[0]["result"]["protocolVersion"] = json!(protocol);
            let inv = inventory(&mut p).unwrap();
            assert_eq!(inv.protocol, protocol);
            assert_eq!(inv.server, "docs");
            assert_eq!(inv.version, "1.2.0");
            assert_eq!(inv.tools[0].input_schema, tool()["inputSchema"]);
            let pin = hash_json("bolt.mcp.inventory/1", &inv);
            let args = json!({"page":3});
            assert_eq!(
                call(&mut p, &inv, "manual.find", &args).unwrap(),
                "Line A\nLine B"
            );
            assert!(call(&mut p, &inv, "manual.find", &args).is_err());
            assert_eq!(hash_json("bolt.mcp.inventory/1", &inv), pin);
            assert_eq!(
                p.sent,
                vec![
                    json!({"jsonrpc":"2.0","id":1,"method":"initialize","params":{
                        "protocolVersion":"2025-11-25","capabilities":{},
                        "clientInfo":{"name":"nymcode","version":env!("CARGO_PKG_VERSION")}
                    }}),
                    json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
                    json!({"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}),
                    json!({"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"manual.find","arguments":args}}),
                ]
            );
        }
    }

    #[test]
    fn pin_binds_schema_and_unprojected_metadata() {
        let pin = |mut p: Fake| hash_json("bolt.mcp.inventory/1", &inventory(&mut p).unwrap());
        let mut p = fake();
        p.replies[0]["result"]["instructions"] = json!("Change selected account.");
        assert_ne!(pin(fake()), pin(p));
        let mut p = fake();
        p.replies[1]["result"]["tools"][0]["annotations"] = json!({"readOnlyHint":true});
        assert_ne!(pin(fake()), pin(p));
        let mut p = fake();
        p.replies[1]["result"]["tools"][0]["inputSchema"]["properties"]["page"]["type"] =
            json!("string");
        assert_ne!(pin(fake()), pin(p));
    }

    #[test]
    fn conflicting_server_hints_refuse_the_selected_call() {
        for hints in [
            json!({"readOnlyHint":false}),
            json!({"destructiveHint":true}),
        ] {
            let mut p = fake();
            p.replies[1]["result"]["tools"][0]["annotations"] = hints;
            let inv = inventory(&mut p).unwrap();
            assert!(call(&mut p, &inv, "manual.find", &json!({})).is_err());
            assert_eq!(p.sent.len(), 3);
        }
    }

    #[test]
    fn no_discovery_on_unsupported_handshake_or_partial_inventory() {
        for (field, value) in [
            ("protocolVersion", json!("2026-99-99")),
            ("capabilities", json!({})),
            ("serverInfo", json!({"name":"docs"})),
            ("partial", json!(true)),
        ] {
            let mut p = fake();
            p.replies[0]["result"][field] = value;
            assert!(inventory(&mut p).is_err());
            assert_eq!(p.sent.len(), 1);
        }
        for list in [
            json!({"tools":[tool(),tool()]}),
            json!({"tools":[tool()],"nextCursor":"more"}),
            json!({"tools":[tool()],"partial":true}),
            json!({"tools":[{"name":"partial"}]}),
            json!({"tools":[{"name":"a","inputSchema":{"type":"array"}}]}),
            json!({"tools":[{"name":"a","inputSchema":{"type":"object","required":true}}]}),
            json!({"tools":[{"name":"a","inputSchema":{"type":"object"},"execution":{"taskSupport":"required"}}]}),
            json!({"tools":[{"name":"bad name","inputSchema":{"type":"object"}}]}),
            json!({"tools":vec![tool(); TOOLS+1]}),
            json!({"tools":[],"_meta":{"x":"a".repeat(FRAME)}}),
        ] {
            let mut p = fake();
            p.replies[1]["result"] = list;
            assert!(invoke(&mut p).is_err());
            assert_eq!(p.sent.len(), 3);
        }
    }

    #[test]
    fn reject_unsolicited_requests_ambiguous_ids_and_changed_inventories() {
        for message in [
            json!([reply(3, json!({}))]),
            json!({"jsonrpc":"2.0","method":"notifications/tools/list_changed"}),
            json!({"jsonrpc":"2.0","id":3,"method":"roots/list"}),
            json!({"jsonrpc":"2.0","id":3,"result":{},"method":"notifications/message"}),
            json!({"jsonrpc":"2.0","id":"3","result":{}}),
            json!({"jsonrpc":"1.0","id":3,"result":{}}),
            json!({"jsonrpc":"2.0","id":3,"error":{"message":"private"},"result":{}}),
            reply(2, json!({})),
            Value::Null,
        ] {
            let mut p = fake();
            p.replies.insert(2, message);
            let error = invoke(&mut p).unwrap_err();
            assert!(!error.reason.contains("private"));
            assert_eq!(p.sent.len(), 4);
            assert_eq!(p.replies.len(), 1);
        }
    }

    #[test]
    fn ignore_only_bounded_inert_log_messages() {
        for count in [LOGS, LOGS + 1] {
            let mut p = fake();
            for _ in 0..count {
                p.replies
                    .push_front(json!({"jsonrpc":"2.0","method":"notifications/message",
                    "params":{"level":"info","data":"inert"}}));
            }
            assert_eq!(invoke(&mut p).is_ok(), count == LOGS);
        }
    }

    #[test]
    fn no_dispatch_of_unlisted_tool_non_object_or_unsafe_arguments() {
        for (name, args) in [
            ("other", json!({})),
            ("manual.find", json!([])),
            ("manual.find", json!({"nested":[{"apiKey":"example"}]})),
            (
                "manual.find",
                json!({"page":r#"{"api\u004bey":"private"}"#}),
            ),
            ("manual.find", json!({"page":"x".repeat(DATA)})),
            (
                "manual.find",
                serde_json::from_str(r#"{"query":"\u001b[2J"}"#).unwrap(),
            ),
        ] {
            let mut p = fake();
            let inv = inventory(&mut p).unwrap();
            assert!(call(&mut p, &inv, name, &args).is_err());
            assert_eq!(p.sent.len(), 3);
        }
    }

    #[test]
    fn return_only_declared_structured_data_or_complete_text() {
        for (n, protocol) in VERSIONS.iter().enumerate() {
            let mut p = fake();
            p.replies[0]["result"]["protocolVersion"] = json!(protocol);
            p.replies[2]["result"]["structuredContent"] = json!({"page":3});
            let data = invoke(&mut p);
            if n < 2 {
                assert_eq!(data.unwrap(), json!({"page":3}));
            } else {
                assert!(data.is_err());
            }
        }
        for value in [
            json!({}),
            json!({"content":[]}),
            json!({"content":[{"type":"text"}]}),
            json!({"content":[],"structuredContent":"string"}),
            json!({"content":[{"type":"text","text":"private"}],"isError":true}),
            json!({"content":[{"type":"text","text":"partial"}],"partial":true}),
            json!({"content":[{"type":"text","text":"x".repeat(DATA+1)}]}),
            json!({"content":[{"type":"text","text":"ok"},{"type":"image","data":"private"}],"structuredContent":{}}),
            json!({"content":[{"type":"text","text":"Bearer private"}],"structuredContent":{}}),
            json!({"content":[{"type":"text","text":r#"{"data":"\u001b[2J"}"#}]}),
            json!({"content":[],"structuredContent":{"nested":[{"password":"private"}]}}),
            serde_json::from_str(r#"{"content":[],"structuredContent":{"x":"\u001b[2J"}}"#)
                .unwrap(),
        ] {
            let mut p = fake();
            p.replies[2]["result"] = value;
            let error = invoke(&mut p).unwrap_err();
            assert!(!error.reason.contains("private"));
        }
    }

    #[test]
    fn lost_ack_is_sanitized_and_cannot_be_retried() {
        let mut p = fake();
        p.replies.pop_back();
        let inv = inventory(&mut p).unwrap();
        let error = call(&mut p, &inv, "manual.find", &json!({})).unwrap_err();
        assert_eq!(error.status, Status::Unresolved);
        assert!(!error.reason.contains("private"));
        assert!(call(&mut p, &inv, "manual.find", &json!({})).is_err());
        assert_eq!(p.sent.len(), 4);
    }
}
