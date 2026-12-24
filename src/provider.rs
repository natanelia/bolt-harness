//! The model supplies one proposal at a time. No model owns the checkout,
//! command dispatcher, guest credentials, checker, approval or task verdict.
pub mod bedrock;
pub mod chatgpt;
mod https;
mod legacy;
pub mod local;
use crate::{
    edit::Edit,
    problem::{Problem, Result, Status, digest},
    runtime::{Clock, Metrics},
    source,
    store::Usage,
};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    fs,
    io::{BufRead, Read, Write},
    path::{Path, PathBuf},
    process::{Command, Stdio},
    sync::mpsc::{self, Receiver, SyncSender},
    thread,
    time::{Duration, Instant},
};

pub const ACTION_BYTES: usize = 32 * 1024;
const RESPONSE_BYTES: usize = 256 * 1024;
pub const PROMPT_BYTES: usize = 64 * 1024;
const POLICY: &str = include_str!("codex.txt");
pub const NAME: &str = "codex";
#[derive(Copy, Clone, Debug, clap::ValueEnum, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Route {
    #[value(name = "chatgpt")]
    ChatGpt,
    Bedrock,
    Local,
    Codex,
    Session,
}
impl Route {
    pub fn name(self) -> &'static str {
        match self {
            Self::ChatGpt => "chatgpt",
            Self::Bedrock => "bedrock",
            Self::Local => "local",
            Self::Codex => NAME,
            Self::Session => "session",
        }
    }
}

#[derive(Serialize, Deserialize, Debug)]
#[serde(untagged, deny_unknown_fields)]
pub enum Inspection {
    Range {
        path: String,
        #[serde(default)]
        start: usize,
        #[serde(default)]
        end: usize,
        #[serde(default)]
        query: String,
        #[serde(default, skip_serializing_if = "std::ops::Not::not")]
        include_line: bool,
    },
    Files {
        files: Vec<String>,
    },
    Literals {
        queries: Vec<String>,
        #[serde(default, skip_serializing_if = "std::ops::Not::not")]
        include_line: bool,
    },
}

#[derive(Serialize, Deserialize, Debug)]
#[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
pub enum Action {
    Inspect(Inspection),
    Change {
        base: String,
        edits: Vec<Edit>,
    },
    Run {
        name: String,
    },
    Discover {
        name: String,
    },
    Finish {
        answer: String,
        #[serde(default)]
        refs: Vec<String>,
    },
}
impl Action {
    pub fn name(&self) -> &'static str {
        match self {
            Self::Inspect(_) => "inspect",
            Self::Change { .. } => "change",
            Self::Run { .. } => "run",
            Self::Discover { .. } => "discover",
            Self::Finish { .. } => "finish",
        }
    }
    pub fn parse(raw: &str) -> Result<Self> {
        if raw.len() > ACTION_BYTES {
            return Err(Problem::exhausted("Decision exceeds 32 KiB."));
        }
        let action:Self=crate::wire::parse(raw.as_bytes()).map_err(|e|{
            let class=match e.classify(){
                serde_json::error::Category::Data=>"wrong fields, operation or argument type",
                serde_json::error::Category::Eof=>"incomplete JSON",
                _=>"invalid JSON",
            };
            Problem::partial(format!("Decision rejected at line {}, column {} ({class}). Use one complete action. Example {{\"op\":\"discover\",\"name\":\"workspace\"}}.",e.line(),e.column()))
        })?;
        match &action {
            Self::Inspect(Inspection::Range { path, query, .. }) => {
                source::safe_text(path)?;
                source::safe_text(query)?;
            }
            Self::Inspect(Inspection::Literals { queries, .. }) => {
                if !(2..=4).contains(&queries.len()) {
                    return Err(Problem::blocked("Group 2–4 independent literal searches."));
                }
                // No partial results or handles for a rejected request.
                for (i, query) in queries.iter().enumerate() {
                    crate::edit::validate_literal(query)?;
                    source::safe_text(query)?;
                    if queries[..i].contains(query) {
                        return Err(Problem::blocked("Use distinct literals in a search group."));
                    }
                }
            }
            Self::Inspect(Inspection::Files { files }) => {
                if !(1..=16).contains(&files.len()) {
                    return Err(Problem::blocked(
                        "Select 1–16 distinct files for an inspection.",
                    ));
                }
                for path in files {
                    source::safe_text(path)?;
                }
            }
            Self::Finish { answer, refs } => {
                source::safe_text(answer)?;
                if answer.len() > 4096 || refs.len() > 16 {
                    return Err(Problem::exhausted(
                        "Conclusion exceeds 4 KiB or 16 references.",
                    ));
                }
            }
            Self::Change { edits, .. } => {
                for edit in edits {
                    source::safe_text(&edit.new)?;
                    source::safe_text(&edit.old)?;
                }
            }
            Self::Run { .. } | Self::Discover { .. } => (),
        }
        Ok(action)
    }
}

