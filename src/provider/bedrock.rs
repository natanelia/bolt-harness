//! Opt-in Bedrock Converse. No endpoint overrides, redirects or fallback
//! to another account. Resolve AWS inputs only for the selected provider.
mod auth;
mod aws_cli;
pub(crate) mod profiles;
mod sigv4;
use super::{https, provider_error};
use crate::{
    problem::{Problem, Result, digest},
    runtime::{Clock, Metrics},
    store::Usage,
};
pub(crate) use auth::{Auth, Method};
use auth::{Connection, Credentials};
use ring::hmac;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{io::Read, sync::Arc};

pub const BILLING: &str =
    "AWS metered inference · request and token limits only · no dollar cap or invoice data";
pub(crate) const MAX_OUTPUT: u64 = 4096;
const TOKEN: &str = "AWS_BEARER_TOKEN_BEDROCK";

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Plan {
    pub region: String,
    pub model: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub rates: Option<crate::store::meter::Rates>,
    #[serde(default, skip_serializing_if = "disabled")]
    pub checkpoint: bool,
}

fn disabled(value: &bool) -> bool {
    !*value
}
pub(crate) const REGIONS: &[&str] = &[
    "us-east-1",
    "us-east-2",
    "us-west-2",
    "eu-west-1",
    "eu-west-2",
    "eu-west-3",
    "eu-central-1",
    "eu-north-1",
    "ca-central-1",
    "ap-south-1",
    "ap-northeast-1",
    "ap-northeast-2",
    "ap-southeast-1",
    "ap-southeast-2",
    "sa-east-1",
];
pub(crate) fn supported_region(region: &str) -> bool {
    REGIONS.contains(&region)
}
impl Plan {
    pub fn new(region: &str, model: &str) -> Result<Self> {
        let plan = Self {
            region: region.into(),
            model: model.into(),
            rates: None,
            checkpoint: false,
        };
        plan.validate()?;
        Ok(plan)
    }
    pub fn validate(&self) -> Result<()> {
        // Pin the commercial partition and a single model path segment.
        if !supported_region(&self.region) {
            return Err(Problem::blocked(
                "Bedrock requires a supported --region, for example us-east-1.",
            ));
        }
        if !(1..=128).contains(&self.model.len())
            || !self.model.as_bytes()[0].is_ascii_alphanumeric()
            || !self
                .model
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b".-_:".contains(&b))
        {
            return Err(Problem::blocked(
                "Bedrock requires --model with a model or inference profile ID. ARNs and URLs are unsupported.",
            ));
        }
        if self.checkpoint
            && self
                .rates
                .as_ref()
                .is_none_or(|rates| rates.cache.is_none())
        {
            return Err(Problem::blocked(
                "A Bedrock cache checkpoint needs a version 2 budget with cache prices.",
            ));
        }
        if let Some(rates) = &self.rates {
            rates.validate(self)?;
        }
        crate::source::safe_text(&self.model)
    }
    fn host(&self) -> String {
        format!("bedrock-runtime.{}.amazonaws.com", self.region)
    }
    fn path(&self) -> String {
        format!("/model/{}/converse", self.model.replace(':', "%3A"))
    }
    fn url(&self) -> String {
        format!("https://{}{}", self.host(), self.path())
    }
}
// A private, per-task comparison. AWS account labels and rate sheets are
// operator input, never proof of ownership. Do not put this in Plan, the
// provider projection, or any public receipt. Do not read a key for review.
#[derive(Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct CredentialPin([u8; 32]);
impl std::fmt::Debug for CredentialPin {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("CredentialPin(<private>)")
    }
}
fn changed_key() -> Problem {
    Problem::blocked(
        "Bedrock credential continuity could not be confirmed. Restore the original key or start a fresh task.",
    )
}
impl CredentialPin {
    fn input(task: &str) -> String {
        format!("bolt.bedrock.credential/1/{task}")
    }
    fn new(task: &str, token: &str) -> Self {
        let key = hmac::Key::new(hmac::HMAC_SHA256, token.as_bytes());
        let tag = hmac::sign(&key, Self::input(task).as_bytes());
        Self(tag.as_ref().try_into().expect("HMAC-SHA256 length"))
    }
    fn confirm(&self, task: &str, token: &str) -> Result<()> {
        let key = hmac::Key::new(hmac::HMAC_SHA256, token.as_bytes());
        hmac::verify(&key, Self::input(task).as_bytes(), &self.0).map_err(|_| changed_key())
    }
}

