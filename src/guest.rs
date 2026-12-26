//! A fresh offline Linux VM for each selected private revision.
//! Only sealed source files and the public call inputs cross this boundary.
use crate::problem::{Problem, Result, valid_hex};
use crate::runtime::{Clock, MAX_GUEST_S, Metrics};
use crate::source::{Files, valid_path};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeSet;
use std::{fmt::Write as _, path::Path};

const COLD_IMAGE: &str = "sha256:0784d784eed4a506814ca9a3a081fc02f7aa47eceb67f3de7c3d9f289f789da3";
const CHECKPOINT_IMAGE: &str =
    "sha256:76f580fd5647c763898ef52218a465a8bad1916a9db7d72a4ccaa8445c7c4e4f";
pub const IMAGE: &str = match option_env!("BOLT_TRUSTED_GUEST") {
    Some(id) => id,
    None if cfg!(feature = "checkpoint") => CHECKPOINT_IMAGE,
    None => COLD_IMAGE,
};
pub const PROFILE: &str = if cfg!(feature = "checkpoint") {
    "linux-amd64/qemu-checkpoint/1"
} else {
    "linux-amd64/qemu-project/1"
};
#[cfg(any(target_os = "linux", test))]
const OUT_LIMIT: usize = 66 * 1024;
#[cfg(any(target_os = "linux", test))]
const ERR_LIMIT: usize = 4096;
const SETUP_S: u64 = 8;
// Creating the runtime can wait on the local storage driver during a build.
// Keep the whole task deadline and the shorter control/cleanup probes.
const CREATE_S: u64 = 24;

pub fn supported_host() -> bool {
    cfg!(all(target_os = "linux", target_arch = "x86_64"))
        && std::fs::read_to_string("/proc/sys/kernel/osrelease")
            .is_ok_and(|v| !v.trim().is_empty() && !v.to_ascii_lowercase().contains("microsoft"))
}
pub fn docker_path() -> Option<&'static str> {
    if !supported_host() {
        return None;
    }
    ["/usr/local/bin/docker", "/usr/bin/docker"]
        .into_iter()
        .find(|s| Path::new(s).is_file())
}
#[cfg(target_os = "linux")]
fn socket() -> Option<&'static str> {
    use std::{
        os::unix::fs::{FileTypeExt, MetadataExt},
        sync::OnceLock,
    };
    static SELECTED: OnceLock<Option<(String, u64, u64)>> = OnceLock::new();
    let (path, dev, ino) = SELECTED
        .get_or_init(|| {
            // SAFETY: geteuid has no preconditions. Neither an environment
            // variable nor a repository configuration can supply a destination.
            let user = unsafe { libc::geteuid() };
            let choices = [
                "/var/run/docker.sock".to_owned(),
                format!("/run/user/{user}/docker.sock"),
            ];
            for (i, path) in choices.into_iter().enumerate() {
                if let Ok(m) = std::fs::metadata(&path)
                    && m.file_type().is_socket()
                    && m.mode() & 0o002 == 0
                    && (i == 0 || m.uid() == user)
                {
                    return Some((path, m.dev(), m.ino()));
                }
            }
            None
        })
        .as_ref()?;
    let current = std::fs::metadata(path).ok()?;
    if !current.file_type().is_socket()
        || current.mode() & 0o002 != 0
        || current.dev() != *dev
        || current.ino() != *ino
    {
        return None;
    }
    Some(path)
}

pub fn socket_present() -> bool {
    #[cfg(target_os = "linux")]
    {
        supported_host() && socket().is_some()
    }
    #[cfg(not(target_os = "linux"))]
    {
        false
    }
}

fn append_newc(blob: &mut Vec<u8>, ino: usize, name: &str, content: &[u8], directory: bool) {
    let mut header = String::from("070701");
    for field in [
        ino,
        if directory { 0o40555 } else { 0o100444 },
        0,
        0,
        1,
        0,
        content.len(),
        0,
        0,
        0,
        0,
        name.len() + 1,
        0,
    ] {
        write!(&mut header, "{field:08x}").unwrap();
    }
    blob.extend_from_slice(header.as_bytes());
    blob.extend_from_slice(name.as_bytes());
    blob.push(0);
    blob.resize(blob.len().next_multiple_of(4), 0);
    blob.extend_from_slice(content);
    blob.resize(blob.len().next_multiple_of(4), 0);
}

#[derive(Debug, Serialize)]
pub struct Request {
    pub entry: String,
    pub function: String,
    pub inputs: Vec<Vec<Value>>,
}
#[derive(Debug, Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Row {
    pub id: usize,
    pub kind: String,
    pub value: Value,
    pub after: Vec<Value>,
}
#[derive(Debug, Serialize, Deserialize, Clone, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct ResponseBody {
    pub error: Option<String>,
    pub line: Option<u64>,
    pub rows: Vec<Row>,
}

fn input(task: &Request, files: &Files) -> Result<Vec<u8>> {
    let json =
        serde_json::to_vec(task).map_err(|_| Problem::blocked("Cannot encode check inputs."))?;
    if json.len() > 32 * 1024 || !files.contains_key(&task.entry) {
        return Err(Problem::blocked(
            "Guest input is oversized or lacks its entry module.",
        ));
    }
    let mut body = Vec::with_capacity(json.len() + 8192);
    let mut dirs = BTreeSet::new();
    let mut ino = 55555;
    append_newc(&mut body, ino, "task.json", &json, false);
    for (path, text) in files {
        valid_path(path)?;
        for (i, _) in path.match_indices('/') {
            if dirs.insert(&path[..i]) {
                ino += 1;
                append_newc(&mut body, ino, &format!("src/{}", &path[..i]), b"", true);
            }
        }
        ino += 1;
        append_newc(
            &mut body,
            ino,
            &format!("src/{path}"),
            text.as_bytes(),
            false,
        );
    }
    append_newc(&mut body, 0, "TRAILER!!!", &[], false);
    body.resize(body.len().next_multiple_of(512), 0);
    if body.len() > 512 * 1024 {
        return Err(Problem::exhausted(
            "VM archive exceeds the transport allowance.",
        ));
    }
    Ok(body)
}

