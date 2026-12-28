mod checks;
mod deadline;
pub(crate) use deadline::Deadline;
use deadline::boot_us;
pub mod diagnostics;
mod path;
pub mod pressure;
use crate::problem::{Problem, Result, Status};
use serde::{Deserialize, Serialize};
use std::{
    fs,
    io::Read,
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
    time::{Instant, SystemTime, UNIX_EPOCH},
};

pub const CONTROLLER_MIB: u64 = 32;
pub const CLI_MIB: u64 = 384;
pub const RESERVED_MIB: u64 = 640;
pub const MARGIN_MIB: u64 = 128;
pub const MIN_MIB: u64 = RESERVED_MIB + MARGIN_MIB;
pub const GUEST_MIB: u64 = 256;
pub const MAX_GUEST_S: u64 = 50;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Limits {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub policy_id: Option<String>,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub bare: bool,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub no_history: bool,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub group_launcher: bool,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub task_launcher: bool,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub fail_fast: bool,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub retry_first: bool,
    #[serde(default, skip_serializing_if = "crate::guidance::Level::auto")]
    pub help_level: crate::guidance::Level,
    #[serde(deserialize_with = "Deserialize::deserialize")]
    pub seconds: Option<u64>,
    pub memory_mib: u64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub pool_mib: Option<u64>,
    /// None only for an explicitly authorized metered task without a dollar ceiling.
    #[serde(deserialize_with = "Deserialize::deserialize")]
    pub paid_api_limit_microusd: Option<u64>,
    #[serde(deserialize_with = "Deserialize::deserialize")]
    pub max_model_calls: Option<u32>,
    #[serde(deserialize_with = "Deserialize::deserialize")]
    pub max_changes: Option<u32>,
    #[serde(deserialize_with = "Deserialize::deserialize")]
    pub max_guest_runs: Option<u8>,
}
impl Limits {
    pub fn restrict_seconds(&mut self, seconds: u64) {
        self.seconds = Some(self.seconds.map_or(seconds, |n| n.min(seconds)));
    }

    pub fn expired(&self, elapsed_us: u64) -> bool {
        self.seconds
            .is_some_and(|s| elapsed_us >= s.saturating_mul(1_000_000))
    }

    pub fn display(&self, readonly: bool) -> String {
        let mut parts = vec![];
        if self.seconds.is_none()
            && self.max_model_calls.is_none()
            && (readonly || self.max_changes.is_none())
        {
            parts.push("No task limit".to_owned());
        }
        if let Some(seconds) = self.seconds {
            parts.push(format!("{seconds} s"));
        }
        parts.push(format!("{} MiB", self.memory_mib));
        if let Some(n) = self.max_model_calls {
            parts.push(format!("{n} decision{}", if n == 1 { "" } else { "s" }));
        }
        if let Some(n) = if readonly { Some(0) } else { self.max_changes } {
            parts.push(format!("{n} edit{}", if n == 1 { "" } else { "s" }));
        }
        parts.join(" · ")
    }
    pub fn new(seconds: u64, memory_mib: u64) -> Self {
        Self {
            policy_id: None,
            bare: false,
            no_history: false,
            group_launcher: false,
            task_launcher: false,
            fail_fast: false,
            retry_first: false,
            help_level: crate::guidance::Level::Auto,
            seconds: Some(seconds),
            memory_mib,
            pool_mib: None,
            paid_api_limit_microusd: Some(0),
            max_model_calls: Some(12),
            max_changes: Some(4),
            max_guest_runs: Some(5),
        }
    }
}

