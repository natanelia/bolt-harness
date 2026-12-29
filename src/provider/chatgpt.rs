//! Direct Sign in with ChatGPT for local open-source clients. NymCode is its
//! own public client. No Codex credential, MCP or API key is involved.
mod browser;
mod identity;
mod key;
mod status;
mod stream;
mod vault;
pub(crate) use vault::bedrock as aws_vault;
mod wire;

use super::{in_ci, provider_error};
use crate::{
    problem::{Problem, Result, Status, digest},
    runtime::{Clock, Metrics},
    store::{Usage, id},
    ui::Ui,
};
use identity::{Failure, exchange, form, now};
use key::Key;
use serde_json::{Value, json};
pub(crate) use status::StatusSample;
use std::{
    env,
    io::{self, IsTerminal},
    path::Path,
};
use vault::{Profile, Vault, signed_out};
use wire::{Client, Endpoint, USAGE};
use zeroize::Zeroizing;

pub const DEFAULT_MODEL: &str = "gpt-6.2-sol";
pub const BILLING: &str = "Using ChatGPT plan · subscription or credits may apply. Manage usage at https://chatgpt.com/settings/usage";

#[derive(clap::Args, Default)]
pub struct Login {
    #[command(subcommand)]
    action: Option<LoginAction>,
    /// Local NymCode profile for this ChatGPT account and workspace.
    #[arg(long, global = true)]
    account: Option<String>,
    /// Display the private sign-in link in this terminal instead of opening the browser.
    #[arg(long)]
    no_browser: bool,
    /// Fixed 127.0.0.1 callback port for SSH forwarding. Defaults to a free port.
    #[arg(long,value_parser=clap::value_parser!(u16).range(1024..))]
    port: Option<u16>,
    /// Repeat authorization for the current registration without switching users.
    #[arg(long)]
    reauthorize: bool,
    /// Ask again for ChatGPT plan permission after a previous decline.
    #[arg(long)]
    enable_plan: bool,
    /// Protect a new vault with an interactive local passphrase.
    #[arg(long)]
    passphrase: bool,
}

#[derive(clap::Subcommand)]
enum LoginAction {
    /// Connect to Amazon Bedrock and open chat.
    Bedrock,
    /// Inspect the local NymCode profile. No network request or credential unlock.
    Status,
}

impl Login {
    pub(crate) fn bedrock(&self) -> bool {
        matches!(self.action, Some(LoginAction::Bedrock))
    }
    pub(crate) fn standalone(&self) -> bool {
        self.account.is_none()
            && !self.no_browser
            && self.port.is_none()
            && !self.reauthorize
            && !self.enable_plan
            && !self.passphrase
    }
}

fn local_vault(account: &str, create: bool) -> Result<Option<Vault>> {
    let cwd = env::current_dir()
        .map_err(|_| Problem::blocked("Cannot identify the current directory."))?;
    let home = env::home_dir().and_then(|p| p.canonicalize().ok());
    let project = if home.is_some() && home == cwd.canonicalize().ok() {
        None
    } else {
        Some(cwd.as_path())
    };
    Vault::locate(account, project, create)
}

// Only opt into explicit breakpoints on recognized model IDs. An
// unfamiliar provider alias must never change its request or billing.
pub(crate) fn supports_prefix(model: &str) -> bool {
    matches!(model, "gpt-6.2-sol" | "gpt-6.2-astra" | "gpt-6.3-astra")
}

pub fn validate(account: &str, model: &str) -> Result<()> {
    vault::check_name(account)?;
    if model.len() > 80 || !identity::id(model) {
        return Err(Problem::blocked(
            "Invalid ChatGPT model ID. Run nymcode models.",
        ));
    }
    Ok(())
}

fn policy(clock: &Clock) -> Result<()> {
    if in_ci() {
        return Err(Problem::blocked(
            "ChatGPT subscription access is disabled in CI.",
        ));
    }
    clock.admit_controller(false)
}

