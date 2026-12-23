//! One foreground task and one bounded repair. The reducer has no I/O.
//! The executor owns reauthorization, dispatch, evidence and durable state.
use crate::{
    checker::{Evidence, Frozen, Language, Phase},
    edits::{self, Route},
    guest::{self, IMAGE},
    problem::{Problem, Result, Status},
    receipt::{Candidate, Receipt},
    runtime::{Clock, Metrics, Trace, wall_ms},
    source::{self, Snapshot},
    store::{self, Journal, Record, Store},
    ui::Ui,
};
use std::path::{Path, PathBuf};

pub enum Input {
    Working(PathBuf),
    Bundled(Language),
}
pub enum Patch {
    File {
        path: PathBuf,
        expected_revision: Option<String>,
    },
    Builtin(&'static str),
}
pub struct Request {
    pub base: Input,
    pub language: Option<Language>,
    pub route: Route,
    pub patch: Option<Patch>,
}

#[derive(Debug, Eq, PartialEq)]
enum Step {
    Baseline,
    Change,
    Candidate,
    Accept,
}

fn next(r: &Receipt) -> Result<Step> {
    if !r.unresolved_effects.is_empty() {
        return Err(Problem::recovery("Pending guest effect."));
    }
    if let Some(p) = r.problems.iter().min_by_key(|p| p.status.priority()) {
        return Err(p.clone());
    }
    match (&r.before, &r.candidate, &r.after) {
        (None, None, None) if r.usage.guest_attempts == 0 => Ok(Step::Baseline),
        (Some(b), _, _) if !b.reproduced => Err(Problem::partial(
            "The baseline failed to establish the exact reported assertion.",
        )),
        (Some(_), None, None) if r.usage.guest_attempts == 1 => Ok(Step::Change),
        (Some(_), Some(_), None) if r.usage.guest_attempts == 1 => Ok(Step::Candidate),
        (Some(_), Some(_), Some(_)) if r.usage.guest_attempts == 2 => Ok(Step::Accept),
        _ => Err(Problem::recovery(
            "Inconsistent private revision or dispatch accounting.",
        )),
    }
}

fn capture(input: &Input, language: Option<Language>, state: Option<&Path>) -> Result<Snapshot> {
    match input {
        Input::Bundled(l) => Ok(Snapshot::bundled(*l)),
        Input::Working(path) => {
            if let Some(id) = path.to_str().and_then(|s| s.strip_prefix("snapshot:")) {
                let previous = Store::open(state, None, false)?.load(id)?;
                previous.base.revalidate()?;
                if language.is_some_and(|l| l != previous.base.language) {
                    return Err(Problem::blocked("Snapshot language mismatch."));
                }
                Ok(previous.base)
            } else {
                Snapshot::capture(path, language)
            }
        }
    }
}

struct Executor<'a> {
    r: Receipt,
    clock: &'a Clock,
    ui: &'a mut Ui,
    journal: Journal,
    frozen: Frozen,
    external: Option<String>,
    working: Option<String>,
}
impl Executor<'_> {
    fn timed<T>(
        &mut self,
        name: &'static str,
        revision: &str,
        operation: impl FnOnce(&mut Self, &mut Metrics) -> Result<T>,
    ) -> Result<T> {
        self.ui.active(name, revision);
        let mark = self.r.trace.start(self.clock, name, revision);
        let mut metrics = Metrics::default();
        let result = operation(self, &mut metrics);
        self.r.trace.finish(
            self.clock,
            &self.r.task,
            mark,
            metrics,
            result.as_ref().err(),
        );
        self.ui.span(self.r.trace.spans.last().unwrap());
        result
    }
    fn execute(&mut self, request: Request) -> Result<()> {
        self.clock.guard()?;
        let base = self.r.base.manifest.revision.clone();
        if let Some(patch) = request.patch {
            self.external = Some(self.timed("import", &base, |this, m| {
                let (content, expected) = match patch {
                    Patch::File { path, expected_revision } => (source::patch_view(&path)?.source, expected_revision),
                    Patch::Builtin(s) => (s.to_owned(), None),
                };
                m.bytes_in = content.len() as u64;
                let candidate = edits::apply_patch(this.r.base.language, &this.r.base.source, &content)?;
                if expected.is_some_and(|id| id != this.r.base.candidate(&candidate).revision) {
                    return Err(Problem::stale(
                        "The proposed revision differs from the reviewed one. Preview the current patch before checking it.",
                    ));
                }
                Ok(candidate)
            })?);
        }
        self.timed("isolation", &base, |this, _| {
            this.clock.guard()?;
            if !guest::supported_host() {
                return guest::ready(this.clock);
            }
            this.clock.admit()?;
            guest::ready(this.clock)
        })?;
        // Three actions and one independent acceptance. No unbounded repair loop.
        for _ in 0..4 {
            self.clock.guard()?;
            let step = next(&self.r)?;
            let current = self.r.candidate_id().unwrap_or(&base).to_owned();
            match step {
                Step::Baseline => {
                    self.timed("baseline", &base, |this, m| {
                        this.dispatch(Phase::Baseline, m)
                    })?;
                    self.ui.witness("Before", self.r.before.as_ref().unwrap());
                }
                Step::Change => {
                    self.r.base.revalidate()?;
                    let name = match self.r.route {
                        Route::Agent => "model_decision",
                        Route::Recipe => "recipe",
                        Route::External => "external_diff",
                    };
                    let source = self.timed(name, &base, |this, m| {
                        let source = if this.r.route == Route::External {
                            this.external
                                .take()
                                .ok_or_else(|| Problem::blocked("An external patch is required."))?
                        } else {
                            if this.r.route == Route::Agent {
                                if this.r.usage.model_calls >= this.r.limits.max_model_calls {
                                    return Err(Problem::exhausted(
                                        "Model decision limit reached.",
                                    ));
                                }
                                this.r.usage.model_calls += 1;
                            }
                            edits::propose(
                                &this.r.task,
                                this.r.base.language,
                                &this.r.base.source,
                                &base,
                                this.r.route,
                                this.r.before.as_ref().unwrap(),
                            )?
                        };
                        m.bytes_out = source.len() as u64;
                        Ok(source)
                    })?;
                    self.timed("seal", &base, |this, m| {
                        this.clock.guard()?;
                        let candidate = Candidate::seal(&this.r.base, &source)?;
                        m.bytes_out = candidate.patch.len() as u64;
                        this.journal.append(&Record::Sealed {
                            candidate: candidate.clone(),
                        })?;
                        this.r.candidate = Some(candidate);
                        this.working = Some(source);
                        Ok(())
                    })?;
                }
                Step::Candidate => {
                    self.timed("candidate", &current, |this, m| {
                        this.dispatch(Phase::Candidate, m)
                    })?;
                    self.ui.witness("After", self.r.after.as_ref().unwrap());
                }
                Step::Accept => {
                    self.timed("acceptance", &current, |this, _| {
                        this.r.proof(&this.frozen)?;
                        this.r.base.revalidate()?;
                        this.clock.guard()?;
                        this.r.trace.first_valid_candidate_us = Some(this.clock.elapsed());
                        Ok(())
                    })?;
                    return Ok(());
                }
            }
        }
        Err(Problem::exhausted("Bounded action allowance exhausted."))
    }

    fn dispatch(&mut self, phase: Phase, m: &mut Metrics) -> Result<()> {
        self.clock.admit()?;
        self.r.base.revalidate()?;
        if self.r.usage.guest_attempts >= self.r.limits.max_guest_runs {
            return Err(Problem::exhausted("Guest run limit reached."));
        }
        let (revision, source) = match phase {
            Phase::Baseline => (&self.r.base.manifest.revision, &self.r.base.source),
            Phase::Candidate => (
                &self.r.candidate.as_ref().unwrap().manifest.revision,
                self.working.as_ref().unwrap(),
            ),
        };
        if self.r.base.candidate(source).revision != *revision {
            return Err(Problem::stale(
                "The private revision changed before dispatch.",
            ));
        }
        let effect = store::id()?;
        self.journal.append(&Record::Intent {
            effect: effect.clone(),
            phase,
            revision: revision.clone(),
        })?;
        self.r.unresolved_effects.push(effect.clone());
        self.r.usage.guest_attempts += 1;
        let evidence: Result<Evidence> = guest::run(
            &effect,
            self.r.base.language,
            source,
            &self.frozen,
            self.clock,
            m,
            || self.ui.guest_created(phase, &effect),
        )
        .and_then(|rows| self.frozen.grade(phase, revision, rows));
        if evidence
            .as_ref()
            .is_err_and(|p| p.status == Status::Unresolved)
        {
            return evidence.map(|_| ());
        }
        self.journal.append(&Record::Settled {
            effect,
            observation_digest: evidence.as_ref().ok().map(|e| e.observation_digest.clone()),
        })?;
        self.r.unresolved_effects.clear();
        let evidence = evidence?;
        match phase {
            Phase::Baseline => self.r.before = Some(evidence),
            Phase::Candidate => self.r.after = Some(evidence),
        }
        Ok(())
    }
}