#[derive(Debug, Clone)]
pub struct Clock {
    start: Instant,
    boot_start: Option<u64>,
    pub wall_ms: u64,
    pub limits: Limits,
    cancel: Arc<AtomicBool>,
}
pub fn wall_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis() as u64
}
impl Clock {
    pub fn new(limits: Limits, cancel: Arc<AtomicBool>) -> Self {
        Self {
            start: Instant::now(),
            boot_start: boot_us(),
            wall_ms: wall_ms(),
            limits,
            cancel,
        }
    }
    pub fn elapsed(&self) -> u64 {
        self.start.elapsed().as_micros() as u64
    }
    pub fn guard(&self) -> Result<()> {
        self.observation().1
    }
    /// The receipt and the gate use the same sample. Operation intervals
    /// retain their independent monotonic timestamps for profiling.
    pub fn observation(&self) -> (u64, Result<()>) {
        self.assess(boot_us(), self.elapsed())
    }
    fn assess(&self, now: Option<u64>, active: u64) -> (u64, Result<()>) {
        let since_boot = self
            .boot_start
            .zip(now)
            .and_then(|(start, end)| end.checked_sub(start));
        let spent = active.max(since_boot.unwrap_or_default());
        let check = if self.cancel.load(Ordering::SeqCst) {
            Err(Problem::new(
                Status::Cancelled,
                "Cancelled. No new work will start.",
            ))
        } else if since_boot.is_none() {
            Err(Problem::exhausted(
                "The deadline clock changed or became unavailable.",
            ))
        } else if self.limits.expired(spent) {
            Err(Problem::exhausted("Elapsed time reached the task ceiling."))
        } else {
            Ok(())
        };
        (spent, check)
    }
    /// An admission floor, not an OS-level cap on the operator's client.
    pub fn admit_controller(&self, codex: bool) -> Result<()> {
        self.guard()?;
        let needed = if codex { CLI_MIB } else { CONTROLLER_MIB };
        if self.limits.memory_mib < needed || headroom_mib().is_some_and(|n| n < needed) {
            return Err(Problem::exhausted(format!(
                "This route needs at least {needed} MiB of admission capacity."
            )));
        }
        Ok(())
    }
    pub fn admit(&self) -> Result<()> {
        self.guard()?;
        if self.limits.memory_mib < MIN_MIB {
            return Err(Problem::exhausted(format!(
                "One isolated check reserves {RESERVED_MIB} MiB plus {MARGIN_MIB} MiB of headroom."
            )));
        }
        let headroom = headroom_mib().ok_or_else(|| {
            Problem::blocked(
                "Host memory headroom is unknown. The runner is unavailable on this profile.",
            )
        })?;
        if headroom < MIN_MIB {
            return Err(Problem::exhausted(
                "Insufficient available memory for an isolated check.",
            ));
        }
        Ok(())
    }
}