fn local_status(vault: Option<&Vault>) -> Result<(&'static str, &'static str)> {
    let Some(vault) = vault else {
        return Ok((
            "signed_out",
            "Signed out. Run nymcode login to continue with ChatGPT.",
        ));
    };
    let Some(p) = vault.profile()? else {
        return local_status(None);
    };
    if p.uncertain {
        if p.session.is_none() {
            return Ok((
                "signed_out_unconfirmed",
                "Signed out locally. Remote revocation is unconfirmed. Check ChatGPT settings.",
            ));
        }
        return Ok((
            "unknown",
            "A credential change was interrupted. Check ChatGPT settings and sign in again.",
        ));
    }
    let Some(s) = p.session else {
        return local_status(None);
    };
    if vault.host()?.is_none() {
        return Err(Problem::blocked(
            "The protected profile is missing its host record.",
        ));
    }
    Ok(if !s.plan {
        (
            "plan_disabled",
            "Signed in without plan access. Use nymcode login --enable-plan to request permission.",
        )
    } else if s.expires <= now() && !s.renewable {
        (
            "expired",
            "ChatGPT access expired. Run nymcode login --reauthorize.",
        )
    } else if s.expires <= now() {
        (
            "renewal_due",
            "A ChatGPT registration is stored. It needs renewal before the next request.",
        )
    } else {
        (
            "chatgpt",
            "A ChatGPT plan grant is stored. Live model access and remaining usage are untested.",
        )
    })
}

pub fn diagnose() -> &'static str {
    local_vault("default", false)
        .and_then(|v| local_status(v.as_ref()))
        .map(|(_, message)| message)
        .unwrap_or("unknown · local profile unavailable")
}

fn report(ui: &mut Ui, account: &str, vault: Option<&Vault>, chat: bool) -> Result<Status> {
    let (login, message) = local_status(vault)?;
    let message = match (chat, login) {
        (true, "signed_out") => "Signed out. Use /login to sign in to ChatGPT.",
        (true, "expired") => "Access expired. Use /login to sign in again.",
        (true, "plan_disabled") => {
            "Signed in without access to your ChatGPT plan. Review plan permission in account settings."
        }
        _ => message,
    };
    let ok = matches!(login, "chatgpt" | "renewal_due");
    let status = if ok {
        Status::Answered
    } else {
        Status::Provider
    };
    let protection = vault
        .map(Vault::host)
        .transpose()?
        .flatten()
        .map(|h| h.source.label());
    ui.event(
        "terminal",
        json!({"status":status,"exit":status.code(),"result":{
            "login":login,"account":account,"credential_owner":"nymcode","protection":protection,
            "direct":true,"entitlement":"unknown","plan_grant":ok,"manage_usage":USAGE,
            "api_key_route":false,"mcp":false,"codex_cli":false,"inference":false
        }}),
        &format!("NymCode · {account} · {message}"),
    )?;
    Ok(status)
}

pub fn login(opts: Login, ui: &mut Ui, clock: &Clock) -> Result<Status> {
    policy(clock)?;
    let name = clock.limits.account(opts.account.as_deref())?;
    if opts.action.is_some() {
        if opts.no_browser
            || opts.port.is_some()
            || opts.passphrase
            || opts.enable_plan
            || opts.reauthorize
        {
            return Err(Problem::blocked(
                "Login flags cannot modify a status check.",
            ));
        }
        return report(ui, name, local_vault(name, false)?.as_ref(), false);
    }
    if ui.json
        || !io::stdin().is_terminal()
        || !io::stdout().is_terminal()
        || !io::stderr().is_terminal()
    {
        return Err(Problem::blocked(
            "Sign-in needs an interactive terminal. Use nymcode login status --json for a local check.",
        ));
    }
    let vault = local_vault(name, true)?.ok_or_else(signed_out)?;
    sign_in(name, &opts, &vault, ui, clock, None)
}