fn object(fields: Value) -> Value {
    let required: Vec<_> = fields.as_object().unwrap().keys().cloned().collect();
    json!({"type":"object","additionalProperties":false,"properties":fields,"required":required})
}
pub fn schema(read_only: bool) -> Value {
    action_schema(read_only, false)
}

// Native requests use strict Structured Outputs. One inspect can answer
// several independent questions without additional remote round trips.
pub fn direct_schema(read_only: bool) -> Value {
    let mut schema = schema(read_only);
    if read_only {
        schema["properties"]["action"]["anyOf"]
            .as_array_mut()
            .unwrap()
            .push(object(json!({"op":{"type":"string","enum":["inspect"]},
                "queries":{"type":"array","items":{"type":"string"},"minItems":2,"maxItems":4},
                "include_line":{"type":"boolean"}})));
    }
    schema
}

pub fn session_schema(read_only: bool) -> Value {
    action_schema(read_only, true)
}

fn action_schema(read_only: bool, session: bool) -> Value {
    let text = json!({"type":"string"});
    let number = json!({"type":"integer"});
    let op = |name: &str| json!({"type":"string","enum":[name]});
    let mut inspect =
        object(json!({"op":op("inspect"),"path":text,"start":number,"end":number,"query":text}));
    if session {
        // Optional on the attached transport. Keep the provider's strict schema unchanged.
        inspect["properties"]["include_line"] = json!({"type":"boolean","description":"During ask only, set start and end to 0 with a literal query. If exactly one occurrence matches and its line fits 1 KiB, citation contains its exact text and span. Otherwise inspect a location separately."});
        inspect["properties"]["files"] = json!({
            "type":"array","items":text,"minItems":1,"maxItems":16,"uniqueItems":true,
            "description":"During ask only, supply files alone for a complete read of up to 128 KiB total. On MCP, heavily escaped groups may require a smaller request. Join file parts in offset order until result.more is false. Cite their span handles."
        });
        inspect["properties"]["queries"] = json!({
            "type":"array","items":{"type":"string","minLength":1,"maxLength":160},
            "minItems":2,"maxItems":4,"uniqueItems":true,
            "description":"During ask only, search the full selection for 2–4 independent single-line literals, up to 160 UTF-8 bytes each. Use queries alone or with include_line. Results follow input order and have separate hit limits."
        });
        inspect["required"] = json!(["op"]);
        inspect["oneOf"] = json!([
            {"required":["path"],"not":{"anyOf":[{"required":["files"]},{"required":["queries"]}]}},
            {"required":["files"],"not":{"anyOf":[{"required":["path"]},{"required":["start"]},{"required":["end"]},{"required":["query"]},{"required":["include_line"]},{"required":["queries"]}]}},
            {"required":["queries"],"not":{"anyOf":[{"required":["path"]},{"required":["start"]},{"required":["end"]},{"required":["query"]},{"required":["files"]}]}}
        ]);
    }
    let mut actions = vec![
        inspect,
        object(
            json!({"op":op("discover"),"name":{"type":"string","enum":["workspace","tools","checks"]}}),
        ),
        object(json!({"op":op("finish"),"answer":text,"refs":{"type":"array","items":text}})),
    ];
    if !read_only {
        let edit = object(json!({"span":text,"old":text,"new":text}));
        actions.push(object(
            json!({"op":op("change"),"base":text,"edits":{"type":"array","items":edit}}),
        ));
        actions.push(object(json!({"op":op("run"),"name":op("required")})));
    }
    object(json!({"action":{"anyOf":actions}}))
}