#[derive(Default)]
struct Captured {
    data: Vec<u8>,
    bytes: u64,
    first: Option<u64>,
}
impl Captured {
    #[cfg(any(target_os = "linux", test))]
    fn bounded(limit: usize) -> Self {
        Self {
            data: Vec::with_capacity(limit),
            ..Self::default()
        }
    }
    #[cfg(any(target_os = "linux", test))]
    fn accept(&mut self, chunk: &[u8], limit: usize, at: u64) {
        self.first.get_or_insert(at);
        self.bytes += chunk.len() as u64;
        let keep = limit.saturating_sub(self.data.len()).min(chunk.len());
        self.data.extend_from_slice(&chunk[..keep]);
    }
    fn truncated(&self) -> bool {
        self.bytes != self.data.len() as u64
    }
}

struct Response {
    out: Captured,
    err: Captured,
    code: Option<i32>,
    sent: usize,
}
impl Response {
    fn complete(&self) -> bool {
        self.code == Some(0) && !self.out.truncated() && !self.err.truncated()
    }
}

#[cfg(target_os = "linux")]
pub(crate) fn restrict_handles(cmd: &mut std::process::Command) {
    use std::os::unix::process::CommandExt;
    // SAFETY: this pre-exec hook only marks descriptors for closure with
    // one Linux syscall. It neither allocates nor locks in the forked child.
    // The spawn error pipe must remain open until exec succeeds or fails.
    unsafe {
        cmd.pre_exec(|| {
            let rc = libc::syscall(
                libc::SYS_close_range,
                3u32,
                u32::MAX,
                libc::CLOSE_RANGE_CLOEXEC,
            );
            if rc != 0 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(())
        });
    }
}

// All host processes on this path are the trusted local Docker CLI, with
// fixed arguments. Pipe handling never waits for a newline or a renderer.
#[cfg(target_os = "linux")]
fn client(
    args: &[&str],
    body: &[u8],
    clock: &Clock,
    seconds: u64,
    cleanup: bool,
) -> Result<Response> {
    use std::{
        io::{ErrorKind, Read, Write},
        os::fd::AsRawFd,
        process::{Command, Stdio},
    };
    if !cleanup {
        clock.guard()?
    }
    let program =
        docker_path().ok_or_else(|| Problem::blocked("The local Docker CLI is unavailable."))?;
    let endpoint = socket()
        .ok_or_else(|| Problem::blocked("The pinned local Docker socket changed or is missing."))?;
    let mut cmd = Command::new(program);
    restrict_handles(&mut cmd);
    let launch = clock.elapsed();
    let mut child = cmd
        .env_clear()
        .env("PATH", "/usr/local/bin:/usr/bin:/bin")
        .env("LANG", "C")
        .current_dir("/")
        .arg(format!("--host=unix://{endpoint}"))
        .arg("--config=/var/empty/bolt-no-credentials")
        .args(args)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| Problem::io("Cannot start the trusted local Docker client", e))?;
    let mut stdin = child.stdin.take();
    let mut stdout = child.stdout.take().unwrap();
    let mut stderr = child.stderr.take().unwrap();
    let deadline = crate::runtime::Deadline::after(std::time::Duration::from_secs(seconds));
    let result = (|| {
        let mut out = Captured::bounded(OUT_LIMIT);
        let mut err = Captured::bounded(ERR_LIMIT);
        let mut sent = 0;
        let mut pipes = [
            libc::pollfd {
                fd: stdout.as_raw_fd(),
                events: libc::POLLIN,
                revents: 0,
            },
            libc::pollfd {
                fd: stderr.as_raw_fd(),
                events: libc::POLLIN,
                revents: 0,
            },
            libc::pollfd {
                fd: stdin.as_ref().unwrap().as_raw_fd(),
                events: libc::POLLOUT,
                revents: 0,
            },
        ];
        for p in &pipes {
            // SAFETY: these descriptors are the owned child pipes above.
            if unsafe { libc::fcntl(p.fd, libc::F_SETFL, libc::O_NONBLOCK) } < 0 {
                return Err(Problem::blocked(
                    "Cannot enforce nonblocking pipe handling.",
                ));
            }
        }
        let mut buf = [0u8; 8192];
        loop {
            if !cleanup {
                clock.guard()?
            }
            if deadline.expired() {
                return Err(Problem::exhausted(
                    "The local guest operation exceeded its wall-time limit.",
                ));
            }
            if sent == body.len() {
                stdin.take();
                pipes[2].fd = -1
            }
            if pipes[0].fd < 0
                && pipes[1].fd < 0
                && let Some(status) = child
                    .try_wait()
                    .map_err(|e| Problem::io("Cannot collect client status", e))?
            {
                return Ok(Response {
                    out,
                    err,
                    code: status.code(),
                    sent,
                });
            }
            // SAFETY: poll receives the exact size of a live mutable array.
            let ready = unsafe { libc::poll(pipes.as_mut_ptr(), pipes.len() as libc::nfds_t, 20) };
            if ready < 0 {
                let e = std::io::Error::last_os_error();
                if e.kind() == ErrorKind::Interrupted {
                    continue;
                }
                return Err(Problem::io("Pipe monitoring failed", e));
            }
            for (i, pipe) in pipes.iter_mut().enumerate() {
                if pipe.fd < 0 || pipe.revents == 0 {
                    continue;
                }
                let n = match i {
                    0 => stdout.read(&mut buf),
                    1 => stderr.read(&mut buf),
                    _ => stdin.as_mut().unwrap().write(&body[sent..]),
                };
                match n {
                    Ok(0) => pipe.fd = -1,
                    Ok(n) => match i {
                        0 => {
                            out.accept(&buf[..n], OUT_LIMIT, clock.elapsed().saturating_sub(launch))
                        }
                        1 => {
                            err.accept(&buf[..n], ERR_LIMIT, clock.elapsed().saturating_sub(launch))
                        }
                        _ => sent += n,
                    },
                    Err(e)
                        if matches!(e.kind(), ErrorKind::WouldBlock | ErrorKind::Interrupted) => {}
                    Err(e) if i == 2 && e.kind() == ErrorKind::BrokenPipe => pipe.fd = -1,
                    Err(e) => return Err(Problem::io("Guest transport failed", e)),
                }
            }
        }
    })();
    if result.is_err() {
        let _ = child.kill();
        let _ = child.wait();
    }
    result
}
#[cfg(not(target_os = "linux"))]
fn client(_: &[&str], _: &[u8], _: &Clock, _: u64, _: bool) -> Result<Response> {
    Err(Problem::blocked("No validated guest runtime on this host."))
}