/// Check the selected profile locally for a fresh conversational goal.
/// No credential unlock or renewal. A saved account may need renewal later.
pub(crate) fn chat_ready(
    selected: Option<&str>,
    model: Option<&str>,
    project: &Path,
    clock: &Clock,
) -> Result<()> {
    chat_profile(selected, model, project, clock).map(drop)
}

fn chat_profile(
    selected: Option<&str>,
    model: Option<&str>,
    project: &Path,
    clock: &Clock,
) -> Result<(vault::Host, Profile)> {
    policy(clock)?;
    let name = clock.limits.account(selected)?;
    validate(name, model.unwrap_or(DEFAULT_MODEL))?;
    clock.guard()?;
    clock
        .limits
        .permit(Some(project), &[crate::policy::Right::Chatgpt])?;
    let missing = || chat_signed_out(name);
    let vault = Vault::locate(name, Some(project), false)?.ok_or_else(missing)?;
    let profile = vault.profile()?.ok_or_else(missing)?;
    require_session(name, &profile)?;
    let host = vault
        .host()?
        .ok_or_else(|| Problem::blocked("The protected profile is missing its host record."))?;
    Ok((host, profile))
}

fn chat_signed_out(name: &str) -> Problem {
    if name == "default" {
        return provider_error(
            "Sign in to ChatGPT or Amazon Bedrock with /login. Use /edit to recall your request.",
        );
    }
    provider_error(&format!(
        "Sign in to ChatGPT for profile {name} with /login, then recall your request with /edit."
    ))
}

fn require_session(name: &str, profile: &Profile) -> Result<()> {
    profile.allowed().map(|_| ()).map_err(|_| {
        if profile.uncertain {
            provider_error(
                "A credential change is unconfirmed. Check /login status before continuing.",
            )
        } else if profile.session.as_ref().is_some_and(|s| !s.plan) {
            provider_error("ChatGPT plan access is disabled. Check /login status for this profile.")
        } else {
            chat_signed_out(name)
        }
    })
}

/// The profile comes from the trusted launcher. The selected source root
/// can differ from the process cwd. No browser, private link, key access
/// or vault creation is needed for local status or a declined prompt.
pub(crate) fn chat_login(
    selected: Option<&str>,
    base: &Path,
    status_only: bool,
    ui: &mut Ui,
    clock: &Clock,
    approve: impl FnOnce(&str, &mut Ui) -> Result<()>,
) -> Result<Status> {
    use crate::policy::Right;
    policy(clock)?;
    let name = clock.limits.account(selected)?;
    clock.guard()?;
    clock.limits.permit(Some(base), &[Right::Chatgpt])?;
    let project_key = || -> Result<_> {
        use cap_fs_ext::MetadataExt;
        let (path, dir) = crate::source::root(base)?;
        let meta = dir
            .dir_metadata()
            .map_err(|e| Problem::io("Cannot identify project", e))?;
        Ok((path, meta.dev(), meta.ino()))
    };
    let key = project_key()?;
    let project = &key.0;
    let previous = Vault::locate(name, Some(project), false)?;
    if status_only
        || matches!(
            local_status(previous.as_ref())?.0,
            "chatgpt" | "renewal_due" | "plan_disabled"
        )
    {
        return report(ui, name, previous.as_ref(), true);
    }
    let attempt = id()?;
    let registration = Registration::inspect(name, project, &attempt)?;
    let recheck = || {
        clock.guard()?;
        clock.limits.permit(Some(base), &[Right::Chatgpt])?;
        if project_key()? != key || Registration::inspect(name, project, &attempt)? != registration
        {
            return Err(Problem::blocked(
                "Project or ChatGPT registration changed. Review /login again.",
            ));
        }
        Ok(())
    };
    approve(name, ui)?;
    recheck()?;
    let vault = Vault::locate(name, Some(project), true)?.ok_or_else(signed_out)?;
    sign_in(name, &Login::default(), &vault, ui, clock, Some(&recheck))
}