pub fn prompt(input: &Value) -> Result<String> {
    let text = format!(
        "{POLICY}\n{}\n",
        serde_json::to_string(input).map_err(|_| Problem::blocked("Cannot serialize request."))?
    );
    if text.len() > PROMPT_BYTES {
        return Err(Problem::exhausted("Current model context exceeds 64 KiB."));
    }
    // All untrusted fields are already scanned individually. Scan the full
    // serialized projection again before dispatching a provider request.
    source::safe_text(&text)?;
    Ok(text)
}

/// Keep personal subscription credentials out of detected CI environments.
/// These conventional markers are a guardrail, not a reliable attestation.
pub fn in_ci() -> bool {
    [
        "CI",
        "GITHUB_ACTIONS",
        "GITLAB_CI",
        "BUILDKITE",
        "CIRCLECI",
        "JENKINS_URL",
        "TF_BUILD",
    ]
    .iter()
    .filter_map(std::env::var_os)
    .any(|v| {
        !matches!(
            v.to_string_lossy().trim().to_ascii_lowercase().as_str(),
            "" | "false" | "0" | "no"
        )
    })
}

pub fn find_cli(selected: Option<&Path>, root: Option<&Path>) -> Result<PathBuf> {
    let trusted = |p: &Path| {
        if !p.is_absolute() || !p.is_file() {
            return None;
        }
        let file = p.canonicalize().ok()?;
        if root.is_some_and(|r| file.starts_with(r) || p.starts_with(r)) {
            return None;
        }
        Some(file)
    };
    if let Some(p) = selected {
        return trusted(p).ok_or_else(|| {
            Problem::blocked(
                "Use an absolute path to a trusted Codex executable outside the project.",
            )
        });
    }
    let name = if cfg!(windows) { "codex.exe" } else { "codex" };
    let path = std::env::var_os("PATH").unwrap_or_default();
    std::env::split_paths(&path)
        .filter_map(|dir| trusted(&dir.join(name)))
        .next()
        .ok_or_else(|| {
            provider_error(
                "The explicit Codex CLI adapter is unavailable. For direct ChatGPT access run bh login and omit --provider codex.",
            )
        })
}
pub fn provider_error(message: &str) -> Problem {
    Problem::new(Status::Provider, message)
}

fn command(program: &Path, cwd: &Path) -> Command {
    let mut cmd = Command::new(program);
    cmd.env_clear();
    for name in [
        "HOME",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "SystemRoot",
        "WINDIR",
        "CODEX_HOME",
        "LANG",
        "LC_ALL",
        "TMPDIR",
        "TEMP",
        "TMP",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
    ] {
        if let Some(val) = std::env::var_os(name) {
            cmd.env(name, val);
        }
    }
    let mut dirs = vec![program.parent().unwrap().to_owned()];
    #[cfg(unix)]
    dirs.extend(["/usr/local/bin", "/opt/homebrew/bin", "/usr/bin", "/bin"].map(PathBuf::from));
    #[cfg(windows)]
    if let Some(system) = std::env::var_os("SystemRoot") {
        dirs.push(PathBuf::from(system).join("System32"));
    }
    if let Ok(path) = std::env::join_paths(dirs) {
        cmd.env("PATH", path);
    }
    cmd.current_dir(cwd)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(target_os = "linux")]
    crate::guest::restrict_handles(&mut cmd);
    cmd
}

struct Captured {
    data: Vec<u8>,
    count: u64,
    first: Option<u64>,
    diagnostics: Option<crate::runtime::diagnostics::Evidence>,
}
fn drain(
    mut stream: impl Read,
    clock: Clock,
    start: u64,
    limit: usize,
    optional: bool,
) -> std::io::Result<Captured> {
    let mut preview = optional.then(crate::runtime::diagnostics::Preview::default);
    let mut data = Vec::new();
    let mut count = 0;
    let mut first = None;
    let mut scratch = [0u8; 8192];
    loop {
        let n = match stream.read(&mut scratch) {
            Err(e) if e.kind() == std::io::ErrorKind::Interrupted => continue,
            outcome => outcome?,
        };
        if n == 0 {
            break;
        }
        first.get_or_insert_with(|| clock.elapsed().saturating_sub(start));
        count += n as u64;
        if let Some(v) = &mut preview {
            v.push(&scratch[..n]);
        } else {
            let keep = (limit - data.len()).min(n);
            data.extend_from_slice(&scratch[..keep]);
        }
    }
    let diagnostics = preview.map(|preview| {
        let (evidence, classification) = preview.finish();
        data = classification;
        evidence
    });
    Ok(Captured {
        data,
        count,
        first,
        diagnostics,
    })
}
struct Output {
    stdout: Vec<u8>,
    stderr: Vec<u8>,
    success: bool,
}