fn command(args: &[&str], clock: &Clock, cleanup: bool) -> Result<String> {
    let r = client(args, &[], clock, SETUP_S, cleanup)?;
    if !r.complete() {
        return Err(Problem::blocked(
            "Local runner request failed. Check the rootless Docker socket and the pinned guest image.",
        ));
    }
    let text = String::from_utf8(r.out.data)
        .map_err(|_| Problem::blocked("Unrecognized local runner response."))?;
    Ok(text.trim().to_owned())
}

/// Issued only for a supported local daemon. The raw daemon ID is never
/// written to a journal, printed, or sent to the guest.
#[derive(Clone, PartialEq, Eq)]
pub struct Engine(String);

impl Engine {
    pub fn binding(&self) -> &str {
        &self.0
    }

    fn parse(info: &str) -> Result<Self> {
        let unsupported = || {
            Problem::blocked(
                "The guest host requires an identifiable rootless Linux x86-64 daemon with seccomp.",
            )
        };
        let (name, options) = info
            .strip_prefix("linux x86_64 ")
            .and_then(|s| s.split_once(' '))
            .ok_or_else(unsupported)?;
        if !(32..=128).contains(&name.len())
            || !name
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || matches!(b, b':' | b'-'))
        {
            return Err(unsupported());
        }
        // Require complete, independent options. A substring in a profile
        // name cannot attest that the daemon is rootless or uses seccomp.
        if options.len() > 2048 {
            return Err(unsupported());
        }
        let flags: Vec<&str> = serde_json::from_str(options).map_err(|_| unsupported())?;
        let mut seccomp = flags
            .iter()
            .filter(|f| f.split(',').next() == Some("name=seccomp"));
        if !flags.contains(&"name=rootless")
            || !matches!(
                seccomp.next().copied(),
                Some(
                    "name=seccomp"
                        | "name=seccomp,profile=builtin"
                        | "name=seccomp,profile=default"
                )
            )
            || seccomp.next().is_some()
        {
            return Err(unsupported());
        }
        Ok(Self(crate::problem::hash_json("bolt.engine/1", &name)))
    }

    fn read(clock: &Clock, cleanup: bool) -> Result<Self> {
        let info = command(
            &[
                "info",
                "--format",
                "{{.OSType}} {{.Architecture}} {{.ID}} {{json .SecurityOptions}}",
            ],
            clock,
            cleanup,
        )?;
        Self::parse(&info)
    }

    fn recheck(&self, clock: &Clock) -> Result<()> {
        if Self::read(clock, false)? != *self {
            return Err(Problem::blocked("Guest engine changed. No launch."));
        }
        Ok(())
    }
}

pub fn ready(clock: &Clock) -> Result<Engine> {
    if !supported_host() {
        return Err(Problem::blocked(
            "This build enables execution only on the validated Linux x86-64 host profile. Read-only inspection remains available.",
        ));
    }
    if !socket_present() || docker_path().is_none() {
        return Err(Problem::blocked(
            "Required rootless Docker socket or trusted CLI missing. There is no host fallback.",
        ));
    }
    if !IMAGE
        .strip_prefix("sha256:")
        .is_some_and(|id| valid_hex(id, 64))
    {
        return Err(Problem::blocked(
            "Invalid compile-time guest image identity.",
        ));
    }
    let engine = Engine::read(clock, false)?;
    let actual = command(
        &[
            "image",
            "inspect",
            "--format",
            "{{.Id}} {{.Os}} {{.Architecture}} {{.Config.User}}",
            IMAGE,
        ],
        clock,
        false,
    )?;
    if actual != format!("{IMAGE} linux amd64 65534:65534") {
        return Err(Problem::blocked(
            "The guest image does not match the compiled profile.",
        ));
    }
    Ok(engine)
}