// Share the existing login, account lock, identity checks and protected
// storage. Chat also revalidates the approval after each blocking step.
fn sign_in(
    name: &str,
    opts: &Login,
    vault: &Vault,
    ui: &mut Ui,
    clock: &Clock,
    reviewed: Option<&dyn Fn() -> Result<()>>,
) -> Result<Status> {
    let guard = || reviewed.map_or(Ok(()), |check| check());
    let chat = reviewed.is_some();
    let locked = vault.lock(clock)?;
    guard()?;
    let prior = vault.profile()?;
    if prior.as_ref().is_some_and(|p| p.allowed().is_ok()) && !opts.reauthorize && !opts.enable_plan
    {
        return report(ui, name, Some(vault), chat);
    }
    if prior
        .as_ref()
        .is_some_and(|p| p.active().is_ok_and(|s| !s.plan))
        && !opts.enable_plan
    {
        return report(ui, name, Some(vault), chat);
    }
    let (host, key) = locked.host_key(clock, opts.passphrase)?;
    guard()?;
    let http = Client::new();
    let auth = browser::authorize(
        clock,
        &host.id,
        prior.as_ref().map(|p| p.client.as_str()),
        opts.port,
        if chat {
            browser::Launch::Chat
        } else if opts.no_browser {
            browser::Launch::Link
        } else {
            browser::Launch::Auto
        },
        opts.enable_plan,
    )?;
    guard()?;
    let issued = now();
    let grant = exchange(&http, clock, auth.exchange).map_err(|err| err.problem)?;
    guard()?;
    let identity = grant.identity(&http, clock, &auth.client, Some(&auth.nonce))?;
    let mut profile = match prior {
        Some(p) if p.client == auth.client && p.identity == identity => p,
        Some(_) => {
            return Err(provider_error(
                "This ChatGPT account does not match the selected registration. Use a new --account name.",
            ));
        }
        None => Profile::new(auth.client, identity),
    };
    profile.seal(name, &host.id, &key, &grant, id()?, issued)?;
    let welcome = grant.permits() && !profile.welcomed;
    profile.welcomed |= welcome;
    clock.guard()?;
    guard()?;
    locked.save(&profile)?;
    if welcome {
        ui.event("progress",json!({"operation":"chatgpt_plan"}),&format!("You're using your ChatGPT plan. Eligible requests in NymCode use your plan or credits.\nManage usage at {USAGE}"))?;
    }
    report(ui, name, Some(vault), chat)
}

pub fn logout(account: &str, ui: &mut Ui, clock: &Clock) -> Result<Status> {
    policy(clock)?;
    let Some(vault) = local_vault(account, false)? else {
        return ui.answer(
            "Already signed out of NymCode.",
            json!({"login":"signed_out","revocation":"not_required"}),
        );
    };
    let locked = vault.lock(clock)?;
    let Some(mut profile) = vault.profile()? else {
        return ui.answer(
            "Already signed out of NymCode.",
            json!({"login":"signed_out","revocation":"not_required"}),
        );
    };
    if profile.session.is_none() && !profile.uncertain {
        return ui.answer(
            "Already signed out of NymCode.",
            json!({"login":"signed_out","revocation":"not_required"}),
        );
    }
    let unconfirmed = || {
        Problem::recovery(
            "Signed out locally. Remote revocation was not confirmed. Disconnect NymCode in ChatGPT settings.",
        )
    };
    if profile.session.is_none() {
        return Err(unconfirmed());
    }
    let host = vault.host()?.ok_or_else(signed_out)?;
    let key = host.unlock(clock)?;
    // Never replay an unacknowledged refresh or discard an account on
    // failed unlock. A pending refresh already prevents local use.
    if profile.uncertain {
        locked.retire(&mut profile, true)?;
        return Err(unconfirmed());
    }
    let grant = profile.open(account, &host.id, &key)?;
    clock.guard()?;
    // Local logout is durable before revoking the remote session. A lost
    // acknowledgement never revives the previous credentials on disk.
    locked.retire(&mut profile, true)?;
    let revoked = if let Some(token) = grant.refresh_token.as_deref() {
        let body = form(&[
            ("token", token),
            ("token_type_hint", "refresh_token"),
            ("client_id", &profile.client),
        ]);
        Client::new()
            .small(clock, Endpoint::Revoke, body, None)
            .is_ok_and(|(status, data)| status == 200 && data.is_empty())
    } else {
        false
    };
    if revoked {
        locked.retire(&mut profile, false)?;
        return ui.answer(
            "Signed out of NymCode. ChatGPT confirmed revocation of the renewable session.",
            json!({"login":"signed_out","account":account,"revocation":"confirmed"}),
        );
    }
    Err(unconfirmed())
}