fn field(path: &str, key: &str) -> Option<u64> {
    // These kernel counters are near the start. Stop at the first complete
    // matching line. A short read must never turn a prefix into a number.
    let mut file = fs::File::open(path).ok()?;
    let mut bytes = [0u8; 4096];
    let mut used = 0;
    let mut start = 0;
    while used < bytes.len() {
        let n = file.read(&mut bytes[used..]).ok()?;
        if n == 0 {
            break;
        }
        used += n;
        while let Some(end) = memchr::memchr(b'\n', &bytes[start..used]) {
            let line = &bytes[start..start + end];
            if let Some(value) = line.strip_prefix(key.as_bytes()) {
                return std::str::from_utf8(value)
                    .ok()?
                    .split_ascii_whitespace()
                    .next()?
                    .parse()
                    .ok();
            }
            start += end + 1;
        }
    }
    None
}
pub fn headroom_mib() -> Option<u64> {
    let sample = pressure::available();
    if sample.macos_pressure_level.is_some_and(|n| n >= 4) {
        return Some(0);
    }
    sample.available_mib
}
fn controller_cpu() -> Option<u64> {
    #[cfg(unix)]
    {
        let mut t = libc::timespec {
            tv_sec: 0,
            tv_nsec: 0,
        };
        // SAFETY: writes a single timespec to a valid stack variable.
        if unsafe { libc::clock_gettime(libc::CLOCK_PROCESS_CPUTIME_ID, &mut t) } == 0 {
            return Some(t.tv_sec as u64 * 1_000_000 + t.tv_nsec as u64 / 1000);
        }
    }
    None
}
/// An instantaneous admission decision among cooperating controllers.
/// Host availability and actual physical usage remain separate observations.
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct Admission {
    pub effective_limit_mib: u64,
    pub participants_before: u64,
    pub committed_before_mib: u64,
    pub reserved_mib: u64,
    pub safety_margin_mib: u64,
    pub available_mib: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Memory {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub pool: Option<Admission>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub host_start: Option<pressure::Sample>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub host_finish: Option<pressure::Sample>,
    pub controller_pss_peak_sample_kib: Option<u64>,
    pub controller_vmhwm_estimate_kib: Option<u64>,
    pub qemu_peak_rss_kib: Option<u64>,
    pub guest_worker_peak_rss_kib: Option<u64>,
    pub guest_limit_mib: u64,
    pub emulator_address_limit_mib: u64,
    pub reserved_mib: u64,
    pub safety_margin_mib: u64,
    pub host_available_start_mib: Option<u64>,
    pub workload_cgroup_peak_kib: Option<u64>,
    pub aggregate_enforced: bool,
    pub notes: String,
}
fn biggest(a: Option<u64>, b: Option<u64>) -> Option<u64> {
    a.max(b)
}
impl Memory {
    pub fn new() -> Self {
        let sample = pressure::sample();
        Self {
            pool:None,
            host_available_start_mib:sample.available_mib,
            host_start:Some(sample),
            host_finish:None,
            controller_pss_peak_sample_kib: None,
            controller_vmhwm_estimate_kib: None,
            qemu_peak_rss_kib: None,
            guest_worker_peak_rss_kib: None,
            guest_limit_mib: GUEST_MIB,
            emulator_address_limit_mib: 512,
            reserved_mib: RESERVED_MIB,
            safety_margin_mib: MARGIN_MIB,
            workload_cgroup_peak_kib: None,
            aggregate_enforced: false,
            notes: concat!(
                "Separate peaks. Guest pages are also in QEMU. ",
                "No dedicated aggregate cgroup or Docker daemon attribution. ",
                "Host memory is an admission budget. Host cgroup counters can include other work. Null counters are unavailable."
            )
            .into(),
        }
    }
    pub fn close(&mut self) {
        self.host_finish = Some(pressure::sample());
        self.sample(&Metrics::default());
    }
    fn sample(&mut self, m: &Metrics) {
        self.controller_pss_peak_sample_kib = biggest(
            self.controller_pss_peak_sample_kib,
            field("/proc/self/smaps_rollup", "Pss:"),
        );
        self.controller_vmhwm_estimate_kib = biggest(
            self.controller_vmhwm_estimate_kib,
            field("/proc/self/status", "VmHWM:"),
        );
        self.qemu_peak_rss_kib = biggest(self.qemu_peak_rss_kib, m.qemu_rss_kib);
        self.guest_worker_peak_rss_kib = biggest(self.guest_worker_peak_rss_kib, m.worker_rss_kib);
    }
}

#[derive(Default, Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct GuestIntervals {
    pub pack_us: u64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub engine_check_us: Option<u64>,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub restarted: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub restart_check_us: Option<u64>,
    pub create_us: Option<u64>,
    pub attach_us: Option<u64>,
    pub cleanup_us: Option<u64>,
}
impl GuestIntervals {
    fn valid(&self, span: u64) -> bool {
        let duration = [
            Some(self.pack_us),
            self.engine_check_us,
            self.restart_check_us,
            self.create_us,
            self.attach_us,
            self.cleanup_us,
        ]
        .into_iter()
        .flatten()
        .try_fold(0u64, u64::checked_add);
        duration.is_some_and(|d| d <= span)
            && (self.cleanup_us.is_none() || self.attach_us.is_some())
            && (self.restart_check_us.is_none() || self.restarted)
            && (self.create_us.is_none() || !self.restarted)
            && (self.attach_us.is_none()
                || self.create_us.is_some()
                || self.restart_check_us.is_some())
    }
}