pub struct Client {
    codec: super::projection::Codec,
    plan: Plan,
    auth: Arc<Connection>,
    agent: ureq::Agent,
}
pub struct Ready {
    agent: ureq::Agent,
    auth: Arc<Connection>,
    headers: Option<sigv4::Headers>,
    url: String,
    pub body: String,
    pub digest: String,
}
fn template(tools: crate::provider::ToolSet, checkpoint: bool) -> Value {
    let mut request = json!({
        "messages":[{"role":"user","content":[{"text":null}]}],
        "inferenceConfig":{"maxTokens":MAX_OUTPUT},
        "toolConfig":{
            "tools":[{"toolSpec":{
                "name":"nymcode_action",
                "description":"Propose exactly one coding action for NymCode to validate.",
                "inputSchema":{"json":super::schema(tools)}
            }}],
            "toolChoice":{"tool":{"name":"nymcode_action"}}
        }
    });
    if checkpoint {
        // Converse orders cache inputs as tools, system, messages. Only
        // the stable schema and policy are inside the requested checkpoint.
        request["system"] =
            json!([{"text":super::policy(tools)},{"cachePoint":{"type":"default"}}]);
    }
    request
}
impl Client {
    #[inline(never)]
    pub fn open(plan: Plan, task: &str, pin: Option<&CredentialPin>, auth: &Auth) -> Result<Self> {
        plan.validate()?;
        let auth = auth.open(task, pin)?;
        Ok(Self {
            codec: Default::default(),
            plan,
            auth,
            agent: https::agent(!cfg!(test)),
        })
    }
    #[inline(never)]
    pub fn prepare(
        &self,
        context: super::projection::Prompt,
        tools: crate::provider::ToolSet,
        project: &std::path::Path,
    ) -> Result<Ready> {
        self.auth.current(project)?;
        let url = self.plan.url();
        #[cfg(test)]
        let url = {
            let port = tests::PORT
                .get()
                .expect("Bedrock tests require a loopback fixture");
            let (_, path) = url.split_once(".amazonaws.com").unwrap();
            format!("http://127.0.0.1:{port}{path}")
        };
        let body = self
            .codec
            .render(
                tools,
                "/messages/0/content/0/text",
                if self.plan.checkpoint {
                    context.content()
                } else {
                    context.as_str()
                },
                || template(tools, self.plan.checkpoint),
            )
            .ok_or_else(|| Problem::exhausted("Bedrock request exceeds its byte budget."))?;
        drop(context);
        crate::source::safe_text(&body)?;
        if self.auth.credentials.exposed(body.as_bytes()) {
            return Err(Problem::blocked(
                "Withheld a credential in the Bedrock request.",
            ));
        }
        let digest = digest("bolt.bedrock.request/1", &[url.as_bytes(), body.as_bytes()]);
        Ok(Ready {
            agent: self.agent.clone(),
            auth: self.auth.clone(),
            headers: match &self.auth.credentials {
                Credentials::Bearer(_) => None,
                Credentials::Iam(keys) => {
                    Some(keys.sign(&self.plan, &body, std::time::SystemTime::now())?)
                }
            },
            url,
            body,
            digest,
        })
    }
}
fn lost() -> Problem {
    Problem::recovery(
        "Bedrock outcome or usage is unconfirmed. AWS may have charged this request. No retry.",
    )
}
impl Ready {
    #[inline(never)]
    pub fn decide(self, clock: &Clock, metrics: &mut Metrics, usage: &mut Usage) -> Result<String> {
        metrics.bytes_in = self.body.len() as u64;
        let start = clock.elapsed();
        let (status, headers, first, bytes) = https::wait(clock, 150, move |c| {
            let request = self
                .agent
                .post(&self.url)
                .header("Content-Type", "application/json");
            let request = match (&self.auth.credentials, &self.headers) {
                (Credentials::Bearer(token), None) => {
                    request.header("Authorization", format!("Bearer {}", token.as_str()))
                }
                (Credentials::Iam(keys), Some(headers)) => {
                    let request = request
                        .header("Authorization", headers.authorization.as_str())
                        .header("x-amz-date", &headers.date)
                        .header("x-amz-content-sha256", &headers.content_hash);
                    match keys.session.as_ref() {
                        Some(token) => request.header("x-amz-security-token", token.as_str()),
                        None => request,
                    }
                }
                _ => return Err(lost()),
            };
            let reply = request.send(self.body.as_str()).map_err(|_| lost())?;
            let headers = c.elapsed().saturating_sub(start);
            let mut first = None;
            let status = reply.status().as_u16();
            if status != 200 {
                return Ok((status, headers, first, Vec::new()));
            }
            if reply
                .headers()
                .get("content-encoding")
                .is_some_and(|v| v != "identity")
                || !reply
                    .headers()
                    .get("content-type")
                    .and_then(|v| v.to_str().ok())
                    .is_some_and(|s| {
                        s.split(';')
                            .next()
                            .unwrap_or("")
                            .trim()
                            .eq_ignore_ascii_case("application/json")
                    })
            {
                return Err(lost());
            }
            let mut bytes = Vec::with_capacity(4096);
            https::Body {
                stream: reply.into_body().into_reader(),
                clock: c,
                start,
                first: &mut first,
            }
            .take(super::RESPONSE_BYTES as u64 + 1)
            .read_to_end(&mut bytes)
            .map_err(|_| lost())?;
            if bytes.len() > super::RESPONSE_BYTES || self.auth.credentials.exposed(&bytes) {
                return Err(lost());
            }
            Ok((status, headers, first, bytes))
        })
        .map_err(|_| lost())?;
        metrics.bytes_out = bytes.len() as u64;
        metrics.response_clock = Some(crate::runtime::ResponseClock::HttpBody);
        metrics.headers_us = Some(headers);
        metrics.first_byte_us = first;
        match status {
            200 => decode(&bytes, usage, metrics),
            401 | 403 => Err(provider_error(
                "Bedrock denied access. Check your AWS sign-in, region and model permissions. Use /login bedrock to reconnect.",
            )),
            429 => Err(provider_error(
                "Bedrock quota or throttle limit reached. No retry.",
            )),
            400 | 404 => Err(provider_error(
                "Bedrock rejected the model or Converse tool configuration.",
            )),
            _ => Err(lost()),
        }
    }
}
fn decode(bytes: &[u8], usage: &mut Usage, metrics: &mut Metrics) -> Result<String> {
    let reply: Value = crate::wire::parse(bytes).map_err(|_| lost())?;
    let count = |k: &str| {
        reply["usage"][k]
            .as_u64()
            .filter(|&n| n <= u32::MAX as u64)
            .ok_or_else(lost)
    };
    let optional = |key: &str| reply["usage"].get(key).map(|_| count(key)).transpose();
    let cached_input = optional("cacheReadInputTokens")?;
    let written_input = optional("cacheWriteInputTokens")?;
    // Converse reports uncached input separately from both cache classes.
    // Each part fits u32, so this addition cannot overflow u64.
    let input = count("inputTokens")? + cached_input.unwrap_or(0) + written_input.unwrap_or(0);
    let output = count("outputTokens")?;
    if output > MAX_OUTPUT || count("totalTokens")? != input + output {
        return Err(lost());
    }
    usage.observe(
        metrics,
        crate::store::Tokens {
            input,
            output,
            cached_input,
            written_input,
            write_lifetimes: None,
            reasoning: None,
        },
    )?;
    let invalid =
        || provider_error("Bedrock did not return a single complete NymCode tool decision.");
    let msg = &reply["output"]["message"];
    let blocks = msg["content"].as_array().ok_or_else(invalid)?;
    if reply["stopReason"] != "tool_use"
        || msg["role"] != "assistant"
        || blocks.len() != 1
        || blocks[0].as_object().is_none_or(|v| v.len() != 1)
    {
        return Err(invalid());
    }
    let tool = &blocks[0]["toolUse"];
    if tool["name"] != "nymcode_action"
        || tool["toolUseId"].as_str().is_none_or(str::is_empty)
        || tool["input"].as_object().is_none_or(|v| v.len() != 1)
        || !tool["input"]["action"].is_object()
    {
        return Err(invalid());
    }
    Ok(tool["input"]["action"].to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    use clap::Parser;
    use std::{
        io::{BufRead, BufReader, Write},
        net::TcpListener,
        process::Command,
        sync::OnceLock,
        time::Duration,
    };
    pub(super) static PORT: OnceLock<u16> = OnceLock::new();
    const FAKE: &str = "fixture-not-a-live-key";
    const STATIC_ID: &str = "ASIAEXAMPLEFORTESTS1";
    const STATIC_SECRET: &str = "only-a-synthetic-credential";
    const TEMPORARY: &str = "only-a-synthetic-session";
    const MODEL: &str = "amazon.example-v1:0";

    #[test]
    fn credential_comparison_is_task_private_and_key_specific() {
        let pin = CredentialPin::new("one", FAKE);
        pin.confirm("one", FAKE).unwrap();
        assert!(pin.confirm("two", FAKE).is_err());
        assert!(pin.confirm("one", "other-synthetic-key").is_err());
        assert_ne!(pin, CredentialPin::new("two", FAKE));
        assert!(!serde_json::to_string(&pin).unwrap().contains(FAKE));
        assert_eq!(format!("{pin:?}"), "CredentialPin(<private>)");
    }

    #[test]
    fn destination_is_a_fixed_aws_origin() {
        for region in [
            "",
            "us-east-1.example.com",
            "us-west-2/",
            "us-east-1@localhost",
        ] {
            assert!(Plan::new(region, MODEL).is_err());
        }
        for model in ["", "..", "x/y", "x?query", "x%2Fy", "x#frag", "x\r\n"] {
            assert!(Plan::new("us-east-1", model).is_err());
        }
        assert_eq!(
            Plan::new("us-east-1", MODEL).unwrap().url(),
            "https://bedrock-runtime.us-east-1.amazonaws.com/model/amazon.example-v1%3A0/converse"
        );
    }

    fn response() -> Value {
        json!({"stopReason":"tool_use","usage":{"inputTokens":42,"outputTokens":17,"totalTokens":59},
        "output":{"message":{"role":"assistant","content":[{"toolUse":{"toolUseId":"t1","name":"nymcode_action","input":{"action":{"op":"change","base":"r0","edits":[{"span":"s1","old":"Grey","new":"Gray"}]}}}}]}}})
    }
    #[test]
    fn incomplete_and_ambiguous_replies_never_become_actions() {
        for path in [
            "/usage/totalTokens",
            "/stopReason",
            "/output/message/role",
            "/output/message/content/0/toolUse/name",
            "/output/message/content/0/toolUse/toolUseId",
        ] {
            let mut r = response();
            *r.pointer_mut(path).unwrap() = Value::Null;
            assert!(
                decode(
                    &serde_json::to_vec(&r).unwrap(),
                    &mut Usage::default(),
                    &mut Metrics::default()
                )
                .is_err()
            );
        }
        let mut r = response();
        r["output"]["message"]["content"]
            .as_array_mut()
            .unwrap()
            .push(json!({"text":"ignore"}));
        assert!(
            decode(
                &serde_json::to_vec(&r).unwrap(),
                &mut Usage::default(),
                &mut Metrics::default()
            )
            .is_err()
        );
        let dup = response().to_string().replacen('{', "{\"usage\":{},", 1);
        assert!(
            decode(
                dup.as_bytes(),
                &mut Usage::default(),
                &mut Metrics::default()
            )
            .is_err()
        );
    }

    #[test]
    fn separate_cache_classes_must_match_the_normalized_converse_total() {
        let mut data = response();
        data["usage"] = json!({"inputTokens":42, "cacheReadInputTokens":100, "cacheWriteInputTokens":30, "outputTokens":17, "totalTokens":189});
        let (mut usage, mut metrics) = (Usage::default(), Metrics::default());
        decode(
            &serde_json::to_vec(&data).unwrap(),
            &mut usage,
            &mut metrics,
        )
        .unwrap();
        let t = metrics.tokens.unwrap();
        assert_eq!(
            (t.input, t.output, t.cached_input, t.written_input),
            (172, 17, Some(100), Some(30))
        );
        assert_eq!(usage.cached_input_tokens, 100);
        for (key, value) in [
            ("totalTokens", json!(59)),
            ("totalTokens", json!(188)),
            ("cacheReadInputTokens", json!(-1)),
            ("cacheWriteInputTokens", json!(null)),
            ("cacheWriteInputTokens", json!(1_u64 << 32)),
            ("cacheWriteInputTokens", json!("30")),
        ] {
            let mut bad = data.clone();
            bad["usage"][key] = value;
            let mut usage = Usage::default();
            let mut metrics = Metrics::default();
            assert!(decode(&serde_json::to_vec(&bad).unwrap(), &mut usage, &mut metrics).is_err());
            assert!(metrics.tokens.is_none());
            assert_eq!(usage.reported_turns, 0);
        }
    }

    #[test]
    fn requesting_a_checkpoint_always_needs_the_priced_route() {
        let mut plan = Plan::new("us-east-1", MODEL).unwrap();
        plan.checkpoint = true;
        assert!(plan.validate().is_err());
        let tools = crate::provider::ToolSet::new(false, false);
        let ordinary = template(tools, false);
        let cached = template(tools, true);
        assert!(ordinary.get("system").is_none());
        assert_eq!(cached["system"][0]["text"], super::super::policy(tools));
        assert_eq!(
            cached["system"][1],
            json!({"cachePoint":{"type":"default"}})
        );
        assert_eq!(ordinary["toolConfig"], cached["toolConfig"]);
    }

    // scripts/check_bedrock_login.py drives the real UI via a pseudo-terminal.
    // The override lives in the test binary only. Never give production
    // credentials to this fixture.
    #[test]
    #[ignore = "requires the Bedrock PTY and loopback test fixture"]
    fn interactive_profile() {
        let Ok(port) = std::env::var("NYMCODE_TEST_CHAT_PORT") else {
            return;
        };
        assert_eq!(std::env::var("AWS_PROFILE").as_deref(), Ok("work"));
        PORT.set(port.parse().unwrap()).unwrap();
        let state = std::env::current_dir()
            .unwrap()
            .parent()
            .unwrap()
            .join("state");
        let cli = crate::Cli::try_parse_from([
            "nymcode",
            "--state",
            state.to_str().unwrap(),
            "chat",
            "--print",
        ])
        .unwrap();
        assert_eq!(crate::run_cli(cli), std::process::ExitCode::SUCCESS);
    }

    // The parent provides only a loopback port and a synthetic credential.
    #[test]
    #[ignore = "requires a loopback socket for the local Bedrock fixture"]
    fn converse_and_replay() {
        if let Ok(port) = std::env::var("NYMCODE_TEST_CONVERSE_PORT") {
            assert!(matches!(
                std::env::var(TOKEN).as_deref(),
                Ok(FAKE | "rotated-fixture-key") | Err(_)
            ));
            PORT.set(port.parse().unwrap()).unwrap();
            let mut cli = crate::Cli::try_parse_from([
                "nymcode",
                "--state",
                std::env::current_dir()
                    .unwrap()
                    .parent()
                    .unwrap()
                    .join("state")
                    .to_str()
                    .unwrap(),
                "--json",
                "fix",
                "Update color",
                "--provider",
                "bedrock",
                "--allow-metered",
                "--region",
                "us-east-1",
                "--model",
                MODEL,
                "--file",
                "names.ts",
                "--focus",
                "names.ts",
                "--contract",
                "cases.json",
                "--max-decisions",
                "1",
            ])
            .unwrap();
            if std::env::var_os("NYMCODE_TEST_PROFILE").is_some()
                && let crate::Command::Fix(t) = &mut cli.command
            {
                t.setup.aws_profile = Some("dev".into());
                t.setup.region = None;
            }
            if std::env::var_os("NYMCODE_TEST_BUDGET").is_some()
                && let crate::Command::Fix(t) = &mut cli.command
            {
                t.setup.bedrock_budget = Some(std::path::PathBuf::from("../rates.json"));
                t.setup.bedrock_cache = std::env::var_os("NYMCODE_TEST_CHECKPOINT").is_some();
            }
            if let Ok(id) = std::env::var("NYMCODE_TEST_FORK")
                && let crate::Command::Fix(t) = &mut cli.command
            {
                t.setup.scope.fork = Some(id);
                // Restoration consumes the only edit. A legitimate fork
                // stops at the allowance before sending another request.
                cli.options.max_edits = Some(1);
            }
            let status = crate::run_cli(cli);
            assert_eq!(
                status,
                std::process::ExitCode::from(
                    std::env::var("NYMCODE_TEST_EXIT")
                        .unwrap()
                        .parse::<u8>()
                        .unwrap()
                )
            );
            return;
        }
        for (status, code, budget, cache, checkpoint, signed) in [
            (200, 0, false, false, false, false),
            (403, 4, false, false, false, false),
            (503, 6, false, false, false, false),
            (200, 0, true, false, false, false),
            (503, 6, true, false, false, false),
            (403, 6, true, false, false, false),
            (200, 0, true, true, false, false),
            (200, 0, true, true, true, false),
            (503, 6, true, true, true, false),
            (200, 0, true, true, true, true),
        ] {
            let temp = tempfile::tempdir().unwrap();
            let root = temp.path().join("project");
            std::fs::create_dir(&root).unwrap();
            std::fs::write(root.join("names.ts"), "const color = 'Grey';\n").unwrap();
            let contract = json!({"kind":"text","cases":[
                {"name":"old","path":"names.ts","literal":"Grey","before":1,"after":0},
                {"name":"new","path":"names.ts","literal":"Gray","before":0,"after":1},
                {"name":"keep","path":"names.ts","literal":"const color","before":1,"after":1}
            ]});
            std::fs::write(root.join("cases.json"), contract.to_string()).unwrap();
            let now = crate::runtime::wall_ms();
            let mut rates = json!({"schema":"bolt.bedrock-budget/1","budget_id":"a".repeat(32),"model":MODEL,"region":"us-east-1","account_label":"fixture",
                "valid_from_ms":now-1,"expires_ms":now+60000,"limit_microusd":10000,"max_input_tokens":1000,
                "input_microusd_per_million":1000000,"output_microusd_per_million":2000000,"other_microusd_per_request":10});
            if cache {
                rates["schema"] = json!("bolt.bedrock-budget/2");
                rates["cache"] = json!({"read_microusd_per_million":100000,"write_microusd_per_million":1500000});
            }
            std::fs::write(temp.path().join("rates.json"), rates.to_string()).unwrap();
            let server = TcpListener::bind("127.0.0.1:0").unwrap();
            let port = server.local_addr().unwrap().port();
            let peer = std::thread::spawn(move || {
                let (mut socket, _) = server.accept().unwrap();
                socket
                    .set_read_timeout(Some(Duration::from_secs(5)))
                    .unwrap();
                let mut input = BufReader::new(&socket);
                let mut headers = String::new();
                loop {
                    let n = input.read_line(&mut headers).unwrap();
                    assert!(n > 0 && headers.len() < 8192);
                    if headers.ends_with("\r\n\r\n") {
                        break;
                    }
                }
                let headers = headers.to_ascii_lowercase();
                assert!(headers.starts_with("post /model/amazon.example-v1%3a0/converse "));
                if signed {
                    assert!(headers.contains(&format!(
                        "authorization: aws4-hmac-sha256 credential={}/",
                        STATIC_ID.to_ascii_lowercase()
                    )));
                    assert!(headers.contains("/us-east-1/bedrock/aws4_request"));
                    assert!(headers.contains(&format!("x-amz-security-token: {TEMPORARY}\r\n")));
                    assert!(!headers.contains(STATIC_SECRET) && !headers.contains(FAKE));
                } else {
                    assert!(headers.contains(&format!("authorization: bearer {FAKE}\r\n")));
                }
                let n: usize = headers
                    .lines()
                    .find_map(|s| s.strip_prefix("content-length: "))
                    .unwrap()
                    .parse()
                    .unwrap();
                assert!(n < 96 * 1024);
                let mut data = vec![0; n];
                input.read_exact(&mut data).unwrap();
                if signed {
                    use sha2::{Digest, Sha256};
                    assert!(headers.contains(&format!(
                        "x-amz-content-sha256: {}\r\n",
                        hex::encode(Sha256::digest(&data))
                    )));
                }
                let body: Value = serde_json::from_slice(&data).unwrap();
                assert_eq!(
                    body["toolConfig"]["toolChoice"]["tool"]["name"],
                    "nymcode_action"
                );
                assert!(
                    body["messages"][0]["content"][0]["text"]
                        .as_str()
                        .unwrap()
                        .contains("Grey")
                );
                assert_eq!(body.get("system").is_some(), checkpoint);
                if checkpoint {
                    assert_eq!(body["system"][1], json!({"cachePoint":{"type":"default"}}));
                    let user = body["messages"][0]["content"][0]["text"].as_str().unwrap();
                    assert!(serde_json::from_str::<Value>(user).is_ok());
                    assert!(!body["system"].to_string().contains("Grey"));
                }
                let mut reply = response();
                if cache {
                    reply["usage"] = json!({"inputTokens":42,"outputTokens":17,"cacheReadInputTokens":100,"cacheWriteInputTokens":30,"totalTokens":189});
                }
                let reply = reply.to_string();
                write!(socket,"HTTP/1.1 {status} Reply\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{reply}",reply.len()).unwrap();
            });
            let mut child = Command::new(std::env::current_exe().unwrap());
            child
                .env_remove("NYMCODE_TEST_BUDGET")
                .env_remove("NYMCODE_TEST_FORK")
                .env_remove("NYMCODE_TEST_CHECKPOINT");
            let config = temp.path().join("config");
            let credentials = temp.path().join("credentials");
            let write_session = |value: &str| {
                std::fs::write(&credentials,format!("[dev]\naws_access_key_id={STATIC_ID}\naws_secret_access_key={STATIC_SECRET}\naws_session_token={value}\n")).unwrap()
            };
            child
                .env_remove("NYMCODE_TEST_PROFILE")
                .env("AWS_CONFIG_FILE", &config)
                .env("AWS_SHARED_CREDENTIALS_FILE", &credentials);
            if signed {
                std::fs::write(&config, "[profile dev]\nregion=us-east-1\n").unwrap();
                write_session(TEMPORARY);
                child.env("NYMCODE_TEST_PROFILE", "dev");
            }
            if checkpoint {
                child.env("NYMCODE_TEST_CHECKPOINT", "1");
            }
            if budget {
                child.env("NYMCODE_TEST_BUDGET", "1");
            }
            let out = child
                .current_dir(&root)
                .args([
                    "--exact",
                    "--ignored",
                    "provider::bedrock::tests::converse_and_replay",
                    "--nocapture",
                ])
                .env("NYMCODE_TEST_CONVERSE_PORT", port.to_string())
                .env("NYMCODE_TEST_EXIT", code.to_string())
                .env(TOKEN, FAKE)
                .env("AWS_ENDPOINT_URL", "http://127.0.0.1:1")
                .output()
                .unwrap();
            let log = String::from_utf8_lossy(&out.stdout);
            assert!(
                out.status.success(),
                "{log} {}",
                String::from_utf8_lossy(&out.stderr)
            );
            assert!(!log.contains(FAKE));
            peer.join().unwrap();
            assert_eq!(
                std::fs::read_to_string(root.join("names.ts")).unwrap(),
                "const color = 'Grey';\n"
            );
            let task = log
                .lines()
                .filter_map(|line| serde_json::from_str::<Value>(line).ok())
                .find_map(|v| v["task"].as_str().map(str::to_owned))
                .expect("task id");
            let db =
                crate::store::Store::open(Some(&temp.path().join("state")), None, false).unwrap();
            let receipt = db.read(&task).unwrap();
            assert_eq!(receipt.usage.api_key_calls, 1);
            if budget {
                let entry = crate::store::meter::show(&db, &"a".repeat(32)).unwrap();
                assert_eq!(entry["open_reservation"].is_null(), status == 200);
                assert_eq!(
                    receipt.public()["usage"]["held_microusd"],
                    if status == 200 {
                        0
                    } else if cache {
                        9702
                    } else {
                        9202
                    }
                );
                assert_eq!(
                    receipt.public()["usage"]["estimated_microusd"],
                    if status != 200 {
                        0
                    } else if cache {
                        141
                    } else {
                        86
                    }
                );
                assert!(receipt.usage.billed_microusd.is_none());
                let view = receipt.public();
                if status == 200 {
                    assert!(receipt.valid_estimates());
                    let mut legacy = receipt.clone();
                    let index = legacy
                        .trace
                        .spans
                        .iter()
                        .position(|s| s.operation == "bedrock")
                        .unwrap();
                    legacy.trace.spans[index].metrics.tokens = None;
                    legacy.checker = "0".repeat(64);
                    assert!(
                        !legacy.valid_estimates(),
                        "per-turn evidence was incomplete"
                    );
                    legacy.trace.spans[index].metrics.effect_id = None;
                    legacy.usage.cached_input_tokens = 0;
                    assert_eq!(legacy.valid_estimates(), !cache);
                    legacy.usage.cached_input_tokens = 1;
                    assert!(!legacy.valid_estimates());
                    legacy.usage.cached_input_tokens = 0;
                    legacy.usage.input_tokens += 1;
                    assert!(!legacy.valid_estimates());
                    legacy.usage.input_tokens -= 1;
                    legacy.checker.clone_from(&receipt.checker);
                    assert!(
                        !legacy.valid_estimates(),
                        "current evidence needs a complete trace"
                    );
                }
                if cache && status == 200 {
                    let usage = &view["usage"];
                    assert_eq!(usage["input_tokens"], 172);
                    assert_eq!(usage["new_input_tokens"], 72);
                    assert_eq!(usage["cached_input_tokens"], 100);
                    assert_eq!(usage["cache_write_input_tokens"], 30);
                    assert_eq!(usage["ordinary_input_tokens"], 42);
                    assert_eq!(usage["cache_write_reports"], 1);
                    assert_eq!(usage["cache"]["positive_reads"], 1);
                    assert_eq!(entry["estimated_microusd"], 141);
                }
            }
            assert_eq!(receipt.limits.paid_api_limit_microusd, None);
            assert_eq!(receipt.bedrock.as_ref().unwrap().model, MODEL);
            assert_eq!(receipt.status.code(), code);
            assert_eq!(
                receipt.usage.output_tokens,
                if status == 200 { 17 } else { 0 }
            );
            assert_eq!(receipt.pending.is_some(), code == 6);
            assert!(!serde_json::to_string(&receipt).unwrap().contains(FAKE));
            let pin = receipt.bedrock_pin.as_ref().unwrap();
            if signed {
                for secret in [STATIC_ID, STATIC_SECRET, TEMPORARY] {
                    assert!(!serde_json::to_string(&receipt).unwrap().contains(secret));
                    assert!(!log.contains(secret));
                }
                for (session, expected) in [(TEMPORARY, 3), ("rotated-session", 2)] {
                    write_session(session);
                    let result = child
                        .env("NYMCODE_TEST_FORK", &task)
                        .env("NYMCODE_TEST_EXIT", expected.to_string())
                        .output()
                        .unwrap();
                    assert!(
                        result.status.success(),
                        "{}",
                        String::from_utf8_lossy(&result.stderr)
                    );
                }
                continue;
            }
            pin.confirm(&task, FAKE).unwrap();
            assert!(receipt.public().get("bedrock_pin").is_none());
            assert!(!log.contains(&serde_json::to_string(&pin).unwrap()));
            if status == 200 {
                for (credential, expected) in
                    [(Some(FAKE), 3), (Some("rotated-fixture-key"), 2), (None, 2)]
                {
                    child
                        .env("NYMCODE_TEST_FORK", &task)
                        .env("NYMCODE_TEST_EXIT", expected.to_string());
                    if let Some(key) = credential {
                        child.env(TOKEN, key);
                    } else {
                        child.env_remove(TOKEN);
                    }
                    let output = child.output().unwrap();
                    let events = String::from_utf8_lossy(&output.stdout);
                    assert!(
                        output.status.success(),
                        "{events} {}",
                        String::from_utf8_lossy(&output.stderr)
                    );
                    assert!(!events.contains(FAKE) && !events.contains("rotated-fixture-key"));
                    if expected == 2 {
                        assert!(events.contains("credential continuity"), "{events}");
                        assert!(!events.contains("api_key_calls"), "{events}");
                    } else {
                        assert!(events.contains("restored revision consumed"), "{events}");
                    }
                }
            }
        }
    }
}
