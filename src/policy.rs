//! The trusted launcher can impose a narrower, immutable policy for one
//! invocation. No repository discovery and no command-line override.
use crate::{
    agent::Request,
    contract::Frozen,
    problem::{Problem, Result, digest},
    provider::Route,
    runtime::{Limits, wall_ms},
    source,
    store::Receipt,
};
use serde::Deserialize;
use std::{
    collections::BTreeSet,
    path::{Path, PathBuf},
};

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq, PartialOrd, Ord)]
#[serde(rename_all = "snake_case")]
pub enum Right {
    Read,
    Edit,
    Delete,
    Guest,
    GroupLauncher,
    TaskLauncher,
    Export,
    Session,
    Skills,
    CodeMode,
    Extensions,
    Mcp,
    Chatgpt,
    Codex,
    Local,
    Bedrock,
    Retain,
    Learn,
    Publish,
}
impl Right {
    fn route(name: &str) -> Result<Self> {
        Ok(match name {
            "session" => Self::Session,
            "chatgpt" => Self::Chatgpt,
            "bedrock" => Self::Bedrock,
            "codex" => Self::Codex,
            "local" => Self::Local,
            _ => return Err(denied()),
        })
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Managed {
    schema: String,
    version: u64,
    expires_ms: u64,
    allow: BTreeSet<Right>,
    projects: Vec<PathBuf>,
    require_contract: bool,
    seconds: u64,
    memory_mib: u64,
    max_decisions: u8,
    max_edits: u8,
}

fn denied() -> Problem {
    Problem::blocked(
        "Managed policy denied this operation or changed. Reconfirm the current policy with the trusted launcher.",
    )
}

fn read(project: Option<&Path>) -> Result<Option<(String, Managed)>> {
    // Never silently drop restrictions when an older managed launcher starts NymCode.
    if std::env::var_os("BOLT_MANAGED_POLICY").is_some() {
        return Err(Problem::blocked(
            "Legacy managed policy detected. Ask your administrator to migrate to NYMCODE_MANAGED_POLICY.",
        ));
    }
    let Some(path) = std::env::var_os("NYMCODE_MANAGED_POLICY").map(PathBuf::from) else {
        return Ok(None);
    };
    if !path.is_absolute() {
        return Err(denied());
    }
    let data = match project {
        Some(root) => source::trusted_text(&path, root, 16 * 1024),
        None => source::external(&path, 16 * 1024),
    }
    .map_err(|_| denied())?;
    let rules: Managed = crate::wire::parse(data.as_bytes()).map_err(|_| denied())?;
    if rules.schema != "bolt.policy/1"
        || rules.version == 0
        || rules.expires_ms <= wall_ms()
        || rules.projects.len() > 32
        || rules.projects.iter().any(|p| !p.is_absolute())
        || rules.seconds > 3600
        || rules.memory_mib > 1_048_576
        || rules.max_decisions > 32
        || rules.max_edits > 8
    {
        return Err(denied());
    }
    let id = digest(
        "bolt.managed-policy/1",
        &[path.as_os_str().as_encoded_bytes(), data.as_bytes()],
    );
    Ok(Some((id, rules)))
}

impl Limits {
    pub fn account<'a>(&self, account: Option<&'a str>) -> Result<&'a str> {
        match account {
            None if self.bare => Err(Problem::blocked(
                "--bare needs an explicit --account for ChatGPT.",
            )),
            None => Ok("default"),
            Some(name) => Ok(name),
        }
    }

    pub fn restrict(&mut self, bare: bool) -> Result<()> {
        self.bare = bare;
        if let Some((id, m)) = read(None)? {
            self.policy_id = Some(id);
            self.restrict_seconds(m.seconds);
            self.memory_mib = self.memory_mib.min(m.memory_mib);
            let decisions = u32::from(m.max_decisions);
            self.max_model_calls =
                Some(self.max_model_calls.map_or(decisions, |n| n.min(decisions)));
            let edits = u32::from(m.max_edits);
            let edits = self.max_changes.map_or(edits, |n| n.min(edits));
            self.max_changes = Some(edits);
            let runs = edits as u8 + 1; // managed edits are at most eight
            self.max_guest_runs = Some(self.max_guest_runs.map_or(runs, |n| n.min(runs)));
        }
        Ok(())
    }