/// All timestamps with this accompanying field are durations from the
/// request or subprocess launch. Older records mixed task and request time.
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ResponseClock {
    HttpBody,
    CliStdout,
    LocalFrame,
    GuestStdout,
}

#[derive(Default, Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Metrics {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub tokens: Option<crate::store::Tokens>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub guest: Option<GuestIntervals>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub effect_id: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub decision: Option<u32>,
    pub bytes_in: u64,
    pub bytes_out: u64,
    pub bytes_err: u64,
    /// A missing basis means legacy/unknown. Never sum those samples.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub response_clock: Option<ResponseClock>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub headers_us: Option<u64>,
    pub first_byte_us: Option<u64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub first_text_us: Option<u64>,
    pub qemu_elapsed_us: Option<u64>,
    pub qemu_cpu_us: Option<u64>,
    pub qemu_rss_kib: Option<u64>,
    pub guest_uptime_at_driver_us: Option<u64>,
    pub guest_driver_us: Option<u64>,
    pub worker_rss_kib: Option<u64>,
    pub command_exit: Option<i32>,
    pub driver_exit: Option<i32>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub script_exit: Option<u8>,
    pub truncated: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub stdout_lost: Option<[u64; 2]>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub stderr_lost: Option<[u64; 2]>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub diagnostics: Option<diagnostics::Evidence>,
}
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Span {
    pub task: String,
    pub seq: usize,
    pub parents: Vec<usize>,
    pub operation: String,
    pub revision: String,
    pub queue_us: u64,
    pub start_us: u64,
    pub finish_us: u64,
    pub decision_gap_us: u64,
    pub gap_class: String,
    pub controller_cpu_us: Option<u64>,
    pub metrics: Metrics,
    pub outcome: String,
    pub cache: String,
    pub charge_microusd: Option<u64>,
    pub memory_scope: String,
}
impl Span {
    fn streams_valid(&self) -> bool {
        let m = &self.metrics;
        if m.script_exit.is_some() != (self.operation == "sandbox" && self.outcome == "complete") {
            return false;
        }
        for (lost, count) in [(m.stdout_lost, m.bytes_out), (m.stderr_lost, m.bytes_err)] {
            if let Some([a, b]) = lost
                && (a >= b || b != count || !m.truncated)
            {
                return false;
            }
        }
        m.diagnostics.as_ref().is_none_or(|d| {
            self.operation == "codex"
                && m.stderr_lost.is_none()
                && d.valid(m.bytes_err)
                && m.truncated == (m.stdout_lost.is_some() || !d.lost.is_empty())
        })
    }
    fn response_valid(&self) -> bool {
        use ResponseClock::*;
        let m = &self.metrics;
        let Some(source) = m.response_clock else {
            // The first_byte_us field from old controllers had no common
            // epoch. Preserve it for inspection but exclude it from totals.
            return m.headers_us.is_none() && m.first_text_us.is_none();
        };
        if !match source {
            HttpBody => matches!(self.operation.as_str(), "chatgpt" | "bedrock"),
            CliStdout => self.operation == "codex",
            LocalFrame => self.operation == "local",
            GuestStdout => matches!(
                self.operation.as_str(),
                "baseline" | "candidate" | "sandbox"
            ),
        } || (m.headers_us.is_some() && source != HttpBody)
            || (m.first_text_us.is_some()
                && (self.operation != "chatgpt" || m.first_byte_us.is_none()))
        {
            return false;
        }
        let mut last = 0;
        for time in [m.headers_us, m.first_byte_us, m.first_text_us]
            .into_iter()
            .flatten()
        {
            if time < last || time > self.duration() {
                return false;
            }
            last = time;
        }
        true
    }
    pub fn duration(&self) -> u64 {
        self.finish_us.saturating_sub(self.start_us)
    }
}
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Trace {
    pub spans: Vec<Span>,
    pub memory: Memory,
    pub first_valid_candidate_us: Option<u64>,
}
pub struct Mark {
    parents: Vec<usize>,
    op: &'static str,
    revision: String,
    start: u64,
    cpu: Option<u64>,
}
/// A journaled save finishes after the private receipt was sealed. Keep
/// monotonic span times separate from the suspend-aware task deadline.
#[derive(Debug, Clone, Copy, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SaveTiming {
    start_us: u64,
    finish_us: u64,
    cpu_us: Option<u64>,
    pub elapsed_us: u64,
    pub stop: Option<Status>,
}