pub fn run(request: Request, clock: &Clock, state: Option<&Path>, ui: &mut Ui) -> Result<Receipt> {
    let task = store::id()?;
    let mut trace = Trace::new();
    let mark = trace.start(clock, "setup", "working");
    let base = capture(&request.base, request.language, state)?;
    let frozen = Frozen::new(IMAGE);
    let store = Store::open(state, base.root.as_deref(), true)?;
    let mut r = Receipt::start(&task, request.route, base, clock, &frozen);
    ui.plan(&r)?;
    let journal = store.journal(&r)?;
    trace.finish(
        clock,
        &task,
        mark,
        Metrics {
            bytes_in: r.base.manifest.bytes as u64,
            ..Default::default()
        },
        None,
    );
    ui.span(trace.spans.last().unwrap());
    r.trace = trace;
    let mut executor = Executor {
        r,
        clock,
        ui,
        journal,
        frozen,
        external: None,
        working: None,
    };
    if let Err(p) = executor.execute(request) {
        executor.r.add_problem(p)
    }
    let r = &mut executor.r;
    if let Err(p) = clock.guard() {
        r.add_problem(p)
    }
    if let Err(p) = r.base.revalidate() {
        r.add_problem(p)
    }
    r.elapsed_us = clock.elapsed();
    r.decide();
    if let Err(p) = r.current(wall_ms()) {
        r.add_problem(p);
        r.decide();
    }
    let mut saved = executor.journal.prepare(&store, r)?;
    // A slow filesystem can consume the remaining deadline or allow a source
    // change while the receipt is syncing. Recheck before showing the result.
    let mut late = Vec::new();
    if let Err(problem) = saved.current(wall_ms())
        && !saved.problems.contains(&problem)
    {
        late.push(problem);
    }
    let elapsed_us = clock.elapsed();
    if let Err(problem) = clock.guard()
        && !saved.problems.contains(&problem)
    {
        late.push(problem);
    }
    // Even a clean close has a second frame. A crash or ENOSPC between
    // preparation and the delivery decision must leave no exportable prefix.
    saved.deliver(&late, elapsed_us)?;
    executor.journal.append(&Record::Delivery {
        reasons: late,
        elapsed_us,
    })?;
    if store.load(&task)? != saved {
        return Err(Problem::recovery(
            "The delivery decision could not be confirmed.",
        ));
    }
    Ok(saved)
}