/// Private comparison values. A profile name is an alias, not an identity.
/// Scope the stable subject to this project. A fresh login may start a new
/// task for the same principal. A login swap within one task must stop it.
#[derive(Clone, Debug, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Registration {
    principal: String,
    grant: Option<String>,
}

impl Registration {
    fn new(project: &Path, host: &str, identity: &str, session: Option<&str>, task: &str) -> Self {
        // identity already binds the verified issuer, registered client and
        // subject. These tags contain no access, ID or refresh token.
        let principal = digest(
            "bolt.chatgpt.project/1",
            &[
                project.as_os_str().as_encoded_bytes(),
                host.as_bytes(),
                identity.as_bytes(),
            ],
        );
        let grant = session.map(|id| {
            digest(
                "bolt.chatgpt.grant/1",
                &[task.as_bytes(), principal.as_bytes(), id.as_bytes()],
            )
        });
        Self { principal, grant }
    }

    /// Inspect registration metadata only. No key access, credential
    /// decryption, login or network call. These values cannot authorize use.
    pub fn inspect(profile: &str, project: &Path, task: &str) -> Result<Option<Self>> {
        let Some(vault) = Vault::locate(profile, Some(project), false)? else {
            return Ok(None);
        };
        let Some(p) = vault.profile()? else {
            return Ok(None);
        };
        let host = vault.host()?.ok_or_else(signed_out)?;
        Ok(Some(Self::new(
            project,
            &host.id,
            &p.identity,
            p.session.as_ref().map(|s| s.id.as_str()),
            task,
        )))
    }

    /// Pin the same metadata that passed the local session check.
    /// Saved tasks and standalone commands keep the optional inspect path.
    pub(crate) fn inspect_for_chat(
        selected: Option<&str>,
        model: Option<&str>,
        project: &Path,
        task: &str,
        clock: &Clock,
    ) -> Result<Self> {
        let (host, profile) = chat_profile(selected, model, project, clock)?;
        Ok(Self::new(
            project,
            &host.id,
            &profile.identity,
            profile.session.as_ref().map(|s| s.id.as_str()),
            task,
        ))
    }

    pub fn same_owner(&self, other: &Self) -> bool {
        self.principal == other.principal
    }

    pub fn valid(&self, sent: bool) -> bool {
        crate::problem::valid_hex(&self.principal, 64)
            && (!sent || self.grant.is_some())
            && self
                .grant
                .as_deref()
                .is_none_or(|v| crate::problem::valid_hex(v, 64))
    }
}

pub struct ChatGpt {
    codec: super::projection::Codec,
    vault: Vault,
    key: Key,
    host: String,
    name: String,
    identity: String,
    session: String,
    http: Client,
    model: String,
    tools: crate::provider::ToolSet,
}

pub struct Ready<'a> {
    lock: vault::Locked<'a>,
    http: &'a Client,
    grant: identity::Grant,
    pub body: String,
    pub digest: String,
}