impl Mark {
    pub fn saved(self, clock: &Clock) -> SaveTiming {
        let finish_us = clock.elapsed();
        let cpu_us = controller_cpu()
            .zip(self.cpu)
            .map(|(end, start)| end.saturating_sub(start));
        let (elapsed_us, guard) = clock.observation();
        SaveTiming {
            start_us: self.start,
            finish_us,
            cpu_us,
            elapsed_us,
            stop: guard.err().map(|p| p.status),
        }
    }
}

impl Trace {
    pub fn new() -> Self {
        Self {
            spans: Vec::new(),
            memory: Memory::new(),
            first_valid_candidate_us: None,
        }
    }
    pub fn start(&self, clock: &Clock, op: &'static str, revision: &str) -> Mark {
        Mark {
            parents: self.frontier(),
            op,
            revision: revision.into(),
            start: clock.elapsed(),
            cpu: controller_cpu(),
        }
    }
    pub fn finish(
        &mut self,
        clock: &Clock,
        task: &str,
        mark: Mark,
        metrics: Metrics,
        problem: Option<&Problem>,
    ) {
        let finish_us = clock.elapsed();
        let cpu = controller_cpu()
            .zip(mark.cpu)
            .map(|(end, start)| end.saturating_sub(start));
        // The memory probes perform their own I/O. Avoid redundant scans at
        // adjacent bookkeeping spans. Sample the actual producer, then exit.
        if !matches!(
            mark.op,
            "plan"
                | "session_restore"
                | "journal_open"
                | "seal"
                | "record_check"
                | "grade"
                | "authorize"
                | "context"
        ) {
            self.memory.sample(&metrics);
        }
        self.record(task, mark, metrics, problem, (finish_us, cpu));
    }

    pub(crate) fn saved(&mut self, task: &str, revision: &str, timing: SaveTiming) {
        let mark = Mark {
            parents: self.frontier(),
            op: "project_save",
            revision: revision.into(),
            start: timing.start_us,
            cpu: None,
        };
        self.record(
            task,
            mark,
            Metrics::default(),
            None,
            (timing.finish_us, timing.cpu_us),
        );
    }