    fn policy(&self, project: Option<&Path>) -> Result<Option<Managed>> {
        let selected = read(project)?;
        if selected.as_ref().map(|(id, _)| id) != self.policy_id.as_ref() {
            return Err(denied());
        }
        if let Some((_, m)) = selected {
            if let Some(root) = project {
                let project = root.canonicalize().map_err(|_| denied())?;
                if !m.projects.contains(&project) {
                    return Err(denied());
                }
            }
            return Ok(Some(m));
        }
        Ok(None)
    }
    pub fn permit(&self, project: Option<&Path>, rights: &[Right]) -> Result<()> {
        if self
            .policy(project)?
            .is_some_and(|m| rights.iter().any(|p| !m.allow.contains(p)))
        {
            return Err(denied());
        }
        Ok(())
    }
    /// A plain chat can always narrow its preview to a read-only selection.
    /// The final request must independently pass authorize_request at dispatch.
    pub fn chat_can_edit(&self, project: &Path, checked: bool) -> Result<bool> {
        let policy = self.policy(Some(project))?;
        Ok(self.max_changes != Some(0)
            && policy
                .is_none_or(|m| m.allow.contains(&Right::Edit) && (!m.require_contract || checked)))
    }

    pub fn authorize_request(&self, req: &Request) -> Result<()> {
        if self.bare {
            if matches!(req.provider, Some(Route::ChatGpt)) {
                self.account(req.account.as_deref())?;
            }
            if matches!(req.provider, Some(Route::Codex)) {
                return Err(Problem::blocked(
                    "--bare excludes external CLI account and configuration discovery. Select an explicit direct profile or session.",
                ));
            }
        }
        let Some(m) = self.policy(Some(&req.base))? else {
            return Ok(());
        };
        let edit = req.intent != "ask";
        if !m.allow.contains(&Right::Read)
            || self.group_launcher && !m.allow.contains(&Right::GroupLauncher)
            || self.task_launcher && !m.allow.contains(&Right::TaskLauncher)
            || !req.addons.permitted(&m.allow)
            || req.session.is_some() && !m.allow.contains(&Right::Retain)
            || edit && !m.allow.contains(&Right::Edit)
            || edit && req.grant.allows_deletion() && !m.allow.contains(&Right::Delete)
            || edit && self.max_changes == Some(0)
            || edit && m.require_contract && req.contract.is_none() && req.test.is_none()
            || req.test.is_some() && !m.allow.contains(&Right::Guest)
            || req
                .provider
                .map(|p| Right::route(p.name()))
                .transpose()?
                .is_some_and(|r| !m.allow.contains(&r))
        {
            return Err(denied());
        }
        Ok(())
    }
    pub fn authorize_frozen(&self, root: &Path, frozen: Option<&Frozen>) -> Result<()> {
        if frozen.is_some_and(|f| f.plan.vm()) {
            self.permit(Some(root), &[Right::Guest])?;
        }
        Ok(())
    }
}

impl Receipt {
    pub fn authority(&self) -> Result<()> {
        let Some(m) = self.limits.policy(Some(&self.scope.root))? else {
            return Ok(());
        };
        if !m.allow.contains(&Right::Read)
            || self.limits.group_launcher && !m.allow.contains(&Right::GroupLauncher)
            || self.limits.task_launcher && !m.allow.contains(&Right::TaskLauncher)
            || self.addons.as_ref().is_some_and(|v| !v.permitted(&m.allow))
            || self.session.is_some() && !m.allow.contains(&Right::Retain)
            || self.intent != "ask" && !m.allow.contains(&Right::Edit)
            || self.scope.allows_deletion() && !m.allow.contains(&Right::Delete)
            || self.provider != "none" && !m.allow.contains(&Right::route(&self.provider)?)
            || self.frozen.as_ref().is_some_and(|f| f.plan.vm()) && !m.allow.contains(&Right::Guest)
            || m.require_contract && self.intent != "ask" && self.frozen.is_none()
            || self
                .limits
                .max_changes
                .is_none_or(|n| n > u32::from(m.max_edits))
            || self
                .limits
                .max_model_calls
                .is_none_or(|n| n > u32::from(m.max_decisions))
            || self.limits.seconds.is_none_or(|n| n > m.seconds)
            || self.limits.memory_mib > m.memory_mib
        {
            return Err(denied());
        }
        Ok(())
    }
}