impl ChatGpt {
    pub fn confirm(
        &self,
        expected: Option<&Registration>,
        project: &Path,
        task: &str,
    ) -> Result<()> {
        let actual = Registration::new(
            project,
            &self.host,
            &self.identity,
            Some(&self.session),
            task,
        );
        if expected != Some(&actual) {
            return Err(Problem::blocked(
                "The ChatGPT registration or login changed after selection. Start a fresh task.",
            ));
        }
        Ok(())
    }

    pub fn open(
        name: &str,
        model: &str,
        tools: crate::provider::ToolSet,
        project: Option<&Path>,
        clock: &Clock,
    ) -> Result<Self> {
        policy(clock)?;
        validate(name, model)?;
        let vault = match project {
            Some(root) => Vault::locate(name, Some(root), false)?,
            None => local_vault(name, false)?,
        }
        .ok_or_else(signed_out)?;
        let p = vault.profile()?.ok_or_else(signed_out)?;
        let session = p.allowed()?.id.clone();
        let host = vault.host()?.ok_or_else(signed_out)?;
        let key = host.unlock(clock)?;
        p.open(name, &host.id, &key)?;
        Ok(Self {
            codec: Default::default(),
            vault,
            key,
            host: host.id,
            name: name.into(),
            identity: p.identity,
            session,
            http: Client::new(),
            model: model.into(),
            tools,
        })
    }
    fn acquire(&self, clock: &Clock) -> Result<(vault::Locked<'_>, identity::Grant)> {
        policy(clock)?;
        let locked = self.vault.lock(clock)?;
        clock.guard()?;
        clock
            .limits
            .permit(None, &[crate::policy::Right::Chatgpt])?;
        let mut p = self.vault.profile()?.ok_or_else(signed_out)?;
        let active = p.allowed()?;
        if active.id != self.session
            || p.identity != self.identity
            || self.vault.host()?.is_none_or(|h| h.id != self.host)
        {
            return Err(provider_error(
                "The selected ChatGPT session changed. No request was sent.",
            ));
        }
        let old = p.open(&self.name, &self.host, &self.key)?;
        let time = now();
        if active.expires > time.saturating_add(90) {
            return Ok((locked, old));
        }
        let Some(secret) = old.refresh_token.as_deref() else {
            if active.expires > time {
                return Ok((locked, old));
            }
            return Err(signed_out());
        };
        if old
            .earliest_refresh_at
            .as_ref()
            .and_then(Value::as_u64)
            .is_some_and(|t| t > time)
        {
            if active.expires > time {
                return Ok((locked, old));
            }
            return Err(provider_error(
                "ChatGPT authorization expired before its renewal window.",
            ));
        }
        // Serialize across processes and durably mark one-use refresh
        // intent. An ambiguous response blocks use of this refresh token.
        p.uncertain = true;
        locked.save(&p)?;
        if let Err(e) = clock
            .guard()
            .and_then(|_| clock.limits.permit(None, &[crate::policy::Right::Chatgpt]))
        {
            p.uncertain = false;
            locked.save(&p)?;
            return Err(e);
        }
        let mut new = match exchange(&self.http, clock, identity::refresh_form(&p.client, secret)) {
            Ok(new) => new,
            Err(err) => {
                match err.kind {
                    Failure::Invalid => locked.retire(&mut p, false)?,
                    Failure::Unavailable => {
                        p.uncertain = false;
                        locked.save(&p)?;
                    }
                    Failure::Unknown => {
                        return Err(Problem::recovery(
                            "ChatGPT renewal is unconfirmed. No retry. Sign in again.",
                        ));
                    }
                }
                return Err(err.problem);
            }
        };
        new.validate_refresh(&self.http, clock, &p.client, &p.identity, &old)
            .map_err(|_| {
                Problem::recovery(
                    "The renewed ChatGPT credentials could not be validated. Sign in again.",
                )
            })?;
        p.seal(
            &self.name,
            &self.host,
            &self.key,
            &new,
            self.session.clone(),
            time,
        )?;
        locked.save(&p)?;
        p.allowed()?;
        Ok((locked, new))
    }
    pub fn prepare(
        &self,
        context: super::projection::Prompt,
        clock: &Clock,
        prefix: bool,
    ) -> Result<Ready<'_>> {
        let body = if prefix {
            stream::prefix_body(&context, &self.model, self.tools, &self.codec)?
        } else {
            stream::body(context.content(), &self.model, self.tools, &self.codec)?
        };
        drop(context);
        let (lock, grant) = self.acquire(clock)?;
        let digest = digest(
            "bolt.chatgpt.request/1",
            &[
                self.identity.as_bytes(),
                self.session.as_bytes(),
                body.as_bytes(),
            ],
        );
        Ok(Ready {
            lock,
            http: &self.http,
            grant,
            body,
            digest,
        })
    }
}
impl Ready<'_> {
    pub fn decide(
        self,
        clock: &Clock,
        metrics: &mut Metrics,
        usage: &mut Usage,
        collect_status: bool,
        notice: impl FnOnce(u64),
    ) -> Result<(String, Option<StatusSample>)> {
        stream::decide(self, clock, metrics, usage, collect_status, notice)
    }
}