pub(crate) fn list(label: &str, clock: &Clock) -> Result<String> {
    command(
        &[
            "container",
            "ls",
            "--no-trunc",
            "--all",
            "--filter",
            &format!("label=org.bolt.effect={label}"),
            "--format",
            "{{.ID}}",
        ],
        clock,
        true,
    )
    .map_err(|_| {
        Problem::recovery(
            "The runner cannot confirm guest teardown. Preserve this task for reconciliation.",
        )
    })
}
pub(crate) fn inspect_cleanup(
    effect: &str,
    id: &str,
    group_python: Option<bool>,
    clock: &Clock,
) -> Result<Option<String>> {
    clock.guard()?;
    if !valid_hex(id, 64) || !valid_hex(effect, 32) || list(effect, clock)? != id {
        return Err(Problem::recovery(
            "An exact, unique guest identity is required.",
        ));
    }
    let actual = command(
        &[
            "container",
            "inspect",
            "--format",
            r#"{{.Id}} {{.Name}} {{.Image}} {{.State.Status}} {{.State.Running}} {{.State.StartedAt}} {{.RestartCount}} {{.HostConfig.NetworkMode}} {{.HostConfig.ReadonlyRootfs}} {{.Config.User}} {{index .Config.Labels "org.bolt.effect"}} {{len .Mounts}}"#,
            id,
        ],
        clock,
        false,
    )?;
    if matches_created(&actual, effect, id) {
        return Ok(None);
    }
    if let Some(python) = group_python {
        let description = launcher::describe(id, clock)?;
        if launcher::stopped(&description, id, effect, python) {
            return Ok(Some(crate::problem::hash_json(
                "bolt.stopped-launcher/1",
                &description,
            )));
        }
    }
    Err(Problem::recovery(
        "Guest identity, isolation or stopped state is uncertain. No removal.",
    ))
}

fn matches_created(actual: &str, effect: &str, id: &str) -> bool {
    actual
        == format!(
            "{id} /bh-{effect} {IMAGE} created false 0001-01-01T00:00:00Z 0 none true 65534:65534 {effect} 0"
        )
}

pub(crate) fn confirm_absent(effect: &str, id: &str, engine: &str, clock: &Clock) -> Result<()> {
    if !valid_hex(effect, 32) || !list(effect, clock)?.is_empty() {
        return Err(Problem::recovery("Guest label is not confirmed absent."));
    }
    confirm_id_absent(id, engine, clock, false)
}

// Called only after a fresh empty listing by the operation's unique label.
// A live launcher already obtained this listing during settlement.
fn confirm_id_absent(id: &str, engine: &str, clock: &Clock, cleanup: bool) -> Result<()> {
    if !valid_hex(id, 64)
        || !command(
            &[
                "container",
                "ls",
                "--all",
                "--no-trunc",
                "--filter",
                &format!("id={id}"),
                "--format",
                "{{.ID}}",
            ],
            clock,
            cleanup,
        )?
        .is_empty()
        || Engine::read(clock, cleanup)?.binding() != engine
    {
        return Err(Problem::recovery(
            "Local guest removal was not confirmed on the same engine. Inspect again.",
        ));
    }
    Ok(())
}

pub(crate) fn remove_observed(
    effect: &str,
    id: &str,
    engine: &str,
    group_python: Option<bool>,
    observation: Option<&str>,
    clock: &Clock,
    authorize: impl FnOnce() -> Result<()>,
) -> Result<()> {
    if Engine::read(clock, false)?.binding() != engine
        || inspect_cleanup(effect, id, group_python, clock)?.as_deref() != observation
    {
        return Err(Problem::recovery(
            "Guest or engine changed after inspection. No removal.",
        ));
    }
    authorize()?;
    // No force, volumes, tags or broad filters. The daemon rejects a
    // concurrent start instead of terminating that workload for us.
    if command(&["container", "rm", id], clock, false).as_deref() != Ok(id) {
        return Err(Problem::recovery(
            "Local removal reply uncertain. Inspect the effect again.",
        ));
    }
    confirm_absent(effect, id, engine, clock)
}

fn settle(effect: &str, id: &str, clock: &Clock) -> Result<()> {
    let found = list(effect, clock)?;
    if found.is_empty() {
        return Ok(());
    }
    if found != id || !valid_hex(id, 64) {
        return Err(Problem::recovery(
            "Guest identity conflict. No container was removed.",
        ));
    }
    // Only remove the exact container ID returned by our own create call.
    let _ = command(&["container", "rm", "--force", id], clock, true);
    if !list(effect, clock)?.is_empty() {
        return Err(Problem::recovery(
            "The guest has not stopped. No further execution is allowed.",
        ));
    }
    Ok(())
}

fn numbers(s: &str, prefix: &str) -> Option<[u64; 3]> {
    let mut fields = s.strip_prefix(prefix)?.split(' ');
    let mut ret = [0; 3];
    for v in &mut ret {
        *v = fields.next()?.parse().ok()?;
    }
    (fields.next().is_none()).then_some(ret)
}