/// Start the approved CLI in a fresh directory. Dedicated readers keep
/// draining both streams even when one or both exceed their capture limit.
fn exchange(
    mut cmd: Command,
    input: String,
    clock: &Clock,
    metrics: &mut Metrics,
    timeout: u64,
    live: bool,
) -> Result<Output> {
    clock.guard()?;
    #[cfg(any(target_os = "linux", target_os = "macos"))]
    {
        use std::os::unix::process::CommandExt;
        cmd.process_group(0);
    }
    let launch = clock.elapsed();
    let mut child = cmd
        .spawn()
        .map_err(|_| provider_error("Cannot start the selected Codex CLI."))?;
    let mut stdin = child.stdin.take().unwrap();
    let stdout = child.stdout.take().unwrap();
    let stderr = child.stderr.take().unwrap();
    let c = clock.clone();
    let d = clock.clone();
    let (send, recv) = mpsc::sync_channel(3);
    let tx = send.clone();
    let max = if live { RESPONSE_BYTES } else { 4096 };
    let pipes = [
        thread::Builder::new()
            .stack_size(256 * 1024)
            .spawn(move || {
                let _ = tx.send((0, drain(stdout, c, launch, max, false)));
            }),
        {
            let tx = send.clone();
            thread::Builder::new()
                .stack_size(256 * 1024)
                .spawn(move || {
                    let _ = tx.send((1, drain(stderr, d, launch, 12 * 1024, live)));
                })
        },
        thread::Builder::new()
            .stack_size(256 * 1024)
            .spawn(move || {
                let result = stdin.write_all(input.as_bytes()).map(|_| Captured {
                    data: vec![],
                    count: input.len() as u64,
                    first: None,
                    diagnostics: None,
                });
                drop(stdin);
                let _ = send.send((2, result));
            }),
    ];
    let unknown = || {
        if live {
            Problem::recovery(
                "Codex started without a complete acknowledgement. Subscription usage is unknown. No automatic retry.",
            )
        } else {
            provider_error("Cannot confirm Codex sign-in status.")
        }
    };
    let result = (|| {
        if pipes.iter().any(|p| p.is_err()) {
            return Err(unknown());
        }
        let mut pending = 3;
        #[cfg(any(target_os = "linux", target_os = "macos"))]
        let mut exited_at = None;
        let mut result = Output {
            stdout: vec![],
            stderr: vec![],
            success: false,
        };
        let start = Instant::now();
        loop {
            if start.elapsed() >= Duration::from_secs(timeout) || clock.guard().is_err() {
                return Err(unknown());
            }
            if pending == 0 {
                if let Some(status) = child.try_wait().map_err(|_| unknown())? {
                    result.success = status.success();
                    metrics.command_exit = status.code();
                    return Ok(result);
                }
                thread::sleep(Duration::from_millis(8));
                continue;
            }
            match recv.recv_timeout(Duration::from_millis(20)) {
                Ok((index, Ok(captured))) => {
                    pending -= 1;
                    match index {
                        0 => {
                            if live {
                                metrics.response_clock =
                                    Some(crate::runtime::ResponseClock::CliStdout);
                                metrics.first_byte_us = captured.first;
                            }
                            metrics.bytes_out = captured.count;
                            metrics.stdout_lost = (captured.count > max as u64)
                                .then_some([max as u64, captured.count]);
                            metrics.truncated |= metrics.stdout_lost.is_some();
                            result.stdout = captured.data;
                        }
                        1 => {
                            metrics.bytes_err = captured.count;
                            if let Some(info) = captured.diagnostics {
                                metrics.truncated |= !info.lost.is_empty();
                                metrics.diagnostics = Some(info);
                            } else if captured.count > captured.data.len() as u64 {
                                metrics.stderr_lost =
                                    Some([captured.data.len() as u64, captured.count]);
                                metrics.truncated = true;
                            }
                            result.stderr = captured.data;
                        }
                        _ => metrics.bytes_in = captured.count,
                    }
                }
                Err(mpsc::RecvTimeoutError::Timeout) => {
                    // A descendant may still own a pipe after the client
                    // exited. Give bounded readers a chance to drain bytes
                    // already in the kernel before declaring a lost reply.
                    #[cfg(any(target_os = "linux", target_os = "macos"))]
                    if legacy::exited(&child).unwrap_or(false)
                        && exited_at.get_or_insert_with(Instant::now).elapsed()
                            >= Duration::from_millis(750)
                    {
                        return Err(unknown());
                    }
                }
                _ => return Err(unknown()),
            }
        }
    })();
    if result.is_err() {
        legacy::cancel(&mut child);
    } else {
        for thread in pipes.into_iter().flatten() {
            let _ = thread.join();
        }
    }
    result
}