pub fn models(account: &str, ui: &mut Ui, clock: &Clock) -> Result<Status> {
    catalog(account, ui, clock, false)
}

pub fn probe_catalog(account: &str, ui: &mut Ui, clock: &Clock) -> Result<Status> {
    catalog(account, ui, clock, true)
}

fn catalog(account: &str, ui: &mut Ui, clock: &Clock, probe: bool) -> Result<Status> {
    let c = ChatGpt::open(
        account,
        DEFAULT_MODEL,
        super::ToolSet::new(true, false),
        None,
        clock,
    )?;
    let (lock, mut grant) = c.acquire(clock)?;
    clock.guard()?;
    clock
        .limits
        .permit(None, &[crate::policy::Right::Chatgpt])?;
    let (status, data) = c.http.small(
        clock,
        Endpoint::Models,
        Zeroizing::new(String::new()),
        Some(Zeroizing::new(std::mem::take(&mut grant.access_token))),
    )?;
    if status != 200 {
        if identity::disconnected(status, &data) {
            return Err(lock.disconnected()?);
        }
        return Err(provider_error(
            "ChatGPT model list unavailable. Check the account and workspace permissions.",
        ));
    }
    let invalid = || provider_error("The ChatGPT model catalog was incomplete.");
    let catalog: Value = crate::wire::parse(&data).map_err(|_| invalid())?;
    let mut list = Vec::new();
    let mut text = format!("ChatGPT · {account} · use --model ID\n");
    for entry in catalog["models"].as_array().ok_or_else(invalid)? {
        if entry["visibility"] != "list" {
            continue;
        }
        let slug = entry["slug"].as_str().ok_or_else(invalid)?;
        let label = entry["display_name"].as_str().unwrap_or(slug);
        if list.len() >= 128
            || !identity::id(slug)
            || slug.len() > 80
            || label.len() > 160
            || label.chars().any(char::is_control)
            || crate::source::safe_text(slug).is_err()
            || crate::source::safe_text(label).is_err()
            || list.iter().any(|m: &Value| m["slug"] == slug)
        {
            return Err(invalid());
        }
        text.push_str(&format!("  {slug}   {}\n", label));
        list.push(json!({"slug":slug,"display_name":label}));
    }
    if list.is_empty() {
        return Err(provider_error(
            "The selected ChatGPT account reported no available models.",
        ));
    }
    clock.guard()?;
    clock
        .limits
        .permit(None, &[crate::policy::Right::Chatgpt])?;
    if probe {
        return ui.answer(
            &format!("ChatGPT · {account} · {} visible models · inference entitlement unknown · no prompt sent",list.len()),
            json!({"route":"chatgpt","account":account,"catalog":"available","visible_models":list.len(),
                "entitlement":"unknown","inference":false,"project_bytes":0}),
        );
    }
    ui.answer(
        &text,
        json!({"account":account,"models":list,"inference":false}),
    )
}