fn decode(response: Response, expected_sent: usize, m: &mut Metrics) -> Result<ResponseBody> {
    m.bytes_in = response.sent as u64;
    m.bytes_out = response.out.bytes;
    m.bytes_err = response.err.bytes;
    m.command_exit = response.code;
    m.response_clock = Some(crate::runtime::ResponseClock::GuestStdout);
    m.first_byte_us = response.out.first;
    m.stdout_lost = response
        .out
        .truncated()
        .then_some([response.out.data.len() as u64, response.out.bytes]);
    m.stderr_lost = response
        .err
        .truncated()
        .then_some([response.err.data.len() as u64, response.err.bytes]);
    m.truncated = m.stdout_lost.is_some() || m.stderr_lost.is_some();
    // Only trusted phase names belong in the receipt. Guest diagnostics
    // and parser messages can contain source bytes or terminal controls.
    let missing =
        |phase: &'static str| Problem::partial(format!("{phase} No result was certified."));
    if response.code == Some(124) {
        return Err(Problem::exhausted(
            "The emulator reached its wall-time limit.",
        ));
    }
    if m.truncated {
        return Err(missing("Guest output exceeded the capture limit."));
    }
    if response.code != Some(0) {
        return Err(missing("The guest launcher did not exit successfully."));
    }
    if response.sent != expected_sent {
        return Err(missing(
            "The guest input byte count differed from the request.",
        ));
    }
    let meter_error = || missing("The emulator resource report was missing or invalid.");
    let [elapsed, cpu, rss] = std::str::from_utf8(&response.err.data)
        .ok()
        .and_then(|text| text.strip_suffix('\n'))
        .and_then(|text| numbers(text, "BOLT/M "))
        .ok_or_else(meter_error)?;
    m.qemu_elapsed_us = Some(elapsed);
    m.qemu_cpu_us = Some(cpu);
    m.qemu_rss_kib = Some(rss);
    let framing = || missing("The guest observation frame was incomplete or invalid.");
    let raw = std::str::from_utf8(&response.out.data)
        .map_err(|_| missing("The guest output contained invalid UTF-8."))?;
    if raw.is_empty() {
        return Err(missing("The guest returned no observations."));
    }
    let mut lines = raw.lines();
    if !raw.ends_with('\n') || lines.next() != Some("") {
        return Err(framing());
    }
    let metrics = lines.next().ok_or_else(framing)?;
    if matches!(metrics, "BOLT/1 ERROR wall" | "BOLT/1 ERROR output-limit") {
        return Err(Problem::exhausted(
            "The guest exceeded an execution or output limit.",
        ));
    }
    if let Some(status) = metrics.strip_prefix("BOLT/1 EXIT ") {
        m.driver_exit = status.parse().ok();
        return Err(Problem::partial(
            "The isolated driver exited before producing results. A startup error cannot demonstrate a fix.",
        ));
    }
    if metrics.starts_with("BOLT/1 ERROR ") {
        return Err(Problem::blocked(
            "The isolated supervisor could not establish a valid run.",
        ));
    }
    let [boot, driver, worker] = numbers(metrics, "BOLT/1 METRICS ")
        .ok_or_else(|| missing("The guest resource report was missing or invalid."))?;
    m.guest_uptime_at_driver_us = Some(boot);
    m.guest_driver_us = Some(driver);
    m.worker_rss_kib = Some(worker);
    let count: usize = lines
        .next()
        .and_then(|l| l.strip_prefix("BOLT/1 OK "))
        .and_then(|n| n.parse().ok())
        .ok_or_else(framing)?;
    let json = lines.next().ok_or_else(framing)?;
    if count != json.len() || count > 65536 {
        return Err(missing("The guest observation length was invalid."));
    }
    if lines.next() != Some("BOLT/1 END") || lines.next().is_some() {
        return Err(framing());
    }
    m.driver_exit = Some(0);
    crate::wire::parse(json.as_bytes())
        .map_err(|_| missing("The guest observation body failed schema validation."))
}

/// Callers must sync the effect intent before entry and store settlement
/// before dispatching a subsequent guest.
mod launcher;
pub use launcher::Launcher;

// Only a successful command with one complete full ID can authorize a start.
// Reporter hints never settle the durable intent. Even a local error may have
// followed a successful creation whose reply did not reach this process.
fn creation_reply(reply: Result<Response>) -> Result<String> {
    use crate::problem::Status;
    let hint = match reply {
        Ok(r) if r.out.truncated() || r.err.truncated() => "The creation reply was truncated",
        Ok(r) if r.code == Some(0) => {
            let out = r.out.data.as_slice();
            let line = out
                .strip_suffix(b"\r\n")
                .or_else(|| out.strip_suffix(b"\n"))
                .unwrap_or(out);
            if let Ok(id) = std::str::from_utf8(line)
                && valid_hex(id, 64)
            {
                return Ok(id.to_owned());
            }
            "The runner returned an invalid container ID"
        }
        Ok(r) if r.code.is_none() => "The runner ended without an exit code",
        Ok(r) => {
            // This is the bounded stderr from the trusted create command.
            // Never copy paths, command output or parser excerpts to a receipt.
            let reported = |pattern: &[u8]| {
                r.err.data.split(|&b| b == b'\n').any(|line| {
                    let line = line.trim_ascii_end();
                    line.len() >= pattern.len()
                        && line[line.len() - pattern.len()..].eq_ignore_ascii_case(pattern)
                })
            };
            if reported(b"no space left on device") || reported(b"disk quota exceeded") {
                "The runner reported a storage limit"
            } else if reported(b"context deadline exceeded") || reported(b"i/o timeout") {
                "The runner reported a timeout"
            } else {
                "The runner returned a failure"
            }
        }
        Err(e) => match e.status {
            Status::Exhausted => "A deadline expired",
            Status::Cancelled => "The task was cancelled",
            _ => "The local runner request did not complete",
        },
    };
    Err(Problem::recovery(format!(
        "Guest creation was not acknowledged. {hint}. Reconcile this task before proceeding."
    )))
}

