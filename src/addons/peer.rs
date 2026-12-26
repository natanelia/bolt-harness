//! The launcher selects a trusted MCP peer. The tool name and exact arguments
//! come only from a reviewed file outside the project. A model may select the
//! alias once. No execution, server discovery or network access on the host.
use super::{channel, mcp, slug};
use crate::{
    policy::Right,
    problem::{Problem, Result, Status, digest, hash_json, short, valid_hex},
    runtime::Clock,
    source,
    ui::Ui,
    wire,
};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    path::{Path, PathBuf},
    sync::{Arc, Mutex},
};

const LIMIT: usize = 16 * 1024;

#[derive(Clone)]
pub(super) struct Handle(Arc<Mutex<Option<channel::Endpoint>>>);

impl PartialEq for Handle {
    fn eq(&self, other: &Self) -> bool {
        Arc::ptr_eq(&self.0, &other.0)
    }
}

fn unavailable() -> Problem {
    Problem::blocked("MCP needs a fresh launcher connection. A call cannot be repeated.")
}

impl Handle {
    pub fn claim() -> Result<Self> {
        Ok(Self(Arc::new(Mutex::new(Some(channel::claim()?)))))
    }
    fn take(&self) -> Result<channel::Endpoint> {
        self.0
            .lock()
            .map_err(|_| unavailable())?
            .take()
            .ok_or_else(unavailable)
    }
    pub(super) fn available(&self) -> bool {
        self.0.lock().is_ok_and(|v| v.is_some())
    }
}

#[derive(clap::Args)]
pub struct Probe {
    /// Project used for managed policy checks. No project content is sent.
    #[arg(long, default_value = ".")]
    base: PathBuf,
    /// Compare a reviewed profile with the live inventory. No tool or arguments are sent.
    #[arg(long, value_name = "PROFILE")]
    mcp_server: Option<PathBuf>,
    #[arg(skip)]
    handle: Option<Handle>,
}

impl Probe {
    pub fn claim(&mut self) -> Result<()> {
        self.handle = Some(Handle::claim()?);
        Ok(())
    }

    pub fn run(self, clock: &Clock, ui: &mut Ui) -> Result<Status> {
        clock.admit_controller(false)?;
        clock.guard()?;
        clock.limits.permit(Some(&self.base), &[Right::Mcp])?;
        let selected = self
            .mcp_server
            .as_deref()
            .map(|path| Profile::open(path, &self.base, None))
            .transpose()?;
        let authorize = || {
            clock.guard()?;
            clock.limits.permit(Some(&self.base), &[Right::Mcp])?;
            if let Some((pin, profile)) = &selected {
                profile.current(&self.base, pin)?;
            }
            Ok(())
        };
        let endpoint = self.handle.ok_or_else(unavailable)?.take()?;
        let (text, result) = {
            let mut peer = channel::open(endpoint, clock, authorize)?;
            Self::inspect(&mut peer, selected.as_ref().map(|(pin, _)| pin))?
        };
        authorize()?;
        ui.answer(&text, result)
    }

    // Only the immutable binding reaches this exchange. A later agent call
    // uses a new endpoint and must repeat both checks on its own inventory.
    fn inspect(
        peer: &mut impl mcp::Transport,
        selected: Option<&Binding>,
    ) -> Result<(String, Value)> {
        let inventory = mcp::inventory(peer)?;
        if let Some(pin) = selected {
            inventory.check_pin(&pin.inventory)?;
            inventory.check_tool(&pin.tool)?;
            return Ok((
                format!(
                    "{} {} · MCP {}\nProfile    {} · {} as {}\nInventory  {}\nArguments  {}\nSelection  {}\nInventory and tool match. No tool invoked. Use a fresh connection for a task.",
                    inventory.server,
                    inventory.version,
                    inventory.protocol,
                    pin.name,
                    pin.tool,
                    pin.principal,
                    pin.inventory,
                    pin.arguments_id,
                    pin.id
                ),
                json!({"profile_matches":true,"tool_invoked":false,"selection":pin,
                    "inventory":pin.inventory,"server":inventory.server,"protocol":inventory.protocol,
                    "version":inventory.version}),
            ));
        }
        let id = inventory.id();
        let names = inventory
            .tools
            .iter()
            .map(|t| t.name.as_str())
            .collect::<Vec<_>>()
            .join(", ");
        Ok((
            format!(
                "{} {} · MCP {}\nInventory  {}\nTools      {}\nNo tool invoked. Review schemas with --json.",
                inventory.server, inventory.version, inventory.protocol, id, names
            ),
            json!({"inventory":id,"server":inventory.server,"protocol":inventory.protocol,"version":inventory.version,"tools":inventory.tools}),
        ))
    }
}

// The journal retains identity and argument digests, never the arguments,
// launcher descriptor, file path or server output.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Binding {
    name: String,
    tool: String,
    principal: String,
    inventory: String,
    arguments_id: String,
    id: String,
}