pub struct Codex {
    binary: PathBuf,
    model: Option<String>,
    directory: tempfile::TempDir,
    location: PathBuf,
    pub version: String,
}

/// Validate all locations used by the approved CLI before creating a
/// staging directory. Neither CWD nor a project path may supply its account.
fn outside_project(root: Option<&Path>, path: &Path) -> Result<()> {
    let Some(root) = root else { return Ok(()) };
    let problem = || {
        Problem::blocked(
            "Select trusted credential, temporary and executable locations outside the project.",
        )
    };
    if !path.is_absolute()
        || path
            .components()
            .any(|c| matches!(c, std::path::Component::ParentDir))
    {
        return Err(problem());
    }
    let mut existing = path;
    while !existing.try_exists().map_err(|_| problem())? {
        existing = existing.parent().ok_or_else(problem)?;
    }
    let resolved = existing.canonicalize().map_err(|_| problem())?;
    let project = root.canonicalize().map_err(|_| problem())?;
    if resolved.starts_with(&project) || path.starts_with(root) {
        return Err(problem());
    }
    Ok(())
}

fn stage(binary: &Path, root: Option<&Path>, clock: &Clock) -> Result<(tempfile::TempDir, String)> {
    outside_project(root, binary)?;
    outside_project(root, &std::env::temp_dir())?;
    for key in [
        "HOME",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "CODEX_HOME",
        "TMPDIR",
        "TEMP",
        "TMP",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
    ] {
        if let Some(value) = std::env::var_os(key).filter(|v| !v.is_empty()) {
            outside_project(root, Path::new(&value))?;
        }
    }
    let directory = tempfile::Builder::new()
        .prefix("bolt-codex-")
        .tempdir()
        .map_err(|e| Problem::io("Cannot create private Codex staging directory", e))?;
    outside_project(root, directory.path())?;
    let mut version = command(binary, directory.path());
    version.arg("--version");
    let mut metrics = Metrics::default();
    let out = exchange(version, String::new(), clock, &mut metrics, 8, false)?;
    let version = String::from_utf8_lossy(&out.stdout).trim().to_owned();
    if !out.success
        || metrics.truncated
        || !version.starts_with("codex-cli ")
        || version.len() > 96
        || !version
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b" ._-+".contains(&b))
    {
        return Err(provider_error("Use a compatible official Codex CLI."));
    }
    Ok((directory, version))
}