    fn record(
        &mut self,
        task: &str,
        mark: Mark,
        metrics: Metrics,
        problem: Option<&Problem>,
        (finish_us, cpu): (u64, Option<u64>),
    ) {
        let seq = self.spans.len() + 1;
        let parents = mark.parents;
        let ready = parents
            .iter()
            .map(|i| self.spans[i - 1].finish_us)
            .max()
            .unwrap_or(0);
        let memory_scope = if metrics.qemu_elapsed_us.is_some() {
            "controller, QEMU and worker measured separately"
        } else {
            "controller"
        };
        self.spans.push(Span {
            task: task.into(),
            seq,
            parents,
            operation: mark.op.into(),
            revision: mark.revision,
            queue_us: ready,
            start_us: mark.start,
            finish_us,
            decision_gap_us: mark.start.saturating_sub(ready),
            gap_class: if mark.start == ready {
                "none"
            } else {
                "unknown"
            }
            .into(),
            controller_cpu_us: cpu,
            cache: if matches!(
                mark.op,
                "chatgpt" | "codex" | "bedrock" | "local" | "session"
            ) {
                match metrics.tokens.and_then(|t| t.cached_input) {
                    Some(0) => "no cached input reported",
                    Some(_) => "reported cached input",
                    None => "unknown",
                }
            } else {
                "none"
            }
            .into(),
            metrics,
            outcome: problem
                .map(|e| e.status.title())
                .unwrap_or("complete")
                .into(),
            charge_microusd: (!matches!(
                mark.op,
                "chatgpt" | "codex" | "bedrock" | "local" | "session"
            ))
            .then_some(0),
            memory_scope: memory_scope.into(),
        });
    }
    pub fn longest(&self) -> Option<&Span> {
        self.spans.iter().max_by_key(|s| s.duration())
    }
    pub fn validate(&self, task: &str, elapsed: u64) -> Result<()> {
        if self.first_valid_candidate_us.is_some_and(|t| t > elapsed) {
            return Err(Problem::recovery("Invalid eligibility time."));
        }
        let mut prior = 0;
        for (i, s) in self.spans.iter().enumerate() {
            if s.parents.iter().any(|&p| p == 0 || p > i)
                || s.parents.windows(2).any(|p| p[0] >= p[1])
            {
                return Err(Problem::recovery("Invalid operation dependencies."));
            }
            let ready = s
                .parents
                .iter()
                .map(|p| self.spans[p - 1].finish_us)
                .max()
                .unwrap_or(0);
            if s.seq != i + 1
                || s.task != task
                || s.finish_us < prior
                || s.queue_us != ready
                || s.start_us < ready
                || s.finish_us < s.start_us
                || s.finish_us > elapsed
                || s.decision_gap_us != s.start_us - ready
                || !s.response_valid()
                || !s.streams_valid()
                || s.metrics
                    .guest
                    .as_ref()
                    .is_some_and(|g| !g.valid(s.duration()))
                || s.charge_microusd.is_some_and(|n| n != 0)
                || s.metrics
                    .effect_id
                    .as_ref()
                    .is_some_and(|id| !crate::problem::valid_hex(id, 32))
            {
                return Err(Problem::recovery(
                    "Inconsistent operation timing or sequence.",
                ));
            }
            prior = s.finish_us;
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn suspend_counts_against_the_budget_even_with_a_short_active_interval() {
        let stop = Arc::new(AtomicBool::new(false));
        let mut clock = Clock::new(Limits::new(2, 0), stop.clone());
        clock.boot_start = Some(10);
        assert_eq!(clock.assess(Some(2_000_009), 1).0, 1_999_999);
        assert!(clock.assess(Some(2_000_009), 1).1.is_ok());
        assert_eq!(
            clock.assess(Some(2_000_010), 1).1.unwrap_err().status,
            Status::Exhausted
        );
        assert_eq!(
            clock.assess(Some(20), 2_000_000).1.unwrap_err().status,
            Status::Exhausted
        );
        assert!(clock.assess(Some(9), 1).1.is_err());
        assert!(clock.assess(None, 1).1.is_err());
        clock.boot_start = None;
        assert!(clock.assess(Some(11), 1).1.is_err());
        stop.store(true, Ordering::SeqCst);
        assert_eq!(
            clock.assess(None, 0).1.unwrap_err().status,
            Status::Cancelled
        );
    }
    #[test]
    fn cancellation_takes_priority() {
        let stop = Arc::new(AtomicBool::new(false));
        let c = Clock::new(Limits::new(0, 0), stop.clone());
        assert_eq!(c.admit().unwrap_err().status, Status::Exhausted);
        stop.store(true, Ordering::SeqCst);
        assert_eq!(c.admit().unwrap_err().status, Status::Cancelled);
    }
}