// Only the unit-test executable has this entrypoint. It talks to a
// temporary, locally signed fixture and never to the production hosts.
#[cfg(all(test, unix))]
#[test]
#[ignore = "run scripts/check_login.py with the unit-test executable"]
fn isolated_broker_process() {
    use clap::Parser;
    let home = env::home_dir().unwrap().canonicalize().unwrap();
    let cwd = env::current_dir().unwrap().canonicalize().unwrap();
    let root = cwd.parent().unwrap();
    assert!(
        root.file_name()
            .unwrap()
            .to_str()
            .unwrap()
            .starts_with("nymcode-login-test-")
    );
    assert_eq!(home, root.join("home"));
    assert!(root.join("temporary-fixture").is_file());
    let args: Vec<String> = serde_json::from_str(&env::var("NYMCODE_UNIT_ARGS").unwrap()).unwrap();
    let port: u16 = env::var("NYMCODE_UNIT_PORT").unwrap().parse().unwrap();
    wire::FIXTURE_PORT.set(port).unwrap();
    let cli = crate::Cli::try_parse_from(args).unwrap();
    // Single-threaded libtest prints "test ... " without a newline before
    // calling this fixture. Keep the first JSON event on its own line.
    println!();
    let code = crate::run_cli(cli);
    let n = (0..=255u8)
        .find(|n| std::process::ExitCode::from(*n) == code)
        .unwrap();
    std::process::exit(n.into());
}

#[cfg(test)]
mod registration_tests {
    use super::*;
    #[test]
    fn chat_readiness_preserves_saved_profiles_and_honors_their_grants() {
        let mut p = Profile::new("client".into(), "identity".into());
        assert!(require_session("work", &p).is_err());
        p.session = Some(
            serde_json::from_value(json!({
                "id": "a".repeat(32), "expires": u64::MAX, "plan": true,
                "renewable": false, "nonce": "", "sealed": ""
            }))
            .unwrap(),
        );
        require_session("work", &p).unwrap();
        p.session.as_mut().unwrap().expires = 0;
        assert!(require_session("work", &p).is_err());
        p.session.as_mut().unwrap().renewable = true;
        require_session("work", &p).unwrap();
        p.session.as_mut().unwrap().plan = false;
        assert!(require_session("work", &p).is_err());
        p.session.as_mut().unwrap().plan = true;
        p.uncertain = true;
        assert!(require_session("work", &p).is_err());
    }

    #[test]
    fn renewal_keeps_the_principal_but_cannot_replace_a_planned_login() {
        let new = |project: &str, host: &str, subject: &str, session: Option<&str>, task: &str| {
            Registration::new(Path::new(project), host, subject, session, task)
        };
        let initial = new("work", "host-a", "user-a", Some("grant-a"), "task-a");
        for other in [
            new("project", "host-a", "user-a", Some("grant-a"), "task-a"),
            new("work", "host-b", "user-a", Some("grant-a"), "task-a"),
            new("work", "host-a", "user-b", Some("grant-a"), "task-a"),
        ] {
            assert!(!initial.same_owner(&other));
            assert_ne!(initial, other);
        }
        assert!(initial.valid(true));
        for change in [
            new("work", "host-a", "user-a", Some("grant-b"), "task-a"),
            new("work", "host-a", "user-a", Some("grant-a"), "task-b"),
            new("work", "host-a", "user-a", None, "task-b"),
        ] {
            assert!(initial.same_owner(&change));
            assert_ne!(initial, change);
            assert_eq!(change.valid(true), change.grant.is_some());
            for input in ["user-a", "grant-b", "grant-a", "task-b", "host-a", "work"] {
                assert!(!serde_json::to_string(&change).unwrap().contains(input));
            }
        }
    }
}