impl Binding {
    pub fn valid(&self) -> bool {
        slug(&self.name)
            && slug(&self.principal)
            && mcp::valid_name(&self.tool)
            && [&self.inventory, &self.arguments_id, &self.id]
                .iter()
                .all(|s| valid_hex(s, 64))
    }

    pub fn summary(&self, spent: bool) -> String {
        let status = if spent {
            "connection used or closed · relaunch to reconnect"
        } else {
            "one read-only call"
        };
        format!(
            "  MCP        {} · {} as {} · {status}\n             inventory {} · arguments {} · selection {}",
            self.name,
            self.tool,
            self.principal,
            short(&self.inventory),
            short(&self.arguments_id),
            short(&self.id)
        )
    }
    pub fn request(&self, task: &str, revision: &str) -> String {
        hash_json("bolt.mcp.request/1", &(task, revision, self))
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Selection {
    schema: String,
    name: String,
    tool: String,
    principal: String,
    inventory: String,
    arguments: Value,
    description: String,
    read_only: bool,
}

pub(super) struct Profile {
    path: PathBuf,
    selection: Selection,
    handle: Option<Handle>,
}

fn invalid() -> Problem {
    Problem::blocked(
        "Select a reviewed bolt.mcp/1 profile with a pinned inventory and exact read-only call.",
    )
}

impl Profile {
    pub fn open(path: &Path, root: &Path, handle: Option<Handle>) -> Result<(Binding, Self)> {
        let path = std::path::absolute(path).map_err(|_| invalid())?;
        let raw = source::trusted_text(&path, root, LIMIT)?;
        source::safe_text(&raw)?;
        let selection: Selection = wire::parse(raw.as_bytes()).map_err(|_| invalid())?;
        if selection.schema != "bolt.mcp/1"
            || !selection.read_only
            || !selection.arguments.is_object()
            || selection.description.trim().is_empty()
            || selection.description.len() > 512
        {
            return Err(invalid());
        }
        source::safe_text(&selection.description)?;
        mcp::screen(&selection.arguments, LIMIT)?;
        let binding = Binding {
            name: selection.name.clone(),
            tool: selection.tool.clone(),
            principal: selection.principal.clone(),
            inventory: selection.inventory.clone(),
            arguments_id: hash_json("bolt.mcp.arguments/1", &selection.arguments),
            id: digest("bolt.mcp.selection/1", &[raw.as_bytes()]),
        };
        if !binding.valid() {
            return Err(invalid());
        }
        Ok((
            binding,
            Self {
                path,
                selection,
                handle,
            },
        ))
    }

    pub fn current(&self, root: &Path, binding: &Binding) -> Result<()> {
        let raw = source::trusted_text(&self.path, root, LIMIT)?;
        if digest("bolt.mcp.selection/1", &[raw.as_bytes()]) != binding.id {
            return Err(super::changed());
        }
        Ok(())
    }

    pub fn catalog(&self, code_mode: bool) -> Value {
        let alias = &self.selection.name;
        let available = self.handle.as_ref().is_some_and(Handle::available);
        let example = json!({"name":alias}).to_string();
        let mut view = json!({"op":"run","name":"mcp","alias":alias,"description":self.selection.description,
            "input":example, "available":available,
            "scope":"One advisory call with the developer's fixed arguments. No other fields."});
        if available && code_mode {
            view["code"] = json!(format!("return await tools.mcp({example});"));
        }
        view
    }

    pub fn prepare(&self, args: &Value) -> Result<Call<'_>> {
        if !args.as_object().is_some_and(|o| {
            o.len() == 1 && o.get("name").and_then(Value::as_str) == Some(&self.selection.name)
        }) {
            return Err(Problem::blocked(
                "Only the selected MCP alias is accepted. No additional inputs are allowed.",
            ));
        }
        let endpoint = self.handle.as_ref().ok_or_else(unavailable)?.take()?;
        Ok(Call {
            endpoint,
            selection: &self.selection,
        })
    }
}

pub(crate) struct Call<'a> {
    endpoint: channel::Endpoint,
    selection: &'a Selection,
}