fn create(
    effect: &str,
    task: &Request,
    clock: &Clock,
    m: &mut Metrics,
    grouped: bool,
) -> Result<String> {
    let name = format!("bh-{effect}");
    let label = format!("org.bolt.effect={effect}");
    let create = clock.elapsed();
    let created = client(
        &[
            "container",
            "create",
            if grouped { "--rm=false" } else { "--rm" },
            "--pull=never",
            "--name",
            &name,
            "--label",
            &label,
            "--network",
            "none",
            "--read-only",
            "--ipc=none",
            "--user",
            "65534:65534",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,nodev,size=64m,mode=1777",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--log-driver",
            "none",
            "--ulimit",
            "nofile=128:128",
            "--ulimit",
            "core=0:0",
            "--ulimit",
            "fsize=67108864:67108864",
            "-i",
            IMAGE,
            if task.entry.ends_with(".py") {
                "py"
            } else {
                "js"
            },
        ],
        &[],
        clock,
        CREATE_S,
        false,
    );
    m.guest.as_mut().unwrap().create_us = Some(clock.elapsed().saturating_sub(create));
    creation_reply(created)
}

pub fn run(
    engine: &Engine,
    effect: &str,
    task: &Request,
    files: &Files,
    clock: &Clock,
    m: &mut Metrics,
    authorize: impl FnOnce() -> Result<()>,
) -> Result<ResponseBody> {
    let mut launcher = Launcher::new(engine, effect, false)?;
    launcher.invoke(task, files, clock, m, true, authorize)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn engine_binding_requires_complete_supported_security_options() {
        let id = "ac".repeat(18);
        let row = format!(
            r#"linux x86_64 {id} ["name=seccomp,profile=builtin","name=rootless","name=cgroupns"]"#
        );
        let binding = crate::problem::hash_json("bolt.engine/1", &id);
        for profile in [
            "name=seccomp,profile=builtin",
            "name=seccomp,profile=default",
            "name=seccomp",
        ] {
            let valid = row.replace("name=seccomp,profile=builtin", profile);
            assert_eq!(Engine::parse(&valid).unwrap().binding(), binding);
        }
        assert_ne!(
            Engine::parse(&row.replace(&id, &"b".repeat(36)))
                .unwrap()
                .binding(),
            binding
        );
        for (a, b) in [
            ("linux", "other"),
            ("x86_64", "aarch64"),
            (&id, "short"),
            (&id, &" ".repeat(36)),
            ("name=rootless", "name=rootless_backup"),
            ("name=rootless", "note=name=rootless"),
            ("name=seccomp", "name=seccomp-old"),
            ("name=seccomp", "note=name=seccomp"),
            ("builtin", "unconfined"),
            ("name=cgroupns", "name=seccomp,profile=unconfined"),
            ("]", ""),
        ] {
            let error = Engine::parse(&row.replace(a, b)).err().unwrap();
            assert!(!error.reason.contains(&id));
        }
    }

    #[test]
    fn cleanup_requires_the_exact_unstarted_and_isolated_guest() {
        let id = "3".repeat(64);
        let effect = "9".repeat(32);
        let actual = format!(
            "{id} /bh-{effect} {IMAGE} created false 0001-01-01T00:00:00Z 0 none true 65534:65534 {effect} 0"
        );
        assert!(matches_created(&actual, &effect, &id));
        for (old, replacement) in [
            ("created", "running"),
            ("created", "exited"),
            ("false", "true"),
            ("0001-01", "2026-12"),
            ("0 none", "1 none"),
            ("none true", "bridge true"),
            ("none true", "none false"),
            (IMAGE, "sha256:wrong"),
            ("65534:65534", "0:0"),
            ("/bh-", "/other-"),
        ] {
            assert!(!matches_created(
                &actual.replace(old, replacement),
                &effect,
                &id
            ));
        }
        assert!(!matches_created(&format!("{actual}0"), &effect, &id));
        assert!(!matches_created(&actual, &"8".repeat(32), &id));
        assert!(!matches_created(&actual, &effect, &"4".repeat(64)));
    }

    fn guest_reply(s: &str) -> Response {
        let mut out = Captured::default();
        let mut err = Captured::default();
        for piece in s.as_bytes().chunks(3) {
            out.accept(piece, OUT_LIMIT, 3)
        }
        err.accept(b"BOLT/M 100 82 4\n", ERR_LIMIT, 8);
        Response {
            out,
            err,
            code: Some(0),
            sent: 512,
        }
    }
    #[test]
    fn creation_hints_never_disclose_stderr_or_settle_a_missing_reply() {
        use crate::problem::Status;
        let id = "3".repeat(64);
        let reject = |reply, expected: &str| {
            let issue = creation_reply(reply).unwrap_err();
            assert_eq!(issue.status, Status::Unresolved);
            assert!(issue.reason.contains(expected), "{}", issue.reason);
            assert!(!issue.reason.contains("sensitive"));
            assert!(!issue.reason.contains(&id));
        };
        for suffix in ["", "\n", "\r\n"] {
            assert_eq!(
                creation_reply(Ok(guest_reply(&format!("{id}{suffix}")))).unwrap(),
                id
            );
        }
        for extra in [" ", "\r", "\n\n", "\nsensitive", "\u{0}", "2"] {
            reject(
                Ok(guest_reply(&format!("{id}{extra}"))),
                "invalid container ID",
            );
        }
        for (text, hint) in [
            ("sensitive: NO SPACE LEFT ON DEVICE\r\n", "storage limit"),
            ("sensitive: disk quota exceeded\nother", "storage limit"),
            (
                "sensitive: no space left on device/file",
                "returned a failure",
            ),
            ("sensitive: context deadline exceeded", "timeout"),
            ("sensitive: i/o timeout", "timeout"),
            ("other sensitive text", "returned a failure"),
        ] {
            let mut r = guest_reply(&id);
            r.code = Some(1);
            r.err = Captured::default();
            for part in text.as_bytes().chunks(2) {
                r.err.accept(part, ERR_LIMIT, 1);
            }
            reject(Ok(r), hint);
        }
        let mut missing = guest_reply(&id);
        missing.code = None;
        reject(Ok(missing), "without an exit code");
        for stdout in [true, false] {
            let mut r = guest_reply(&id);
            let target = if stdout { &mut r.out } else { &mut r.err };
            target.bytes += 1;
            reject(Ok(r), "truncated");
        }
        reject(Err(Problem::exhausted("sensitive")), "deadline");
        reject(
            Err(Problem::new(Status::Cancelled, "sensitive")),
            "cancelled",
        );
        reject(Err(Problem::blocked("sensitive")), "did not complete");
    }

    const FRAME: &str =
        "\r\nBOLT/1 METRICS 10 40 5\r\nBOLT/1 OK 11\r\n{\"rows\":[]}\r\nBOLT/1 END\r\n";

    #[test]
    fn failed_observations_name_only_the_trusted_phase() {
        use crate::problem::Status;
        let mut signal = guest_reply(FRAME);
        signal.code = None;
        let mut short = guest_reply(FRAME);
        short.sent -= 1;
        let mut lost = guest_reply(FRAME);
        lost.out.bytes += 1;
        let mut noisy = guest_reply(FRAME);
        noisy.err.accept(b"secret", ERR_LIMIT, 10);
        let mut malformed = guest_reply(FRAME);
        malformed.out.accept(&[0xff], OUT_LIMIT, 10);
        for (input, stage) in [
            (signal, "launcher"),
            (short, "input byte"),
            (lost, "capture limit"),
            (noisy, "emulator resource"),
            (malformed, "UTF-8"),
            (guest_reply(""), "no observations"),
            (guest_reply("secret"), "frame"),
            (guest_reply("\nsecret\n"), "guest resource"),
            (guest_reply(&FRAME.replace("OK 11", "OK 14")), "length"),
            (
                guest_reply(&FRAME.replace("{\"rows\":[]}", "secret data")),
                "schema",
            ),
        ] {
            let err = decode(input, 512, &mut Metrics::default()).unwrap_err();
            assert_eq!(err.status, Status::Partial);
            assert!(err.reason.contains(stage), "{stage} in {err}");
            assert!(!err.reason.contains("secret"));
        }
        let mut expired = guest_reply("");
        expired.code = Some(124);
        assert_eq!(
            decode(expired, 512, &mut Metrics::default())
                .unwrap_err()
                .status,
            Status::Exhausted
        );
    }

    #[test]
    fn only_complete_frames_are_decoded() {
        let full = FRAME;
        let response = guest_reply;
        assert!(decode(response(full), 512, &mut Metrics::default()).is_ok());
        for i in 0..full.len() {
            assert!(decode(response(&full[..i]), 512, &mut Metrics::default()).is_err());
        }
        assert!(
            decode(
                response(&full.replace("OK 11", "OK 10")),
                512,
                &mut Metrics::default()
            )
            .is_err()
        );
        assert!(
            decode(
                response(&format!("{full}{full}")),
                512,
                &mut Metrics::default()
            )
            .is_err()
        );
        assert!(decode(response(full), 511, &mut Metrics::default()).is_err());
    }
    #[test]
    fn stream_stays_bounded() {
        let mut c = Captured::bounded(OUT_LIMIT);
        let chunk = [b'A'; 65536];
        for _ in 0..8000 {
            c.accept(&chunk, OUT_LIMIT, 0)
        }
        assert!(c.truncated());
        assert_eq!(c.bytes, 500 * 1024 * 1024);
        assert_eq!(c.data.len(), OUT_LIMIT);
        assert_eq!(c.data.capacity(), OUT_LIMIT);
    }
    #[test]
    fn payload_has_only_approved_sources_and_arguments() {
        let request = Request {
            entry: "lib/util.py".into(),
            function: "normalize".into(),
            inputs: vec![vec![]],
        };
        let mut files = Files::from([("lib/util.py".into(), "def normalize(): return 1".into())]);
        let blob = input(&request, &files).unwrap();
        assert_eq!(blob.len() % 512, 0);
        let s = String::from_utf8(blob).unwrap();
        assert_eq!(s.matches("task.json").count(), 1);
        assert!(s.contains("src/lib/util.py"));
        assert!(!s.contains("expected"));
        assert!(!s.contains("verdict"));
        files.insert("../init".into(), "".into());
        assert!(input(&request, &files).is_err());
    }
}

