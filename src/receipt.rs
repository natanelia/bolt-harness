use crate::{
    checker::{self, Evidence, Frozen, Phase, TOTAL},
    edits::{self, Route},
    guest::{IMAGE, PROFILE},
    problem::{Problem, Result, Status, valid_hex},
    runtime::{Clock, Limits, Trace, wall_ms},
    source::{Manifest, Snapshot},
};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

pub const SCHEMA: &str = "bolt.receipt/1";
pub const EVIDENCE_LIFETIME_MS: u64 = 7 * 24 * 60 * 60 * 1000;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Candidate {
    pub manifest: Manifest,
    pub patch: String,
}
impl Candidate {
    pub fn seal(base: &Snapshot, source: &str) -> Result<Self> {
        edits::check_candidate(base.language, source)?;
        let patch = edits::canonical(base.language, &base.source, source);
        if edits::apply_patch(base.language, &base.source, &patch)? != source {
            return Err(Problem::recovery("The patch failed an exact round trip."));
        }
        Ok(Self {
            manifest: base.candidate(source),
            patch,
        })
    }
    pub fn validate(&self, base: &Snapshot) -> Result<()> {
        let source = edits::apply_patch(base.language, &base.source, &self.patch)?;
        if Self::seal(base, &source)? != *self {
            return Err(Problem::recovery(
                "The patch does not produce its recorded revision.",
            ));
        }
        Ok(())
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Usage {
    pub model_calls: u8,
    pub metered_calls: u8,
    pub guest_attempts: u8,
    pub amount_microusd: u64,
    pub outstanding_microusd: u64,
    pub provenance: String,
}
impl Usage {
    fn offline() -> Self {
        Self {
            model_calls: 0,
            metered_calls: 0,
            guest_attempts: 0,
            amount_microusd: 0,
            outstanding_microusd: 0,
            provenance:
                "Offline. No metered provider or token billing. Local compute is timed separately."
                    .into(),
        }
    }
}

#[derive(Debug, Copy, Clone, Serialize, Deserialize, PartialEq, Eq, clap::ValueEnum)]
#[serde(rename_all = "snake_case")]
pub enum Judgment {
    Accept,
    Reject,
}
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Review {
    pub task: String,
    pub revision: String,
    pub decision: Judgment,
    pub review_ms: u64,
    pub recorded_ms: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Receipt {
    pub schema: String,
    pub task: String,
    pub route: Route,
    pub policy: String,
    pub contract: String,
    pub runner: String,
    pub profile: String,
    pub host: String,
    pub started_ms: u64,
    pub valid_until_ms: u64,
    pub elapsed_us: u64,
    pub limits: Limits,
    pub usage: Usage,
    pub base: Snapshot,
    pub candidate: Option<Candidate>,
    pub before: Option<Evidence>,
    pub after: Option<Evidence>,
    pub trace: Trace,
    pub unresolved_effects: Vec<String>,
    pub problems: Vec<Problem>,
    pub status: Status,
}

impl Receipt {
    pub fn start(
        task: &str,
        route: Route,
        base: Snapshot,
        clock: &Clock,
        contract: &Frozen,
    ) -> Self {
        Self {
            schema: SCHEMA.into(),
            task: task.into(),
            route,
            policy: checker::POLICY.into(),
            contract: contract.id.clone(),
            runner: IMAGE.into(),
            profile: PROFILE.into(),
            host: format!("{}-{}", std::env::consts::OS, std::env::consts::ARCH),
            started_ms: clock.wall_ms,
            valid_until_ms: clock.wall_ms.saturating_add(EVIDENCE_LIFETIME_MS),
            elapsed_us: 0,
            limits: clock.limits.clone(),
            usage: Usage::offline(),
            base,
            candidate: None,
            before: None,
            after: None,
            trace: Trace::new(),
            unresolved_effects: vec![],
            problems: vec![],
            status: Status::Partial,
        }
    }
    pub fn add_problem(&mut self, p: Problem) {
        if !self.problems.contains(&p) {
            self.problems.push(p)
        }
    }
    pub fn decide(&mut self) {
        if !self.unresolved_effects.is_empty()
            && !self.problems.iter().any(|p| p.status == Status::Unresolved)
        {
            self.add_problem(Problem::recovery("Guest dispatch has not been reconciled."));
        }
        // A deadline can arrive between a graded observation and acceptance.
        // Keep the confirmed contradiction as well as the late stop reason.
        if self
            .after
            .as_ref()
            .is_some_and(|v| !v.contradicted.is_empty())
            && !self.problems.iter().any(|p| p.status == Status::Failed)
        {
            self.add_problem(Problem::new(
                Status::Failed,
                "A required witness contradicted the patch.",
            ));
        }
        self.status = self
            .problems
            .iter()
            .map(|p| p.status)
            .min_by_key(|s| s.priority())
            .unwrap_or(Status::Verified);
    }
    /// The last frame commits the delivery decision. A late event may only
    /// downgrade an existing result, and silence is not a decision.
    pub fn deliver(&mut self, reasons: &[Problem], elapsed_us: u64) -> Result<()> {
        if elapsed_us < self.elapsed_us
            || reasons.len() > 2
            || (self.status == Status::Verified
                && reasons.is_empty()
                && elapsed_us >= self.limits.seconds.saturating_mul(1_000_000))
            || reasons.iter().any(|reason| {
                !matches!(
                    reason.status,
                    Status::Stale | Status::Cancelled | Status::Exhausted | Status::Unresolved
                )
            })
        {
            return Err(Problem::recovery("Invalid delivery decision."));
        }
        self.elapsed_us = elapsed_us;
        for problem in reasons {
            self.add_problem(problem.clone());
        }
        if !reasons.is_empty() {
            self.decide();
        }
        Ok(())
    }
    pub fn candidate_id(&self) -> Option<&str> {
        self.candidate
            .as_ref()
            .map(|c| c.manifest.revision.as_str())
    }

    pub fn proof(&self, frozen: &Frozen) -> Result<()> {
        let missing =
            || Problem::partial("All required evidence must be present to certify a patch.");
        if !self.unresolved_effects.is_empty() {
            return Err(Problem::recovery(
                "An unresolved external effect prevents acceptance.",
            ));
        }
        if self.schema != SCHEMA
            || self.policy != checker::POLICY
            || self.contract != frozen.id
            || self.runner != frozen.runner
            || self.profile != PROFILE
        {
            return Err(Problem::stale(
                "The policy, frozen checker or runner profile changed.",
            ));
        }
        if !valid_hex(&self.task, 32)
            || self.usage.amount_microusd != 0
            || self.usage.outstanding_microusd != 0
            || self.usage.metered_calls != 0
            || self.usage.model_calls != u8::from(self.route == Route::Agent)
            || self.usage.guest_attempts != 2
            || self.usage.guest_attempts > self.limits.max_guest_runs
            || self.usage.model_calls > self.limits.max_model_calls
            || self.limits != Limits::new(self.limits.seconds, self.limits.memory_mib)
        {
            return Err(Problem::recovery(
                "The usage ledger is inconsistent with the selected operation.",
            ));
        }
        let candidate = self.candidate.as_ref().ok_or_else(missing)?;
        candidate.validate(&self.base)?;
        let before = self.before.as_ref().ok_or_else(missing)?;
        let after = self.after.as_ref().ok_or_else(missing)?;
        frozen.decide(
            &self.base.manifest.revision,
            before,
            &candidate.manifest.revision,
            after,
        )?;
        Ok(())
    }

    fn validate_path(&self) -> Result<()> {
        let invalid = || {
            Problem::recovery(
                "The receipt lacks a complete, ordered execution trace for this route.",
            )
        };
        let expected: &[&str] = match self.route {
            Route::Recipe => &[
                "setup",
                "isolation",
                "baseline",
                "recipe",
                "seal",
                "candidate",
                "acceptance",
            ],
            Route::Agent => &[
                "setup",
                "isolation",
                "baseline",
                "model_decision",
                "seal",
                "candidate",
                "acceptance",
            ],
            Route::External => &[
                "setup",
                "import",
                "isolation",
                "baseline",
                "external_diff",
                "seal",
                "candidate",
                "acceptance",
            ],
        };
        let spans = &self.trace.spans;
        if spans.len() != expected.len() {
            return Err(invalid());
        }
        let eligible = self.trace.first_valid_candidate_us.ok_or_else(invalid)?;
        let acceptance = spans.last().ok_or_else(invalid)?;
        if !(acceptance.start_us..=acceptance.finish_us).contains(&eligible)
            || self.elapsed_us > self.limits.seconds.saturating_mul(1_000_000)
            || self.limits.memory_mib < crate::runtime::MIN_MIB
        {
            return Err(invalid());
        }
        let mut largest_emulator = None;
        let mut largest_worker = None;
        for (span, &name) in spans.iter().zip(expected) {
            let revision = match name {
                "setup" => "working",
                "candidate" | "acceptance" => self.candidate_id().ok_or_else(invalid)?,
                _ => &self.base.manifest.revision,
            };
            if span.operation != name
                || span.revision != revision
                || span.outcome != "complete"
                || span.metrics.truncated
            {
                return Err(invalid());
            }
            if matches!(name, "baseline" | "candidate") {
                let m = &span.metrics;
                if m.command_exit != Some(0)
                    || m.driver_exit != Some(0)
                    || m.bytes_in == 0
                    || m.bytes_out == 0
                    || m.first_byte_us
                        .is_none_or(|t| t < span.start_us || t > span.finish_us)
                    || m.qemu_cpu_us.is_none()
                    || m.qemu_elapsed_us.is_none()
                    || m.guest_uptime_at_driver_us.is_none()
                    || m.guest_driver_us.is_none()
                    || m.qemu_rss_kib.is_none_or(|n| n == 0 || n > 512 * 1024)
                    || m.worker_rss_kib
                        .is_none_or(|n| n == 0 || n > crate::runtime::GUEST_MIB * 1024)
                {
                    return Err(invalid());
                }
                largest_emulator = largest_emulator.max(m.qemu_rss_kib);
                largest_worker = largest_worker.max(m.worker_rss_kib);
            }
        }
        if self.trace.memory.qemu_peak_rss_kib != largest_emulator
            || self.trace.memory.guest_worker_peak_rss_kib != largest_worker
        {
            return Err(invalid());
        }
        Ok(())
    }

    /// Recompute every positive claim from protected bodies. A serialized
    /// status alone is never sufficient for a current verdict or export.
    pub fn current(&self, now: u64) -> Result<()> {
        if self.schema != SCHEMA
            || self.valid_until_ms != self.started_ms.saturating_add(EVIDENCE_LIFETIME_MS)
            || self
                .problems
                .iter()
                .map(|p| p.status)
                .min_by_key(|s| s.priority())
                .unwrap_or(Status::Verified)
                != self.status
        {
            return Err(Problem::recovery("Receipt metadata is inconsistent."));
        }
        self.trace.validate(&self.task, self.elapsed_us)?;
        if now < self.started_ms || now >= self.valid_until_ms {
            return Err(Problem::stale(
                "The evidence expired or the clock moved backwards.",
            ));
        }
        let frozen = Frozen::new(IMAGE);
        if self.contract != frozen.id
            || self.policy != checker::POLICY
            || self.runner != IMAGE
            || self.profile != PROFILE
        {
            return Err(Problem::stale(
                "The checker, guest or policy changed. A fresh run is needed.",
            ));
        }
        self.base.revalidate()?;
        if self.status == Status::Verified {
            self.proof(&frozen)?;
            return self.validate_path();
        }
        if let Some(candidate) = &self.candidate {
            candidate.validate(&self.base)?;
        }
        if let Some(before) = &self.before {
            frozen.require_current(before, Phase::Baseline, &self.base.manifest.revision)?
        }
        if let Some(after) = &self.after {
            let rev = self
                .candidate_id()
                .ok_or_else(|| Problem::recovery("Missing candidate body."))?;
            frozen.require_current(after, Phase::Candidate, rev)?;
        }
        Ok(())
    }
    pub fn refresh(&mut self) {
        if let Err(p) = self.current(wall_ms()) {
            self.add_problem(p);
            self.decide();
        }
    }

    fn obligations(&self) -> Vec<Value> {
        let mut list = Vec::with_capacity(5);
        let mut add = |id: &str,
                       criterion: &str,
                       phase: &str,
                       e: Option<&Evidence>,
                       ok: Option<bool>| {
            let state = if self.problems.iter().any(|p| p.status == Status::Stale) {
                "stale"
            } else {
                match ok {
                    Some(true) => "supported",
                    Some(false) => "contradicted",
                    None => "unavailable",
                }
            };
            list.push(json!({"id":id,"origin":checker::ORIGIN,"criterion":criterion,
                "scope":self.base.manifest.path,"inputs":[self.contract.as_str(),if phase=="baseline"{Some(self.base.manifest.revision.as_str())}else{self.candidate_id()}.unwrap_or("unavailable")],
                "verifier":checker::VERSION,"state":state,"evidence_refs":e.map(|v|vec![&v.observation_digest]).unwrap_or_default()}))
        };
        let b = self.before.as_ref();
        let a = self.after.as_ref();
        add(
            "repro",
            "On the base, removing B leaves the stale AB link",
            "baseline",
            b,
            b.map(|e| e.reproduced),
        );
        add(
            "survivor",
            "Removing B preserves exactly AC",
            "candidate",
            a,
            a.map(|e| !e.contradicted.contains(&0)),
        );
        add(
            "previous",
            "The input map is unchanged in every case",
            "candidate",
            a,
            a.map(|e| e.previous_unchanged),
        );
        add(
            "boundary",
            "Removing nothing keeps every link",
            "candidate",
            a,
            a.map(|e| !e.contradicted.contains(&1)),
        );
        add(
            "required",
            "All frozen regressions pass with no skips",
            "candidate",
            a,
            a.map(|e| e.passed == TOTAL),
        );
        list
    }
    pub fn public(&self, review: Option<&Review>) -> Value {
        let summarize = |e: &Evidence| {
            json!({"revision":e.revision,"phase":e.phase,"digest":e.observation_digest,
            "reproduced":e.reproduced,"inventory":e.rows.len(),"passed":e.passed,"failed":e.contradicted.len(),"skips":0,
            "regressions_passed":e.passed.saturating_sub(usize::from(!e.contradicted.contains(&0))),
            "witness":e.rows.first(),"boundary":e.rows.get(1),"first_failure":e.first_failure,"previous_unchanged":e.previous_unchanged})
        };
        let longest = self
            .trace
            .longest()
            .map(|s| json!({"operation":s.operation,"elapsed_us":s.duration()}));
        let review=review.map(|r|json!({"decision":r.decision,"review_ms":r.review_ms,"recorded_ms":r.recorded_ms,"origin":"explicit user report"}))
            .unwrap_or_else(||json!({"decision":"pending","review_ms":null}));
        json!({
            "schema":self.schema,"task":self.task,"route":self.route,"status":self.status,"exit":self.status.code(),
            "contract":{"id":checker::VERSION,"digest":self.contract,"origin":checker::ORIGIN,"required":TOTAL},
            "base":self.base.manifest,"candidate":self.candidate.as_ref().map(|c|&c.manifest),
            "before":self.before.as_ref().map(summarize),"after":self.after.as_ref().map(summarize),
            "obligations":self.obligations(),"started_ms":self.started_ms,"valid_until_ms":self.valid_until_ms,
            "elapsed_us":self.elapsed_us,"trace":self.trace,"longest_operation":longest,"usage":self.usage,
            "policy":self.policy,"environment":{"host":self.host,"runner":self.runner,"profile":self.profile,
                "language":self.base.language,"network":"off","vcpus":1,"storage":"ephemeral"},
            "limits":self.limits,"review":review,"host_changes":[],"unresolved_effects":self.unresolved_effects,
            "omissions":["Only the selected graph function is covered.","No project-wide suite, type checking, live inference, publication or claim of general correctness."],
            "reasons":self.problems,
        })
    }
}