impl Codex {
    pub fn open(
        binary: PathBuf,
        model: Option<String>,
        read_only: bool,
        clock: &Clock,
        root: Option<&Path>,
    ) -> Result<Self> {
        if model.as_ref().is_some_and(|m| {
            m.is_empty()
                || m.len() > 80
                || !m
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"-_.".contains(&b))
        }) {
            return Err(Problem::blocked("Unsupported Codex model ID."));
        }
        let (directory, version) = stage(&binary, root, clock)?;
        legacy::probe(&binary, directory.path(), clock)?.require_chatgpt()?;
        let location = directory.path().join("action.schema.json");
        fs::write(&location, serde_json::to_vec(&schema(read_only)).unwrap())
            .map_err(|e| Problem::io("Cannot stage Codex schema", e))?;
        Ok(Self {
            binary,
            model,
            directory,
            location,
            version,
        })
    }

    pub fn check_login(&self, clock: &Clock) -> Result<()> {
        legacy::probe(&self.binary, self.directory.path(), clock)?.require_chatgpt()
    }

    pub fn decide(
        &self,
        input: String,
        clock: &Clock,
        metrics: &mut Metrics,
        usage: &mut Usage,
    ) -> Result<String> {
        let mut cmd = command(&self.binary, self.directory.path());
        cmd.args([
            "--no-daemon",
            "--ask-for-approval",
            "never",
            "exec",
            "--ignore-user-config",
            "--ephemeral",
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
            "--color",
            "never",
            "--json",
            "-c",
            "forced_login_method=\"chatgpt\"",
            "-c",
            "web_search=\"disabled\"",
            "-c",
            "project_doc_max_bytes=0",
            "-c",
            "shell_environment_policy.inherit=\"none\"",
            "--enable",
            "skip_host_skill_discovery",
        ]);
        for feature in [
            "shell_tool",
            "unified_exec",
            "multi_agent",
            "multi_agent_v2",
            "plugins",
            "hooks",
            "apps",
            "image_generation",
            "browser_use",
            "computer_use",
            "shell_snapshot",
            "skill_search",
        ] {
            cmd.args(["--disable", feature]);
        }
        if let Some(model) = &self.model {
            cmd.args(["--model", model]);
        }
        cmd.arg("--output-schema").arg(&self.location).arg("-");
        usage.codex_invocations += 1;
        let output = exchange(cmd, input, clock, metrics, 150, true)?;
        if metrics.stdout_lost.is_some() {
            return Err(Problem::recovery(
                "Codex event stream exceeded the limit. Usage and result remain unknown.",
            ));
        }
        parse_output(&output, usage)
    }
}

fn parse_output(output: &Output, usage: &mut Usage) -> Result<String> {
    let incomplete = || {
        Problem::recovery(
            "Codex response was incomplete or unexpected. No tool execution or automatic retry.",
        )
    };
    if !output.success && output.stdout.is_empty() {
        let err = String::from_utf8_lossy(&output.stderr);
        if err.contains("failed to initialize")
            || err.contains("unexpected argument")
            || err.contains("not a git repository")
            || err.contains("error: invalid value")
        {
            return Err(provider_error(
                "Codex could not initialize. Check CLI compatibility, local file access and ChatGPT sign-in.",
            ));
        }
        return Err(incomplete());
    }
    let mut started = false;
    let mut active = false;
    let mut result = None;
    let mut settled = false;
    let mut auth_problem = false;
    if !output.stdout.ends_with(b"\n") {
        return Err(incomplete());
    }
    for (i, line) in output.stdout.split_inclusive(|b| *b == b'\n').enumerate() {
        if i >= 512 || line.len() > 96 * 1024 || settled {
            return Err(incomplete());
        }
        let v: Value = crate::wire::parse(line).map_err(|_| incomplete())?;
        match v["type"].as_str() {
            Some("thread.started")
                if !started
                    && v["thread_id"].as_str().is_some_and(|s| {
                        !s.is_empty() && s.len() <= 128 && !s.chars().any(char::is_control)
                    }) =>
            {
                started = true
            }
            Some("turn.started") if started && !active => active = true,
            Some("item.started" | "item.completed" | "item.updated") if active => {
                let item = &v["item"];
                match item["type"].as_str() {
                    Some("reasoning" | "error") => (),
                    Some("agent_message") if active => {
                        if v["type"] == "item.completed" {
                            if result.is_some() {
                                return Err(incomplete());
                            }
                            result = Some(item["text"].as_str().ok_or_else(incomplete)?.to_owned());
                        }
                    }
                    _ => {
                        return Err(Problem::recovery(
                            "Unexpected Codex tool activity. No further operations permitted.",
                        ));
                    }
                }
            }
            Some("error") => {
                auth_problem |= authentication_error(&v);
            }
            Some("turn.failed") if active => {
                if auth_problem || authentication_error(&v) {
                    return Err(provider_error(
                        "Codex rejected the ChatGPT session. Check bh login status and reauthenticate in the official CLI if needed. No fallback was used.",
                    ));
                }
                return Err(provider_error(
                    "Codex declined or failed the turn. No automatic retry or model switch.",
                ));
            }
            Some("turn.completed") if active && result.is_some() && !auth_problem => {
                let u = &v["usage"];
                let input = u["input_tokens"].as_u64().ok_or_else(incomplete)?;
                let cached = u["cached_input_tokens"].as_u64().unwrap_or(0);
                let emitted = u["output_tokens"].as_u64().ok_or_else(incomplete)?;
                if input > 100_000_000 || emitted > 100_000_000 || cached > input {
                    return Err(incomplete());
                }
                usage.input_tokens += input;
                usage.output_tokens += emitted;
                usage.cached_input_tokens += cached;
                usage.reported_turns += 1;
                settled = true;
            }
            _ => return Err(incomplete()),
        }
    }
    if !settled || !output.success {
        return Err(incomplete());
    }
    #[derive(Deserialize)]
    #[serde(deny_unknown_fields)]
    struct Envelope {
        action: Action,
    }
    let envelope: Envelope = crate::wire::parse(result.ok_or_else(incomplete)?.as_bytes())
        .map_err(|_| {
            Problem::partial(
                "Invalid Codex response. Return one action matching the supplied schema.",
            )
        })?;
    Ok(serde_json::to_string(&envelope.action).unwrap())
}
fn authentication_error(event: &Value) -> bool {
    let msg = event.to_string().to_ascii_lowercase();
    [
        "unauthorized",
        "access token",
        "sign in",
        "authentication",
        "401",
    ]
    .iter()
    .any(|s| msg.contains(s))
}