#[cfg(all(test, target_os = "linux"))]
mod descriptor_test {
    use std::{
        fs::File,
        os::unix::{io::AsRawFd, process::CommandExt},
        process::Command,
    };

    #[test]
    fn client_does_not_inherit_extra_descriptors() {
        let source = File::open("/dev/null").unwrap();
        let fd = source.as_raw_fd();
        let mut command = Command::new("/usr/bin/test");
        command.args(["!", "-e", &format!("/proc/self/fd/{fd}")]);
        // SAFETY: intentionally set an inheritable FD only in this child.
        // The real client hook must restore close-on-exec before launch.
        unsafe {
            command.pre_exec(move || {
                if libc::fcntl(fd, libc::F_SETFD, 0) != 0 {
                    return Err(std::io::Error::last_os_error());
                }
                Ok(())
            });
        }
        super::restrict_handles(&mut command);
        assert!(command.status().unwrap().success());
    }
}

#[cfg(test)]
mod profile {
    use super::*;
    use crate::runtime::Limits;
    use serde_json::json;

    #[test]
    #[ignore = "requires the pinned offline QEMU guest"]
    fn stopped_launcher_cleanup_rechecks_each_invocation_and_engine() {
        let clock = Clock::new(Limits::new(240, 1024), Default::default());
        let pinned = ready(&clock).unwrap();
        let engine = pinned.binding().to_owned();
        let task = Request {
            entry: "main.py".into(),
            function: "score".into(),
            inputs: vec![vec![json!(2)]],
        };
        let files = Files::from([(task.entry.clone(), "def score(n): return n + 7\n".into())]);
        let effect = crate::store::id().unwrap();
        let mut m = Metrics::default();
        let other = Engine("f".repeat(64));
        let refused = run(&other, &effect, &task, &files, &clock, &mut m, || {
            panic!("a changed engine cannot receive source")
        });
        assert!(matches!(
            refused,
            Err(Problem {
                status: crate::problem::Status::Blocked,
                ..
            })
        ));
        let stopped = m.guest.unwrap();
        assert!(stopped.engine_check_us.is_some());
        assert!(stopped.create_us.is_none() && stopped.attach_us.is_none());
        assert!(list(&effect, &clock).unwrap().is_empty());
        let mut launcher = Launcher::new(&pinned, &effect, true).unwrap();
        let check = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            let run = |launcher: &mut Launcher| {
                let mut m = Metrics::default();
                let response = launcher
                    .invoke(&task, &files, &clock, &mut m, false, || Ok(()))
                    .unwrap();
                assert!(m.guest.unwrap().engine_check_us.is_some_and(|us| us > 0));
                assert_eq!(response.error, None);
                assert_eq!(response.rows.len(), 1);
                assert_eq!(response.rows[0].value, json!(9));
                let id = list(&effect, &clock).unwrap();
                let observed = inspect_cleanup(&effect, &id, Some(true), &clock)
                    .unwrap()
                    .unwrap();
                (id, observed)
            };
            let (id, old) = run(&mut launcher);
            assert!(inspect_cleanup(&effect, &id, None, &clock).is_err());
            assert!(inspect_cleanup(&effect, &id, Some(false), &clock).is_err());
            // The same container may have ended a different invocation.
            let (again, current) = run(&mut launcher);
            assert_eq!(again, id);
            assert_ne!(old, current);
            for (on, state) in [
                ("unknown", Some(current.as_str())),
                (&engine, Some(old.as_str())),
                (&engine, None),
            ] {
                assert!(
                    remove_observed(&effect, &id, on, Some(true), state, &clock, || panic!(
                        "stale approval reached dispatch"
                    ))
                    .is_err()
                );
            }
            assert!(
                remove_observed(
                    &effect,
                    &id,
                    &engine,
                    Some(true),
                    Some(&current),
                    &clock,
                    || Err(Problem::blocked("revoked"))
                )
                .is_err()
            );
            assert_eq!(list(&effect, &clock).unwrap(), id);
            remove_observed(
                &effect,
                &id,
                &engine,
                Some(true),
                Some(&current),
                &clock,
                || Ok(()),
            )
            .unwrap();
            assert!(confirm_absent(&effect, &id, "different engine", &clock).is_err());
            confirm_absent(&effect, &id, &engine, &clock).unwrap();
        }));
        launcher.close(&clock).unwrap();
        if let Err(problem) = check {
            std::panic::resume_unwind(problem);
        }
    }

    #[test]
    #[ignore = "requires the pinned offline QEMU guest"]
    fn multi_file_profiles() {
        let clock = Clock::new(Limits::new(250, 1024), Default::default());
        let engine = ready(&clock).unwrap();
        for (suffix, main, helper) in [
            (
                "py",
                "from pkg.adjust import offset\ndef score(n): return n + offset\n",
                "offset = 7\n",
            ),
            (
                "js",
                "const {offset} = require('./adjust.js'); exports.score = n => n+offset;\n",
                "exports.offset = 7;\n",
            ),
            (
                "ts",
                "import {offset} from './adjust.ts'; export function score(n: number) { return n+offset; }\n",
                "export const offset: number = 7;\n",
            ),
        ] {
            let task = Request {
                entry: format!("pkg/main.{suffix}"),
                function: "score".into(),
                inputs: vec![vec![json!(2)], vec![json!(-7)]],
            };
            let files = Files::from([
                (task.entry.clone(), main.into()),
                (format!("pkg/adjust.{suffix}"), helper.into()),
            ]);
            let mut raw = [0u8; 16];
            getrandom::fill(&mut raw).unwrap();
            let id = hex::encode(raw);
            let mut m = Metrics::default();
            eprintln!("Starting {suffix} • {id}");
            let body = run(&engine, &id, &task, &files, &clock, &mut m, || Ok(())).unwrap();
            assert_eq!(body.error, None);
            assert_eq!(
                body.rows,
                vec![
                    Row {
                        id: 0,
                        kind: "return".into(),
                        value: json!(9),
                        after: vec![json!(2)]
                    },
                    Row {
                        id: 1,
                        kind: "return".into(),
                        value: json!(0),
                        after: vec![json!(-7)]
                    },
                ]
            );
            eprintln!(
                "{suffix} • two exact observations • {:?} μs",
                m.qemu_elapsed_us
            );
        }
    }
}
