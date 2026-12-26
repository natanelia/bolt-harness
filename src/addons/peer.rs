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
    fn available(&self) -> bool {
        self.0.lock().is_ok_and(|v| v.is_some())
    }
}

#[derive(clap::Args)]
pub struct Probe {
    /// Project used for managed policy checks. No project content is sent.
    #[arg(long, default_value = ".")]
    base: PathBuf,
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
        let authorize = || {
            clock.guard()?;
            clock.limits.permit(Some(&self.base), &[Right::Mcp])
        };
        authorize()?;
        let endpoint = self.handle.ok_or_else(unavailable)?.take()?;
        let mut peer = channel::open(endpoint, clock, authorize)?;
        let inventory = mcp::inventory(&mut peer)?;
        authorize()?;
        let id = hash_json("bolt.mcp.inventory/1", &inventory);
        let names = inventory
            .tools
            .iter()
            .map(|t| t.name.as_str())
            .collect::<Vec<_>>()
            .join(", ");
        ui.answer(&format!("{} {} · MCP {}\nInventory  {}\nTools      {}\nNo tool invoked. Review schemas with --json.",
            inventory.server,inventory.version,inventory.protocol,id,names),
            json!({"inventory":id,"server":inventory.server,"protocol":inventory.protocol,"version":inventory.version,"tools":inventory.tools}))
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

    pub fn summary(&self) -> String {
        format!(
            "  MCP        {} · {} as {} · one read-only call\n             inventory {} · arguments {} · selection {}",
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
        if hash_json("bolt.mcp.inventory/1", &inventory) != chosen.inventory {
            return Err(Problem::blocked(
                "The selected MCP inventory changed. Review it again. No tool was called.",
            ));
        }
        let outcome = mcp::call(&mut peer, &inventory, &chosen.tool, &chosen.arguments);
        if outcome.is_err() && peer.call_started() {
            return Err(Problem::recovery(
                "The MCP tool may have received a call without a usable acknowledgement. Reconcile with the selected service before any retry.",
            ));
        }
        outcome
    }
}