pub struct Session {
    ask: Option<SyncSender<()>>,
    response: Receiver<Result<String>>,
}
impl Session {
    pub fn open() -> Result<Self> {
        let (ask, requests) = mpsc::sync_channel(1);
        let (tx, response) = mpsc::sync_channel(1);
        thread::Builder::new()
            .name("bh-session".into())
            .stack_size(256 * 1024)
            .spawn(move || {
                let mut reader = std::io::stdin().lock();
                for () in requests {
                    let mut bytes = Vec::with_capacity(1024);
                    let end = (&mut reader)
                        .take(ACTION_BYTES as u64 + 1)
                        .read_until(b'\n', &mut bytes);
                    if end.is_err() || !bytes.ends_with(b"\n") || bytes.len() > ACTION_BYTES {
                        let _ = tx.send(Err(if bytes.len() > ACTION_BYTES {
                            Problem::exhausted("Session action is too large.")
                        } else {
                            Problem::partial("Session ended before a complete action arrived.")
                        }));
                        break;
                    }
                    if tx
                        .send(
                            String::from_utf8(bytes)
                                .map_err(|_| Problem::partial("Session actions require UTF-8.")),
                        )
                        .is_err()
                    {
                        break;
                    }
                }
            })
            .map_err(|e| Problem::io("Cannot open session input", e))?;
        Ok(Self {
            ask: Some(ask),
            response,
        })
    }
    pub fn from_client(response: Receiver<Result<String>>) -> Self {
        Self {
            ask: None,
            response,
        }
    }
    pub fn decide(&self, clock: &Clock, metrics: &mut Metrics) -> Result<String> {
        if let Some(ask) = &self.ask {
            ask.send(())
                .map_err(|_| Problem::partial("The controlling session closed."))?;
        }
        loop {
            clock.guard()?;
            match self.response.recv_timeout(Duration::from_millis(40)) {
                Ok(r) => {
                    let s = r?;
                    metrics.bytes_in = s.len() as u64;
                    // The channel delivers a complete action. We cannot
                    // observe the sending client's first byte or token.
                    return Ok(s);
                }
                Err(mpsc::RecvTimeoutError::Timeout) => continue,
                _ => {
                    return Err(Problem::partial(
                        "Session closed before a complete decision.",
                    ));
                }
            }
        }
    }
}

pub fn action_digest(text: &str) -> String {
    digest("bolt.request/1", &[text.as_bytes()])
}
