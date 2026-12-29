//! Operator-started, authenticated Unix model peer. The executable and model
//! are never selected by project inputs. No TCP, discovery or proxy support.
use crate::{
    problem::{Problem, Result, digest, valid_hex},
    runtime::{Clock, Metrics},
    source,
    store::Usage,
};
use serde::{Deserialize, Serialize};
#[cfg(unix)]
use serde_json::Value;
use serde_json::json;
use std::path::{Path, PathBuf};

#[cfg(unix)]
mod unix;
#[cfg(unix)]
use unix::Peer;

pub const BILLING: &str =
    "Local model peer · no metered API call by NymCode · compute costs unobserved";

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Config {
    schema: String,
    socket: PathBuf,
    model_sha256: String,
    memory_mib: u64,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    reuse_prefix: bool,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Plan {
    pub model: String,
    pub endpoint: String,
    pub memory_mib: u64,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub reuse_prefix: bool,
}

pub struct Client {
    codec: super::projection::Codec,
    pub plan: Plan,
    // Authenticated transport metadata. Never include in the prompt,
    // trust record, journal, receipt or debug output.
    cache_scope: Option<String>,
    #[cfg(unix)]
    config: Config,
    #[cfg(unix)]
    profile: PathBuf,
    #[cfg(unix)]
    project: PathBuf,
    #[cfg(unix)]
    peer: Peer,
}

pub struct Ready {
    pub digest: String,
    pub bytes: usize,
    #[cfg(unix)]
    request: Vec<u8>,
    #[cfg(unix)]
    channel: unix::Channel,
    #[cfg(unix)]
    reuse_prefix: bool,
}

impl Plan {
    #[cfg(unix)]
    fn new(config: &Config, peer: &Peer) -> Self {
        Self {
            model: config.model_sha256.clone(),
            endpoint: peer.identity.clone(),
            memory_mib: config.memory_mib,
            reuse_prefix: config.reuse_prefix,
        }
    }
    pub(crate) fn inspect(profile: &Path, project: &Path) -> Result<Self> {
        let config = load(profile, project)?;
        #[cfg(unix)]
        return Ok(Self::new(&config, &Peer::new(&config, project)?));
        #[cfg(not(unix))]
        {
            let _ = config;
            Err(unsupported())
        }
    }

    pub fn fixture(&self) -> bool {
        self.model == "a42714034eb51555a43b8e9559414fad18292c02d9d49e5705f6eb417d7b3857"
    }
    pub fn valid(&self) -> bool {
        valid_hex(&self.model, 64)
            && valid_hex(&self.endpoint, 64)
            && (16..=1_048_000).contains(&self.memory_mib)
    }
    pub fn admit(&self, clock: &Clock, guest: bool) -> Result<()> {
        clock.admit_controller(false)?;
        let controller = if guest {
            crate::runtime::MIN_MIB
        } else {
            32 + crate::runtime::MARGIN_MIB
        };
        if clock.limits.memory_mib < controller + self.memory_mib {
            return Err(Problem::exhausted(
                "Budget the local model, controller, safety margin and any required guest together.",
            ));
        }
        Ok(())
    }
}

fn load(profile: &Path, project: &Path) -> Result<Config> {
    let text = source::trusted_text(profile, project, 4096)?;
    let config: Config = crate::wire::parse(text.as_bytes())
        .map_err(|_| Problem::blocked("Expected a bolt.local/1 profile."))?;
    if config.schema != "bolt.local/1"
        || !valid_hex(&config.model_sha256, 64)
        || !config.socket.is_absolute()
        || !(16..=1_048_000).contains(&config.memory_mib)
    {
        return Err(Problem::blocked(
            "Local inference requires an absolute private socket, model SHA-256 and memory reservation.",
        ));
    }
    Ok(config)
}

#[cfg(not(unix))]
fn unsupported() -> Problem {
    Problem::blocked("Authenticated local model sockets are unavailable on this platform.")
}

impl Client {
    pub fn open(profile: &Path, project: &Path) -> Result<Self> {
        let config = load(profile, project)?;
        #[cfg(unix)]
        {
            let peer = Peer::new(&config, project)?;
            let plan = Plan::new(&config, &peer);
            Ok(Self {
                codec: Default::default(),
                cache_scope: config.reuse_prefix.then(crate::store::id).transpose()?,
                plan,
                profile: profile.to_owned(),
                project: project.to_owned(),
                config,
                peer,
            })
        }
        #[cfg(not(unix))]
        {
            let _ = config;
            Err(unsupported())
        }
    }
    /// Called after approval, before the first request envelope is built.
    pub(crate) fn bind_chat(&mut self, scope: &mut Option<String>) {
        if let Some(key) = &mut self.cache_scope {
            match scope {
                Some(previous) => key.clone_from(previous),
                None => *scope = Some(key.clone()),
            }
        }
    }

    pub fn guard(&self) -> Result<()> {
        #[cfg(unix)]
        {
            if load(&self.profile, &self.project)? != self.config
                || Peer::new(&self.config, &self.project)?.identity != self.plan.endpoint
            {
                return Err(Problem::blocked(
                    "The selected local model, endpoint or authorization changed.",
                ));
            }
            Ok(())
        }
        #[cfg(not(unix))]
        {
            Err(unsupported())
        }
    }
    pub fn probe(&self, clock: &Clock) -> Result<()> {
        self.guard()?;
        #[cfg(unix)]
        {
            self.peer.authenticate(&self.config, clock)?;
            Ok(())
        }
        #[cfg(not(unix))]
        {
            let _ = clock;
            Err(unsupported())
        }
    }
    pub fn prepare(
        &self,
        context: super::projection::Prompt,
        tools: crate::provider::ToolSet,
        clock: &Clock,
    ) -> Result<Ready> {
        self.plan.admit(clock, false)?;
        self.guard()?;
        let request = self
            .codec
            .render(tools, "/prompt", context.as_str(), || {
                let mut wire = json!({"model":self.plan.model,"prompt":null,
                    "response_schema":super::schema(tools),"max_tokens":4096});
                if let Some(key) = &self.cache_scope {
                    wire["cache_scope"] = json!(key);
                }
                wire
            })
            .ok_or_else(|| Problem::exhausted("Local request exceeds its byte allowance."))?;
        drop(context);
        source::safe_text(&request)?;
        let request = request.into_bytes();
        let digest = digest(
            "bolt.local.request/1",
            &[self.plan.endpoint.as_bytes(), &request],
        );
        #[cfg(unix)]
        {
            unix::withhold_key(&request)?;
            let channel = self.peer.authenticate(&self.config, clock)?;
            Ok(Ready {
                bytes: request.len(),
                digest,
                request,
                channel,
                reuse_prefix: self.plan.reuse_prefix,
            })
        }
        #[cfg(not(unix))]
        {
            let _ = digest;
            Err(unsupported())
        }
    }
}

#[cfg(unix)]
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Output {
    action: Value,
    input_tokens: u32,
    cached_input_tokens: Option<u32>,
    output_tokens: u32,
}
impl Ready {
    pub fn decide(self, clock: &Clock, m: &mut Metrics, usage: &mut Usage) -> Result<String> {
        #[cfg(unix)]
        {
            let response = self.channel.exchange(&self.request, clock, m)?;
            unix::withhold_key(&response)?;
            let reply: Output = crate::wire::parse(&response)
                .map_err(|_| super::provider_error("Incomplete local decision. No action ran."))?;
            if reply.output_tokens > 4096
                || reply.input_tokens > 1_048_576
                || reply
                    .cached_input_tokens
                    .is_some_and(|cached| !self.reuse_prefix || cached > reply.input_tokens)
                || !reply.action.is_object()
            {
                return Err(super::provider_error("Invalid local usage or proposal."));
            }
            usage.observe(
                m,
                crate::store::Tokens {
                    input: u64::from(reply.input_tokens),
                    output: u64::from(reply.output_tokens),
                    cached_input: reply.cached_input_tokens.map(u64::from),
                    written_input: None,
                    write_lifetimes: None,
                    reasoning: None,
                },
            )?;
            Ok(reply.action.to_string())
        }
        #[cfg(not(unix))]
        {
            let _ = (clock, m, usage);
            Err(unsupported())
        }
    }
}