impl Call<'_> {
    pub fn run(self, clock: &Clock, authorize: impl Fn() -> Result<()>) -> Result<Value> {
        let mut peer = channel::open(self.endpoint, clock, authorize)?;
        let inventory = mcp::inventory(&mut peer)?;
        let chosen = self.selection;
        inventory.check_pin(&chosen.inventory)?;
        let outcome = mcp::call(&mut peer, &inventory, &chosen.tool, &chosen.arguments);
        if outcome.is_err() && peer.call_started() {
            return Err(Problem::recovery(
                "The MCP tool may have received a call without a usable acknowledgement. Reconcile with the selected service before any retry.",
            ));
        }
        outcome
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::addons::{Options, Plan};
    use std::fs;

    struct Service {
        sent: Vec<Value>,
        tools: Value,
    }

    impl Service {
        fn new(hints: Value) -> Self {
            Self {
                sent: vec![],
                tools: json!([{"name":"manual.find","annotations":hints,
                    "inputSchema":{"type":"object"}}]),
            }
        }

        fn inventory_id(&mut self) -> String {
            let (_, result) = Probe::inspect(self, None).unwrap();
            assert_eq!(result["tools"][0]["name"], "manual.find");
            assert!(result.get("selection").is_none());
            self.sent.clear();
            result["inventory"].as_str().unwrap().into()
        }

        fn assert_discovery_only(&self) {
            assert_eq!(self.sent.len(), 3);
            assert_eq!(self.sent[0]["method"], "initialize");
            assert_eq!(
                self.sent[1],
                json!({"jsonrpc":"2.0","method":"notifications/initialized"})
            );
            assert_eq!(
                self.sent[2],
                json!({"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}})
            );
            assert!(
                !serde_json::to_string(&self.sent)
                    .unwrap()
                    .contains("private question")
            );
        }
    }

    impl mcp::Transport for Service {
        fn send(&mut self, message: &Value) -> Result<()> {
            self.sent.push(message.clone());
            Ok(())
        }

        fn receive(&mut self) -> Result<Value> {
            match self.sent.len() {
                1 => Ok(json!({"jsonrpc":"2.0","id":1,"result":{
                    "protocolVersion":"2025-06-18","capabilities":{"tools":{}},
                    "serverInfo":{"name":"manual","version":"1"}}})),
                3 => Ok(json!({"jsonrpc":"2.0","id":2,"result":{"tools":self.tools}})),
                _ => panic!("Profile preflight must never invoke tools"),
            }
        }
    }

    #[test]
    fn live_probe_compares_the_profile_without_sending_or_disclosing_arguments() {
        let mut service = Service::new(json!({"readOnlyHint":true}));
        let dir = tempfile::tempdir().unwrap();
        let project = dir.path().join("project");
        fs::create_dir(&project).unwrap();
        let path = dir.path().join("manual.json");
        let profile = json!({
            "schema":"bolt.mcp/1","name":"docs","tool":"manual.find","principal":"sample-user",
            "description":"Find a page.","arguments":{"query":"private question"},
            "inventory":service.inventory_id(),"read_only":true
        });
        fs::write(&path, profile.to_string()).unwrap();
        let (pin, selected) = Profile::open(&path, &project, None).unwrap();
        selected.current(&project, &pin).unwrap();
        let (text, match_result) = Probe::inspect(&mut service, Some(&pin)).unwrap();
        service.assert_discovery_only();
        assert_eq!(match_result["profile_matches"], true);
        assert_eq!(match_result["tool_invoked"], false);
        assert_eq!(match_result["selection"], json!(pin));
        assert_eq!(match_result["inventory"], profile["inventory"]);
        assert!(text.contains(&pin.id) && text.contains(&pin.arguments_id));
        assert!(!text.contains("private question"));
        assert!(!match_result.to_string().contains("private question"));
        fs::write(&path, format!("{profile}\n")).unwrap();
        assert!(selected.current(&project, &pin).is_err());
    }

    #[test]
    fn changed_inventory_absent_tool_or_negative_hints_block_the_probe_without_a_call() {
        for (annotations, name, drift) in [
            (json!({}), "manual.find", true),
            (json!({}), "manual.other", false),
            (json!({"readOnlyHint":false}), "manual.find", false),
            (json!({"destructiveHint":true}), "manual.find", false),
        ] {
            let mut service = Service::new(annotations);
            let pin = Binding {
                name: "docs".into(),
                principal: "sample-user".into(),
                tool: name.into(),
                inventory: service.inventory_id(),
                arguments_id: "1".repeat(64),
                id: "2".repeat(64),
            };
            if drift {
                service.tools[0]["description"] = json!("Updated description.");
            }
            let error = Probe::inspect(&mut service, Some(&pin)).unwrap_err();
            assert_eq!(error.status, Status::Blocked);
            service.assert_discovery_only();
        }
    }

    #[test]
    fn spent_connection_changes_only_the_live_chat_summary() {
        let plan = Plan {
            mcp: Some(Box::new(Binding {
                name: "docs".into(),
                principal: "sample-user".into(),
                tool: "manual.find".into(),
                inventory: "0".repeat(64),
                arguments_id: "1".repeat(64),
                id: "2".repeat(64),
            })),
            ..Default::default()
        };
        let options = Options {
            handle: Some(Handle(Arc::new(Mutex::new(None)))),
            pinned: Some(Box::new(plan.clone())),
            ..Default::default()
        };
        let chat = options.summary().unwrap();
        assert!(chat.contains("relaunch to reconnect"));
        assert!(!chat.contains("one read-only call"));
        assert!(plan.summary().contains("one read-only call"));
    }
}
