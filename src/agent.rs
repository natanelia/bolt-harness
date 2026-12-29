//! One owner for the bounded coding loop. Tool data and model proposals are
//! untrusted. Only a fresh grade of the delivered revision can close a fix.
mod sandbox;
use crate::provider::projection::Tracking;
use crate::{
    contract::{self, Evidence, Frozen, Grade, REQUIRED, Structure},
    edit::{Focus, ReadGroup, Recalled, Workspace},
    guest,
    guidance::{self, Reason},
    obligation::Lookup,
    problem::{Problem, Result, Status, digest, hash_json, short},
    provider::{self, Action, Codex, Inspection, Route, Session, bedrock, chatgpt, local},
    runtime::{Clock, Metrics, Trace},
    source::{self, Scope},
    store::{self, Journal, Receipt, Record, Store, Usage},
    ui::Ui,
};
use serde_json::{Value, json};
use std::{
    collections::BTreeSet,
    path::{Path, PathBuf},
};

pub struct Request {
    pub addons: crate::addons::Options,
    pub session: Option<String>,
    pub intent: &'static str,
    pub goal: String,
    pub focus: Option<String>,
    pub focus_queries: Vec<String>,
    pub follow: Option<String>,
    pub explain_change: bool,
    pub budget: Option<PathBuf>,
    pub bedrock_cache: bool,
    pub local_profile: Option<PathBuf>,
    pub base: PathBuf,
    pub grant: source::Approval,
    pub pins: source::scan::Pins,
    pub contract: Option<PathBuf>,
    pub expect: Option<String>,
    pub test: Option<String>,
    pub regressions: Vec<String>,
    pub from: Option<String>,
    pub fork: Option<String>,
    pub at: Option<String>,
    pub patch: Option<PathBuf>,
    pub candidate: Option<String>,
    pub recipe: Option<crate::recipe::Options>,
    pub provider: Option<Route>,
    pub codex: Option<PathBuf>,
    pub account: Option<String>,
    pub model: Option<String>,
    pub region: Option<String>,
    pub aws: bedrock::Auth,
    pub expected_revision: Option<String>,
}
enum Observation {
    Data(Value),
    Search { value: Value, fresh: bool },
    Files(ReadGroup),
}
enum Driver {
    ChatGpt(Box<chatgpt::ChatGpt>),
    Bedrock(Box<bedrock::Client>),
    Codex(Codex),
    Session(Session),
    Local(Box<local::Client>),
}
struct Agent<'a> {
    reads: crate::host::Reads,
    private: Option<Box<crate::sandbox::Private>>,
    conversation: Option<Value>,
    catalog: Option<source::Catalog>,
    opening: Option<crate::chat::Opening>,
    recover_mention: bool,
    prior_difficulty: bool,
    finished_unchecked: bool,
    trust: Option<Box<crate::store::trust::Access>>,
    addons: Option<std::sync::Arc<crate::addons::Loaded>>,
    workspace: Workspace,
    r: Receipt,
    log: Option<Journal>,
    engine: Option<guest::Engine>,
    launcher: Option<guest::Launcher>,
    launch_error: Option<Problem>,
    meter: Option<store::meter::Meter>,
    ui: &'a mut Ui,
    clock: &'a Clock,
    recent: provider::projection::History,
    last_lookup: Tracking,
    results: BTreeSet<String>,
    no_progress: u8,
    mistakes: u8,
    failed_witness: Option<String>,
    retry_test: Option<u8>,
    conflict: Vec<Value>,
}

fn plan(req: &Request, r: &Receipt) -> Value {
    let label;
    let (account, exposure) = match req.provider {
        Some(Route::Local) => {
            let p = r.local.as_ref().expect("validated local plan");
            label = format!(
                "{} {} · {} MiB",
                if p.fixture() {
                    "Offline fixture"
                } else {
                    "Local model"
                },
                short(&p.model),
                p.memory_mib
            );
            (
                label.as_str(),
                "goal, selected paths, requested excerpts and check summaries to the authenticated Unix model peer",
            )
        }
        Some(Route::Bedrock) => {
            let p = r.bedrock.as_ref().expect("validated Bedrock plan");
            label = format!(
                "AWS Bedrock · {} · {} · {}",
                p.region,
                p.model,
                req.aws.label()
            );
            (
                label.as_str(),
                "goal, approved paths, requested excerpts and check summaries to AWS Bedrock Converse. Inference profiles may route across regions",
            )
        }
        Some(Route::ChatGpt) => {
            let p = r.chatgpt.as_ref().expect("validated ChatGPT plan");
            label = format!("ChatGPT · {} · {}", p.profile, p.model);
            (
                label.as_str(),
                "goal, approved paths, requested excerpts and check summaries to api.openai.com/v1/responses",
            )
        }
        Some(Route::Codex) => (
            "Codex CLI · ChatGPT sign-in required · no API keys",
            "goal, selected paths, check summaries and requested excerpts to Codex",
        ),
        Some(Route::Session) => (
            "connected session · client controls its account",
            "approved observations to the attached client over stdio",
        ),
        None => ("none", "local only"),
    };
    let sandbox = match &r.frozen {
        Some(f) if f.plan.vm() => "isolated offline Linux guest · no host project execution",
        Some(f) => f.plan.label(),
        None if r.sandbox.is_some() => "private cross-folder copies · offline guest only",
        None if r.host_commands.is_some() => "unsandboxed commands as your OS user",
        None => "private text only · no execution or verification",
    };
    let mut preview = json!({"intent":req.intent,"selection":r.scope.paths(),"inventory":r.scope.inventory,"base":r.scope.revision,
        "account":account,"model":req.model,"exposure":exposure,"sandbox":sandbox,"limits":r.limits,
        "billing":match req.provider{
            Some(Route::ChatGpt)=>chatgpt::BILLING,
            Some(Route::Bedrock)=>bedrock::BILLING,
            Some(Route::Local)=>local::BILLING,
            Some(Route::Codex)=>"Codex subscription. No API key. Quota and actual charges depend on the account.",
            Some(Route::Session)=>"Client controls billing. NymCode makes no inference requests and cannot observe client charges.",
            None=>"none"
        },
        "contract":r.frozen.as_ref().map(|f|json!({"id":f.id,"scope":f.plan.describe()})),
        "host_apply":false,"recipe":r.recipe,"explain_change":r.explain_change,"checker":r.checker,"parent":r.parent,
        "guest_profile":r.frozen.as_ref().filter(|f| f.plan.vm()).map(|_| guest::PROFILE)});
    if let Some(slot) = r.frozen.as_ref().and_then(|f| f.answered) {
        preview["contract"]["answered_case"] = json!(slot);
    }
    if r.limits.task_launcher {
        preview["launcher"] = json!(
            "experimental · stopped read-only container retained across this task · fresh isolated guest per check"
        );
    }
    if let Some(plan) = &r.addons {
        preview["addons"] = json!(plan);
    }
    if let Some(plan) = &r.local {
        preview["local"] = json!(plan);
    }
    if let Some(plan) = &r.bedrock {
        preview["bedrock"] = json!(plan);
    }
    if let Some(selection) = &r.follow {
        preview["follow"] = json!(selection);
    }
    preview
}

pub fn history_required() -> Problem {
    Problem::blocked(
        "--no-history supports files, read, search, witness, code, skills (addons or extensions) and ask --provider session without a checkpoint or MCP call. Other operations require durable state.",
    )
}

pub fn run(req: Request, location: Option<&Path>, clock: &Clock, ui: &mut Ui) -> Result<Status> {
    run_planned(req, location, clock, ui, None)
}

pub(crate) fn run_planned(
    mut req: Request,
    location: Option<&Path>,
    clock: &Clock,
    ui: &mut Ui,
    mut preview: Option<crate::chat::Preview<'_>>,
) -> Result<Status> {
    if clock.limits.no_history
        && (req.intent != "ask"
            || req.addons.uses_mcp()
            || !matches!(req.provider, Some(Route::Session))
            || req.budget.is_some()
            || req.session.is_some()
            || req.follow.is_some()
            || req.patch.is_some()
            || req.from.is_some()
            || req.fork.is_some())
    {
        return Err(history_required());
    }
    clock.limits.authorize_request(&req)?;
    clock.admit_controller(matches!(req.provider, Some(Route::Codex)))?;
    if matches!(req.provider, Some(Route::Codex | Route::ChatGpt)) && provider::in_ci() {
        return Err(Problem::blocked(
            "ChatGPT subscription dispatch is disabled in CI. Use nymcode check for independent verification.",
        ));
    }
    if req.candidate.is_some()
        && (req.intent != "check"
            || req.provider.is_some()
            || req.patch.is_some()
            || req.recipe.is_some()
            || req.from.is_some()
            || req.fork.is_some())
    {
        return Err(Problem::blocked(
            "Use --candidate only for an independent check of a saved task.",
        ));
    }
    if req.goal.trim().is_empty() || req.goal.len() > 4096 {
        return Err(Problem::blocked("Provide one task up to 4096 bytes."));
    }
    source::safe_text(&req.goal)?;
    if !req.focus_queries.is_empty() {
        if req.focus.is_some() || req.follow.is_some() || req.provider.is_none() {
            return Err(Problem::blocked(
                "Use --focus-query on an agent task without --focus or --follow.",
            ));
        }
        crate::edit::validate_literals(&req.focus_queries)?;
    }
    if req.follow.is_some()
        && (req.from.is_some()
            || req.fork.is_some()
            || req.focus.is_some()
            || req.provider.is_none())
    {
        return Err(Problem::blocked(
            "Use --follow on a fresh ask, fix or run without --focus, --from or --fork.",
        ));
    }
    if (req.from.is_some() || req.fork.is_some()) && !matches!(req.intent, "fix" | "run") {
        return Err(Problem::blocked(
            "Use --from or --fork only for a private fix or run.",
        ));
    }
    if clock.limits.retry_first && (!clock.limits.fail_fast || !matches!(req.intent, "fix" | "run"))
    {
        return Err(Problem::blocked(
            "Use --retry-first for a repair with --test and --regression.",
        ));
    }
    if clock.limits.fail_fast && (req.test.is_none() || req.regressions.is_empty()) {
        return Err(Problem::blocked(
            "--fail-fast requires --test and at least one --regression.",
        ));
    }
    if req.explain_change && (req.intent == "ask" || req.contract.is_none() && req.test.is_none()) {
        return Err(Problem::blocked(
            "--explain-change needs a fix or run with a frozen contract or test.",
        ));
    }
    if req.intent == "ask" {
        req.grant.restrict();
    }
    let live = preview.as_ref().is_some_and(crate::chat::Preview::live);
    let sandboxed = preview
        .as_ref()
        .is_some_and(crate::chat::Preview::sandboxed);
    if live {
        if sandboxed {
            crate::sandbox::allowed(clock)?;
        } else {
            crate::host::allowed(clock)?;
        }
        if !req.grant.no_paths()
            || !matches!(req.intent, "chat" | "ask")
            || req.test.is_some()
            || req.contract.is_some()
            || req.addons.summary().is_some()
        {
            return Err(Problem::blocked(
                "Live access cannot be combined with a frozen task.",
            ));
        }
    }
    if !live && req.intent != "ask" && req.grant.readonly() {
        return Err(Problem::blocked(
            "Select editable code with --file, --scope or --create.",
        ));
    }
    if req.expect.is_some() && req.contract.is_none() {
        return Err(Problem::blocked(
            "A witness answer needs a selected contract.",
        ));
    }
    if req.intent == "ask" && (req.contract.is_some() || req.test.is_some()) {
        return Err(Problem::blocked(
            "An investigation cannot run project code.",
        ));
    }
    if req.local_profile.is_some() != matches!(req.provider, Some(Route::Local)) {
        return Err(Problem::blocked(
            "Select --provider local and --local-profile FILE together.",
        ));
    }
    if req.codex.is_some() && !matches!(req.provider, Some(Route::Codex)) {
        return Err(Problem::blocked(
            "An explicit executable requires --provider codex. Direct ChatGPT never runs it.",
        ));
    }
    if req.bedrock_cache && (req.budget.is_none() || !matches!(req.provider, Some(Route::Bedrock)))
    {
        return Err(Problem::blocked(
            "Use --bedrock-cache with Bedrock and a version 2 planning budget.",
        ));
    }
    let mut bedrock = if matches!(req.provider, Some(Route::Bedrock)) {
        if clock.limits.paid_api_limit_microusd.is_some() {
            return Err(Problem::blocked(
                "No verified AWS price ceiling is available.",
            ));
        }
        if req.account.is_some() {
            return Err(Problem::blocked("--account is only for ChatGPT."));
        }
        let aws_region = req.aws.select(&req.base, clock)?;
        if req.region.is_none() {
            req.region = aws_region;
        }
        Some(bedrock::Plan::new(
            req.region.as_deref().unwrap_or_default(),
            req.model.as_deref().unwrap_or_default(),
        )?)
    } else {
        if req.aws.explicit() {
            return Err(Problem::blocked(
                "--aws-profile requires --provider bedrock.",
            ));
        }
        if req.region.is_some() {
            return Err(Problem::blocked("--region requires --provider bedrock."));
        }
        None
    };
    if matches!(req.provider, Some(Route::ChatGpt)) {
        let model = req
            .model
            .get_or_insert_with(|| chatgpt::DEFAULT_MODEL.to_owned());
        chatgpt::validate(req.account.as_deref().unwrap_or("default"), model)?;
    } else if req.account.is_some()
        || (req.model.is_some() && !matches!(req.provider, Some(Route::Codex | Route::Bedrock)))
    {
        return Err(Problem::blocked(
            "Use --account for direct ChatGPT. Model selection requires a standalone provider.",
        ));
    }
    if req.regressions.len() > 3 || (req.test.is_none() && !req.regressions.is_empty()) {
        return Err(Problem::blocked(
            "Select one --test and up to three --regression files.",
        ));
    }
    for path in req.test.iter().chain(&req.regressions) {
        req.grant.pin_test(path)?;
    }
    let task = store::id()?;
    // Project chat already sealed and independently rechecked its working
    // bytes. Move the same selection into this task, then guard it again
    // with the route and policy before dispatch. No reuse between goals.
    let captured = match &mut preview {
        Some(plan) => plan.transfer(&req)?,
        None => None,
    };
    let (mut trace, start, scope, base) = if let Some(ready) = captured {
        ready
    } else {
        let trace = Trace::new();
        let start = trace.start(clock, "snapshot", "working");
        let expected = preview
            .as_ref()
            .and_then(crate::chat::Preview::project_root);
        let (scope, base) = Scope::seal_at(&req.base, &req.grant, expected)?;
        (trace, start, scope, base)
    };
    // The workspace and receipt refer to one immutable seal. No second
    // allocation of all paths, manifest strings and identity digests.
    let scope = std::sync::Arc::new(scope);
    let pins = req.pins.reconcile(&scope, &base, clock)?;
    // Focus selects an ordinary inspect within the grant. Reject a missing
    // path before opening an account, creating a journal or starting a guest.
    let focus = req.focus.as_deref().map(Focus::parse).transpose()?;
    if let Some(focus) = &focus
        && (!focus.approved(&scope) || req.provider.is_none())
    {
        return Err(Problem::blocked(
            "Every focus path must be exact and already approved.",
        ));
    }
    if !live && req.intent != "ask" && !scope.entries.values().any(|e| e.writable) {
        return Err(Problem::blocked(
            "The selection contains no editable paths.",
        ));
    }
    let frozen = match (&req.contract, &req.test) {
        (Some(p), None) => Some(Frozen::load(p, &base, req.expect.as_deref())?),
        (None, Some(p)) => Some(Frozen::suite(p, &req.regressions, &base)?),
        (None, None) => None,
        _ => return Err(Problem::blocked("Select one acceptance source.")),
    };
    if let Some(f) = &frozen {
        f.plan.check_scope(&scope)?;
    }
    // Compare the same bytes that the checker will consume. Never rely on
    // the fixture directory name or a separate preflight read of a live path.
    if req.intent == "probe"
        && (base.len() != 1
            || base.get("graph.py").map(|v| v.as_ref())
                != Some(include_str!("../tests/fixtures/lanes/graph.py"))
            || !frozen.as_ref().is_some_and(|f| {
                f.identity
                    == digest(
                        "bolt.contract-file/1",
                        &[include_bytes!("../tests/fixtures/lanes/acceptance.json")],
                    )
            })
            || req.provider.is_some()
            || req.patch.is_none())
    {
        return Err(Problem::blocked(
            "The guest probe requires the unmodified bundled fixture.",
        ));
    }
    clock
        .limits
        .authorize_frozen(&scope.root, frozen.as_ref())?;
    if clock.limits.group_launcher
        && frozen
            .as_ref()
            .and_then(|f| f.group_digest(&scope.revision))
            .is_none()
    {
        return Err(Problem::blocked(
            "--group-launcher requires two to four test files for the same runtime.",
        ));
    }
    if let Some(path) = frozen.as_ref().and_then(|f| f.path.as_ref()) {
        let contract_path = path
            .canonicalize()
            .map_err(|e| Problem::io("Cannot identify check contract", e))?;
        if scope
            .entries
            .keys()
            .any(|path| scope.root.join(path) == contract_path)
        {
            return Err(Problem::blocked(
                "A frozen contract cannot also be a project input.",
            ));
        }
    }
    let mut local = if let Some(path) = &req.local_profile {
        let client = local::Client::open(path, &scope.root)?;
        client
            .plan
            .admit(clock, frozen.as_ref().is_some_and(|f| f.plan.vm()))?;
        Some(Box::new(client))
    } else {
        None
    };
    if let Some(path) = &req.budget {
        let plan = bedrock
            .as_mut()
            .ok_or_else(|| Problem::blocked("An AWS planning budget needs --provider bedrock."))?;
        let rates = store::meter::Rates::read(path, &scope.root)?;
        rates.validate(plan)?;
        rates.fits(0)?;
        plan.rates = Some(rates);
        plan.checkpoint = req.bedrock_cache;
        plan.validate()?;
    }
    let addons = req.addons.load(&scope.root, &clock.limits)?;
    let bytes = base.values().map(|s| s.len() as u64).sum();
    trace.finish(
        clock,
        &task,
        start,
        Metrics {
            bytes_in: bytes,
            ..Default::default()
        },
        None,
    );
    let mut limits = clock.limits.clone();
    limits.max_guest_runs = limits
        .max_guest_runs
        .map(|n| n.saturating_mul((1 + req.regressions.len()) as u8));
    if limits.task_launcher
        && (limits.group_launcher
            || frozen
                .as_ref()
                .and_then(|f| f.task_digest(&scope.revision, limits.max_guest_runs?))
                .is_none())
    {
        return Err(Problem::blocked(
            "--task-launcher requires guest checks for the same runtime and a finite edit allowance. Set --max-edits in chat.",
        ));
    }
    let (recipe, mut materialized) = if let Some(operation) = req.recipe.as_ref() {
        if req.intent != "recipe" || req.provider.is_some() || req.patch.is_some() {
            return Err(Problem::blocked("A recipe has one deterministic input."));
        }
        let contract = frozen.as_ref().ok_or_else(|| {
            Problem::blocked("A recipe needs an independent --test or --contract.")
        })?;
        let mark = trace.start(clock, "recipe", &scope.revision);
        match operation.resolve(&scope, &base, contract, &limits, ui, clock)? {
            crate::recipe::Resolution::Preview(status) => return Ok(status),
            crate::recipe::Resolution::Apply(binding, patch) => {
                trace.finish(
                    clock,
                    &task,
                    mark,
                    Metrics {
                        bytes_in: bytes,
                        bytes_out: patch.len() as u64,
                        ..Default::default()
                    },
                    None,
                );
                (Some(binding), Some(patch))
            }
        }
    } else {
        (None, None)
    };
    let registration = if matches!(req.provider, Some(Route::ChatGpt)) {
        let mark = trace.start(clock, "registration", &scope.revision);
        clock.guard()?;
        clock
            .limits
            .permit(Some(&scope.root), &[crate::policy::Right::Chatgpt])?;
        let value = if preview.is_some() {
            Some(chatgpt::Registration::inspect_for_chat(
                req.account.as_deref(),
                req.model.as_deref(),
                &scope.root,
                &task,
                clock,
            )?)
        } else {
            chatgpt::Registration::inspect(
                req.account.as_deref().unwrap_or("default"),
                &scope.root,
                &task,
            )?
        };
        trace.finish(clock, &task, mark, Metrics::default(), None);
        value
    } else {
        None
    };
    let bedrock_pin = if bedrock.is_some() {
        let mark = trace.start(clock, "bedrock_credential", &scope.revision);
        clock.guard()?;
        clock
            .limits
            .permit(Some(&scope.root), &[crate::policy::Right::Bedrock])?;
        let pin = req.aws.pin(&task);
        trace.finish(clock, &task, mark, Metrics::default(), None);
        pin
    } else {
        None
    };
    let mut r = Receipt {
        sandbox: sandboxed.then(Box::default),
        host_commands: (live && !sandboxed).then_some(0),
        host: Some(false),
        install_identity: None,
        install_index: None,
        addons: addons.as_ref().map(|v| Box::new(v.plan.clone())),
        bedrock_pin,
        registration,
        pins,
        follow: None,
        session: None,
        recipe,
        task: task.clone(),
        parent: None,
        goal_digest: match &req.focus {
            Some(path) => digest(
                "bolt.focused-goal/1",
                &[req.goal.as_bytes(), path.as_bytes()],
            ),
            None if !req.focus_queries.is_empty() => {
                hash_json("bolt.query-goal/1", &(&req.goal, &req.focus_queries))
            }
            None => digest("bolt.goal/1", &[req.goal.as_bytes()]),
        },
        intent: req.intent.into(),
        explain_change: req.explain_change,
        provider: req.provider.map(Route::name).unwrap_or("none").into(),
        bedrock,
        local: local.as_ref().map(|p| p.plan.clone()),
        chatgpt: if matches!(req.provider, Some(Route::ChatGpt)) {
            Some(store::ChatGptPlan {
                prefix_cache: false,
                profile: req.account.as_deref().unwrap_or("default").into(),
                model: req
                    .model
                    .as_deref()
                    .unwrap_or(chatgpt::DEFAULT_MODEL)
                    .into(),
            })
        } else {
            None
        },
        checker: contract::checker_id(),
        revision: scope.revision.clone(),
        scope: scope.clone(),
        frozen,
        started_ms: clock.wall_ms,
        elapsed_us: 0,
        limits,
        patch: String::new(),
        before: None,
        after: None,
        first_tests: Default::default(),
        restored: None,
        usage: Usage {
            billed_microusd: req.provider.is_none().then_some(0),
            ..Usage::default()
        },
        trace,
        status: Status::Partial,
        problems: vec![],
        answer: String::new(),
        refs: vec![],
        lookups: vec![],
        pending: None,
        launcher: None,
    };
    let mut trust = None;
    let mut conversation = None;
    let mut follow_up = None;
    let mut opening = None;
    let mut recover_mention = false;
    let mut prior_difficulty = false;
    if let Some(preview) = preview {
        // Approve the exact route already bound to this private snapshot.
        // No task journal, provider request or guest is open at this point.
        r.authority()?;
        let mark = r.trace.start(clock, "review_request", &r.revision);
        if let Some((access, memory)) = preview.confirm(&r, ui, clock)? {
            if let Some(plan) = r.chatgpt.as_mut() {
                plan.prefix_cache = memory.prefix_cache;
            }
            if let Some(client) = local.as_mut() {
                client.bind_chat(&mut memory.cache);
            }
            conversation = memory.view(&r, &req.goal);
            if let Some(prior) = &conversation {
                r.goal_digest = hash_json("bolt.conversation/1", &(&r.goal_digest, prior));
            }
            prior_difficulty = memory.learning.consume_difficulty(&r);
            // Restore, session and follow-up records are populated after
            // this preview. Check the request itself before proposing a read.
            let contextual = conversation.is_some()
                || req.focus.is_some()
                || !req.focus_queries.is_empty()
                || req.session.is_some()
                || req.follow.is_some()
                || req.candidate.is_some()
                || req.patch.is_some()
                || req.from.is_some()
                || req.fork.is_some();
            opening = memory
                .learning
                .prepare(&r, &req.goal, contextual)
                .or_else(|| {
                    guidance::mention::requested(&r, &req.goal, contextual)
                        .map(crate::chat::Opening::GuidedMention)
                });
            recover_mention = !contextual
                && opening.is_none()
                && r.limits.help_level.auto()
                && memory.learning.can_recover();
            follow_up = Some((memory, req.goal.clone()));
            trust = Some(access);
        }
        r.trace.finish(clock, &task, mark, Metrics::default(), None);
        clock.guard()?;
        r.authority()?;
        // Interactive reviews waited for a human and must reopen the
        // selection here. A saved project grant confirmed the very seal
        // we just checked, with no wait. Reopen after local bookkeeping
        // at the first operation or disclosure boundary.
        if trust.is_none() || live {
            scope.guard(&base)?;
        }
        if let Some(client) = &local {
            client.guard()?;
        }
        if let Some(target) = &r.chatgpt
            && Some(chatgpt::Registration::inspect_for_chat(
                Some(&target.profile),
                Some(&target.model),
                &scope.root,
                &task,
                clock,
            )?) != r.registration
        {
            return Err(Problem::blocked(
                "ChatGPT profile changed. Review a fresh request.",
            ));
        }
        clock.guard()?;
    }
    let store = (!clock.limits.no_history)
        .then(|| Store::open(location, Some(&scope.root), true))
        .transpose()?;
    let private = if let Some(report) = r.sandbox.as_mut() {
        let draft = follow_up
            .as_ref()
            .and_then(|(memory, _)| memory.draft.as_ref());
        let work = if let Some(draft) = draft {
            let mark = r.trace.start(clock, "sandbox_restore", &scope.revision);
            let work = draft
                .restore(
                    trust
                        .as_deref()
                        .ok_or_else(|| Problem::blocked("Missing sandbox grant."))?,
                    store.as_ref().ok_or_else(history_required)?,
                    clock,
                )
                .map_err(|mut p| {
                    p.reason
                        .push_str(" Use /base to set the draft aside and start from disk.");
                    p
                })?;
            report.prior = Some(draft.clone());
            r.trace.finish(clock, &task, mark, Metrics::default(), None);
            ui.progress(
                "sandbox_restore",
                json!({"task":draft.task}),
                "  •  Using private draft  ·  /base returns to disk",
            )?;
            work
        } else {
            crate::sandbox::Private::default()
        };
        Some(Box::new(work))
    } else {
        None
    };
    r.follow = if let Some(id) = &req.follow {
        let mark = r.trace.start(clock, "follow_source", &scope.revision);
        let selection = store
            .as_ref()
            .ok_or_else(history_required)?
            .follow(id, &scope, &base, clock)?;
        r.trace.finish(clock, &task, mark, Metrics::default(), None);
        Some(selection)
    } else {
        None
    };
    if let Some(id) = req.candidate.as_ref() {
        let mark = r.trace.start(clock, "select_candidate", &r.revision);
        let (origin, patch) = store.as_ref().ok_or_else(history_required)?.reassess(
            id,
            req.expected_revision.as_deref(),
            &r,
            &base,
        )?;
        r.parent = Some(origin);
        r.validate_regrade()?;
        r.trace.finish(
            clock,
            &task,
            mark,
            Metrics {
                bytes_in: patch.len() as u64,
                ..Default::default()
            },
            None,
        );
        materialized = Some(patch);
    }
    let seed = if let Some(id) = req.from.as_ref().or(req.fork.as_ref()) {
        let mark = r.trace.start(clock, "restore", &r.revision);
        let (parent, patch) = store.as_ref().ok_or_else(history_required)?.continuation(
            id,
            &r,
            req.fork.is_some(),
            req.at.as_deref(),
            &req.aws,
        )?;
        r.parent = Some(parent);
        r.validate_regrade()?;
        r.trace.finish(
            clock,
            &task,
            mark,
            Metrics {
                bytes_in: patch.len() as u64,
                ..Default::default()
            },
            None,
        );
        Some(patch)
    } else {
        None
    };
    r.authority()?;
    // Hold one writer for the entire turn. An unresolved previous receipt
    // cannot authorize another dispatch, even from a separate controller.
    let mut session = if let Some(id) = &req.session {
        let mark = r.trace.start(clock, "session_restore", &r.revision);
        let writer = store::session::Writer::open(
            store.as_ref().ok_or_else(history_required)?,
            id,
            &r.scope.root,
            clock,
        )?;
        r.session = Some(writer.anchor());
        r.trace.finish(clock, &task, mark, Metrics::default(), None);
        Some(writer)
    } else {
        None
    };
    ui.bind(&task);
    // The lease spans the entire task, including failed attempts, checks,
    // journal delivery and client disconnects. A fork obtains its own lease.
    let _lease = if r.limits.pool_mib.is_some() {
        let mark = r.trace.start(clock, "pool_admission", &r.revision);
        let lease = store
            .as_ref()
            .ok_or_else(history_required)?
            .reserve_capacity(&mut r, clock)?;
        r.trace
            .finish(clock, &r.task, mark, Metrics::default(), None);
        Some(lease)
    } else {
        None
    };
    // Reviewed chat emits a compact starting line, never the full CLI plan.
    let mut preview = if trust.is_some() && !ui.json {
        json!({})
    } else {
        plan(&req, &r)
    };
    if let Some(focus) = &focus {
        preview["focus"] = focus.plan();
    } else if !req.focus_queries.is_empty() {
        preview["focus"] = json!({"literals":req.focus_queries.len(),"scope":"selected files only",
            "include_line":true});
    }
    if !r.pins.is_empty() {
        preview["matched_scans"] = json!(r.pins);
    }
    if let Some(session) = &session {
        preview["session"] = session.plan();
    }
    if let Some(pool) = r.trace.memory.pool {
        preview["pool"] = json!(pool);
    }
    let meter = if let (Some(rates), Some(path)) = (
        r.bedrock.as_ref().and_then(|p| p.rates.as_ref()),
        &req.budget,
    ) {
        let meter = store::meter::Meter::open(
            store.as_ref().ok_or_else(history_required)?,
            rates.clone(),
            path.clone(),
            &scope.root,
        )?;
        rates.fits(meter.committed())?;
        preview["billing"] = json!(format!(
            "AWS · {} · {} of {} micro-USD committed · reserve {} per request · local estimates only, invoice unknown",
            rates.account_label,
            meter.committed(),
            rates.limit_microusd,
            rates.ceiling()?
        ));
        if req.bedrock_cache {
            preview["billing"] = json!(format!(
                "{} · AWS cache checkpoint after instructions, default TTL",
                preview["billing"].as_str().unwrap_or_default()
            ));
        }
        preview["committed_before_microusd"] = json!(meter.committed());
        Some(meter)
    } else {
        None
    };
    let mark = r.trace.start(clock, "plan", &r.revision);
    let catalog = if trust.is_some() && !live {
        source::Catalog::new(&r.scope, &req.goal)
    } else {
        None
    };
    ui.plan(&r, &req.goal, preview)?;
    r.trace
        .finish(clock, &r.task, mark, Metrics::default(), None);
    let log = if let Some(store) = store.as_ref() {
        let mark = r.trace.start(clock, "journal_open", &r.revision);
        let log = store.begin(&r, session.is_some())?;
        if let Some(writer) = session.as_mut() {
            writer.attach(store, &r, clock)?;
        }
        r.trace
            .finish(clock, &r.task, mark, Metrics::default(), None);
        Some(log)
    } else {
        None
    };
    let mut agent = Agent {
        reads: Default::default(),
        private,
        conversation,
        catalog,
        opening,
        recover_mention,
        prior_difficulty,
        finished_unchecked: false,
        trust,
        addons,
        workspace: Workspace::new(scope, base),
        r,
        log,
        engine: None,
        launcher: None,
        launch_error: None,
        meter,
        ui,
        clock,
        recent: provider::projection::History::default(),
        last_lookup: Tracking::None,
        results: BTreeSet::new(),
        no_progress: 0,
        mistakes: 0,
        failed_witness: None,
        retry_test: None,
        conflict: Vec::new(),
    };
    if let Err(p) = agent.execute(req, seed, local, materialized, focus) {
        agent.r.issue(p);
    }
    // A lost model reply and a failed launcher removal are independent.
    // Cancellation, revocation and exhaustion must still take this path.
    if let Err(problem) = agent.retire_launcher() {
        agent.r.issue(problem);
    }
    if agent.private.is_some()
        && let Err(problem) = agent.guard()
    {
        agent.r.issue(problem);
    }
    let r = &mut agent.r;
    if let Some(lease) = &r.launcher {
        r.issue(Problem::recovery(format!(
            "Unconfirmed task launcher {}. Reconcile independently of provider usage.",
            lease.effect
        )));
    }
    if let Some(effect) = &r.pending {
        let id = effect.clone();
        r.issue(Problem::recovery(format!(
            "Unconfirmed effect {id}. No automatic retry or delivery."
        )));
        // Preserve the open intent in the receipt. Recovery cannot invent a settlement.
    }
    if let Ok(after) = r.grade(false)
        && !after.failures.is_empty()
    {
        r.issue(Problem::new(
            Status::Failed,
            "The current candidate contradicts a required check.",
        ));
    }
    r.trace.memory.close();
    if agent.trust.is_some() && agent.log.is_some() {
        r.prepare_delivery(clock, &agent.workspace.original);
    } else {
        r.refresh(clock, &agent.workspace.original);
    }
    if r.problems.is_empty() && !matches!(r.status, Status::Answered | Status::Verified) {
        r.issue(Problem::partial("No accepted result was produced."));
    }
    // The only volatile delivery is an explicitly selected, effect-free
    // lookup. All other outcomes pass the receipt's durability barrier.
    let mut delivery_lock = match (agent.log, store.as_ref()) {
        (Some(log), Some(store)) => {
            Some(log.commit(r, clock, store, &agent.workspace.original, || {
                // Sandbox copies sit outside the empty project selection.
                // Reopen them on both sides of the receipt durability barrier.
                match (&agent.private, &agent.trust) {
                    (Some(private), Some(access)) => private.guard(access, clock),
                    (Some(_), None) => Err(Problem::blocked("Missing sandbox grant.")),
                    (None, Some(access)) => access.current(clock),
                    (None, None) => Ok(()),
                }
            })?)
        }
        (None, None) if r.limits.no_history && r.local_read() => None,
        _ => return Err(Problem::recovery("Missing required task journal.")),
    };
    if let Some(access) = &agent.trust
        && let Err(problem) = access.publish(
            r,
            &agent.workspace.original,
            &agent.workspace.files,
            agent.finished_unchecked,
            delivery_lock.as_mut(),
            clock,
        )
    {
        if r.host.is_none() {
            r.issue(Problem::recovery(format!(
                "Installation incomplete. Check the checkout and {}-original backups. {}",
                r.task, problem.reason
            )));
        } else {
            r.issue(problem);
        }
    }
    drop(delivery_lock);
    if let Some((memory, goal)) = follow_up {
        memory.learning.settle(r, &goal);
        memory.finish(goal, r, &agent.workspace);
    }
    agent.ui.deliver(r.status, |ui| {
        r.authority()?;
        if let Some(access) = &agent.trust {
            access.guard().map_err(|mut p| {
                // Never obscure a completed or uncertain host effect when
                // withholding the answer and inline patch from the terminal.
                if r.host == Some(true) {
                    p.reason.push_str(" Project files were saved.");
                } else if r.host.is_none() {
                    p.reason.push_str(" Project installation is unresolved.");
                }
                if r.host_commands.is_some_and(|n| n != 0) {
                    p.reason.push_str(" Host commands may have changed files.");
                }
                p.reason.push_str(&format!(" Review task {}.", r.task));
                p
            })?;
        }
        if let Some(patch) = ui.inline_patch(r.display_patch()) {
            ui.diff(&patch)?;
        }
        ui.result(r, None, false)
    })
}

impl Agent<'_> {
    fn active_base(&self) -> String {
        self.private
            .as_ref()
            .map_or_else(|| self.workspace.alias(), |private| private.base())
    }

    fn ready(&self) -> Result<()> {
        self.clock.guard()?;
        if let Some(problem) = &self.launch_error {
            return Err(problem.clone());
        }
        if self.r.pending.is_some() {
            return Err(Problem::recovery(
                "Resolve pending work before any new dispatch.",
            ));
        }
        Ok(())
    }

    fn guard(&self) -> Result<()> {
        self.ready()?;
        self.recheck()
    }

    fn recheck_addons(&self) -> Result<()> {
        if let Some(addons) = &self.addons {
            addons.current(&self.r.scope.root)?;
        }
        Ok(())
    }
    fn permissions(&self) -> Result<()> {
        if let Some(access) = &self.trust {
            access.current(self.clock)?;
        }
        self.r.authority()?;
        self.recheck_addons()
    }

    fn recheck(&self) -> Result<()> {
        self.permissions()?;
        self.r.scope.guard(&self.workspace.original)?;
        self.check_private_inputs()?;
        if let Some(f) = &self.r.frozen {
            f.current(&self.workspace.original)?;
        }
        self.clock.guard()
    }

    /// Reopen the origins of private copies after a durable intent. A
    /// permission check alone cannot establish currency across a sync.
    fn check_private_inputs(&self) -> Result<()> {
        if let Some(private) = &self.private {
            private.guard(
                self.trust
                    .as_ref()
                    .ok_or_else(|| Problem::blocked("Missing sandbox grant."))?,
                self.clock,
            )?;
        }
        Ok(())
    }
    fn timed<T>(
        &mut self,
        name: &'static str,
        work: impl FnOnce(&mut Self, &mut Metrics) -> Result<T>,
    ) -> Result<T> {
        let mark = self.r.trace.start(self.clock, name, &self.r.revision);
        let mut metrics = Metrics::default();
        if matches!(name, "host" | "sandbox") {
            metrics.effect_id = self.r.pending.clone();
        } else if matches!(name, "chatgpt" | "codex" | "local" | "bedrock" | "session") {
            metrics.effect_id = self.r.pending.clone();
            metrics.decision = Some(self.r.usage.decisions + u32::from(name == "session"));
        }
        let outcome = if self.r.pending.is_some()
            || matches!(
                name,
                "account" | "account_recheck" | "authorize" | "isolation"
            ) {
            self.clock
                .guard()
                .and_then(|_| self.r.authority())
                .and_then(|_| self.recheck_addons())
                // The project may have been revoked while the journal was syncing.
                .and_then(|_| {
                    self.trust
                        .as_ref()
                        .map_or(Ok(()), |access| access.current(self.clock))
                })
                .and_then(|_| work(self, &mut metrics))
        } else {
            work(self, &mut metrics)
        };
        self.r.trace.finish(
            self.clock,
            &self.r.task,
            mark,
            metrics,
            outcome.as_ref().err(),
        );
        outcome
    }
    fn intent(&mut self, name: &str, request: String) -> Result<String> {
        self.guard()?;
        let effect = store::id()?;
        // Task launchers already have a durable physical lease. A model
        // request or a logical start must never acquire its own removal right.
        let engine = if matches!(name, "guest" | "guest_group" | "sandbox")
            && !self.r.limits.task_launcher
        {
            Some(self.engine()?.binding().to_owned())
        } else {
            None
        };
        let reservation = if name == "bedrock"
            && let Some(meter) = &mut self.meter
        {
            let line = meter.reserve(&self.r.task, &effect, &request)?;
            let reservation = line.reservation.clone();
            self.r.usage.estimates.push(line);
            Some(reservation)
        } else {
            None
        };
        self.log
            .as_mut()
            .ok_or_else(history_required)?
            .append(&Record::Intent {
                engine,
                reservation,
                effect: effect.clone(),
                operation: name.into(),
                revision: self.r.revision.clone(),
                request,
            })?;
        self.r.pending = Some(effect.clone());
        #[cfg(all(test, target_os = "linux"))]
        if self.private.is_some() && name == "local" {
            sandbox::after_intent();
        }
        Ok(effect)
    }
    fn settle<T>(&mut self, effect: String, outcome: &Result<T>) -> Result<()> {
        if self.r.pending.as_ref() != Some(&effect) {
            return Err(Problem::recovery("Unrecognized pending effect."));
        }
        if let Err(error) = outcome
            && error.status == Status::Unresolved
        {
            return Err(error.clone());
        }
        let estimate = if let Some(meter) = &mut self.meter
            && self
                .r
                .usage
                .estimates
                .last()
                .is_some_and(|e| e.effect == effect)
        {
            let usage = &mut self.r.usage;
            if usage.reported_turns != usage.api_key_calls {
                return Err(Problem::recovery(
                    "No usage breakdown was received. The AWS reservation stays open. No retry.",
                ));
            }
            // Settle exactly this attempt. Cumulative input cannot tell
            // us which tokens were charged as reads, writes or fresh input.
            let report = self
                .r
                .trace
                .spans
                .iter()
                .rev()
                .find(|span| {
                    span.operation == "bedrock" && span.metrics.effect_id.as_ref() == Some(&effect)
                })
                .and_then(|span| span.metrics.tokens)
                .ok_or_else(|| {
                    Problem::recovery(
                        "Missing AWS usage for this request. The reservation stays open.",
                    )
                })?;
            let estimate = meter.settle(&effect, report)?;
            usage.estimates.last_mut().unwrap().observed = Some(estimate.clone());
            Some(estimate)
        } else {
            None
        };
        self.log
            .as_mut()
            .ok_or_else(history_required)?
            .append(&Record::Settled {
                estimate,
                effect,
                outcome: outcome
                    .as_ref()
                    .err()
                    .map(|p| p.status.title())
                    .unwrap_or("observed")
                    .into(),
            })?;
        self.r.pending = None;
        Ok(())
    }
    fn engine(&self) -> Result<&guest::Engine> {
        self.engine
            .as_ref()
            .ok_or_else(|| Problem::blocked("Missing verified guest engine."))
    }

    fn open_launcher(&mut self) -> Result<()> {
        self.timed("launcher_open", |s, metrics| {
            s.guard()?;
            let engine = s.engine()?;
            let lease = store::LauncherLease::new(&s.r, engine.binding().to_owned())?;
            let holder = guest::Launcher::for_task(
                engine,
                &lease.effect,
                s.r.limits
                    .max_guest_runs
                    .ok_or_else(|| Problem::blocked("Missing task launcher allowance."))?,
            )?;
            s.guard()?;
            s.log
                .as_mut()
                .ok_or_else(history_required)?
                .append(&Record::Launcher {
                    lease: lease.clone(),
                })?;
            metrics.effect_id = Some(lease.effect.clone());
            s.r.launcher = Some(lease);
            s.launcher = Some(holder);
            Ok(())
        })
    }

    fn retire_launcher(&mut self) -> Result<()> {
        let Some(mut holder) = self.launcher.take() else {
            return Ok(());
        };
        let effect = holder.effect().to_owned();
        let mark = self
            .r
            .trace
            .start(self.clock, "launcher_cleanup", &self.r.revision);
        // Do not call timed() here. A pending provider dispatch or a spent
        // foreground deadline cannot prevent bounded cleanup of our own ID.
        let result = holder.close(self.clock).and_then(|()| {
            if self.r.launcher.as_ref().is_none_or(|l| l.effect != effect) {
                return Err(Problem::recovery("Task launcher binding lost."));
            }
            self.log
                .as_mut()
                .ok_or_else(history_required)?
                .append(&Record::Retired {
                    effect: effect.clone(),
                })
                .map_err(|_| Problem::recovery("Task launcher retirement was not recorded."))?;
            self.r.launcher = None;
            Ok(())
        });
        self.r.trace.finish(
            self.clock,
            &self.r.task,
            mark,
            Metrics {
                effect_id: Some(effect),
                ..Default::default()
            },
            result.as_ref().err(),
        );
        result
    }

    fn observe(
        &mut self,
        index: usize,
        last: bool,
        structure: Option<Structure>,
        m: &mut Metrics,
        launcher: Option<&mut guest::Launcher>,
    ) -> Result<Evidence> {
        if let Some(holder) = launcher.as_deref() {
            if self.r.pending.as_deref() != Some(holder.effect()) {
                return Err(Problem::recovery("Guest group intent mismatch."));
            }
            self.recheck()?;
        } else {
            self.guard()?;
        }
        let f = self
            .r
            .frozen
            .as_ref()
            .ok_or_else(|| Problem::partial("No independent check registered."))?;
        let body = if let Some(task) = f.plan.request(index) {
            self.clock.admit()?;
            if self
                .r
                .limits
                .max_guest_runs
                .is_some_and(|n| self.r.usage.guest_attempts >= u32::from(n))
            {
                return Err(Problem::exhausted("Guest run allowance exhausted."));
            }
            let request = hash_json(
                "bolt.guest/1",
                &(&task, &self.r.revision, &f.id, guest::IMAGE),
            );
            let adapter = f.plan.adapter(index);
            let effect = if let Some(holder) = launcher.as_deref() {
                let effect = holder.effect().to_owned();
                self.log
                    .as_mut()
                    .ok_or_else(history_required)?
                    .append(&Record::GuestMember {
                        effect: effect.clone(),
                        index,
                        request,
                        revision: self.r.revision.clone(),
                    })?;
                effect
            } else {
                self.intent("guest", request)?
            };
            m.effect_id = Some(effect.clone());
            self.r.usage.guest_attempts += 1;
            let mut files = self.r.scope.for_guest(&self.workspace.files);
            if let Some((name, src)) = adapter {
                files.to_mut().insert(name.to_owned(), src.into());
            }
            if let Some(holder) = launcher {
                holder.invoke(&task, &files, self.clock, m, last, || self.recheck())?
            } else if self.r.limits.task_launcher {
                let mut holder = self
                    .launcher
                    .take()
                    .ok_or_else(|| Problem::recovery("Missing task launcher."))?;
                let outcome = holder.invoke(&task, &files, self.clock, m, false, || self.recheck());
                // A failed start cannot be followed by another decision.
                // Only settle this logical run after a proven stop or removal.
                let stopped = if outcome.is_err() {
                    holder.close(self.clock)
                } else {
                    Ok(())
                };
                self.launcher = Some(holder);
                stopped?;
                if outcome
                    .as_ref()
                    .is_err_and(|e| e.status == Status::Unresolved)
                {
                    self.settle::<()>(effect, &Err(Problem::blocked("Stopped without a result.")))?;
                } else {
                    self.settle(effect, &outcome)?;
                }
                outcome?
            } else {
                let outcome = guest::run(
                    self.engine()?,
                    &effect,
                    &task,
                    &files,
                    self.clock,
                    m,
                    || self.recheck(),
                );
                self.settle(effect, &outcome)?;
                outcome?
            }
        } else {
            f.plan.observe_text(&self.r.scope, &self.workspace.files)?
        };
        self.r
            .frozen
            .as_ref()
            .unwrap()
            .evidence(&self.r.revision, structure, body)
    }
    fn collect_group(
        &mut self,
        base: bool,
        members: usize,
        structure: Option<Structure>,
        mut launcher: Option<&mut guest::Launcher>,
    ) -> Result<Evidence> {
        let key = if base { "baseline" } else { "candidate" };
        let first = self.r.first_test(&self.r.revision);
        let order = contract::test_order(members, first)
            .ok_or_else(|| Problem::recovery("Invalid test order."))?;
        let opening = order.first().copied().unwrap_or(0);
        if let Some(number) = first {
            let path = self
                .r
                .frozen
                .as_ref()
                .and_then(|f| f.plan.member(opening))
                .ok_or_else(|| {
                    Problem::recovery("The previous regression is no longer in the suite.")
                })?;
            self.ui.progress(
                "required",
                json!({"member":number,"position":1,"path":path,"revision":self.r.revision,"retry":true}),
                &format!("{} · retry failed regression first · {path}",short(&self.r.revision)),
            )?;
        }
        let mut evidence = self.timed(key, |s, m| {
            s.observe(opening, members <= 1, structure, m, launcher.as_deref_mut())
        })?;
        if members > 1 {
            for (position, &i) in order.iter().enumerate().skip(1) {
                if evidence.observed.rows.len() != position {
                    return Err(Problem::partial("Missing test file result."));
                }
                let frozen = self.r.frozen.as_ref().unwrap();
                if !base && self.r.limits.fail_fast {
                    // Reuse the independent grader before skipping any launch.
                    // A passing, incomplete, or inconsistent prefix cannot stop
                    // the group. Full observations from a parent remain binding.
                    evidence.stopped_after = Some(position as u8);
                    evidence.tested_first = first;
                    if frozen
                        .grade(&evidence, &self.r.revision, false, self.r.before.as_ref())
                        .is_ok_and(|g| !g.failures.is_empty())
                        && self.r.can_reject_early(&evidence, false)
                    {
                        break;
                    }
                    evidence.stopped_after = None;
                    evidence.tested_first = None;
                }
                let name = frozen.plan.member(i).unwrap();
                let mut notice = json!({"member":i+1,"path":name,"revision":self.r.revision});
                if first.is_some() {
                    notice["position"] = json!(position + 1);
                }
                let kind = if i == 0 {
                    "primary".to_owned()
                } else {
                    format!("regression {} of {}", i, members - 1)
                };
                self.ui.progress(
                    "required",
                    notice,
                    &format!("{} · {kind} · {name}", short(&self.r.revision)),
                )?;
                let mut member = self.timed(key, |s, m| {
                    s.observe(i, position + 1 == members, None, m, launcher.as_deref_mut())
                })?;
                if member.observed.line.is_some() || member.observed.rows.len() != 1 {
                    return Err(Problem::partial("Invalid regression inventory."));
                }
                evidence.observed.rows.append(&mut member.observed.rows);
            }
            let stopped = evidence.stopped_after;
            // Only a full inventory is reordered into contract order. A short
            // attempt retains the exact sequence that exposed the failure.
            if stopped.is_none()
                && let Some(number) = first
            {
                evidence.observed.rows[..usize::from(number)].rotate_left(1);
            }
            evidence = self.r.frozen.as_ref().unwrap().evidence(
                &self.r.revision,
                None,
                evidence.observed,
            )?;
            evidence.stopped_after = stopped;
            evidence.tested_first = stopped.and(first);
        }
        Ok(evidence)
    }
    fn candidate(&mut self) -> Result<Grade> {
        self.check(false, |_| Ok(()))
    }

    fn check(
        &mut self,
        base: bool,
        prepare: impl FnOnce(&mut Self) -> Result<()>,
    ) -> Result<Grade> {
        let mut structure = None;
        if self.r.frozen.as_ref().unwrap().plan.has_structure() {
            // The data and contract are frozen. A full pass must still cross
            // the normal execution and post-check guards on this revision.
            structure = self.timed("structure", |s, _| {
                s.clock.guard()?;
                s.r.frozen.as_ref().unwrap().structure(
                    &s.r.revision,
                    &s.r.scope,
                    &s.workspace.files,
                    base,
                )
            })?;
        }
        let rejection = structure
            .as_ref()
            .and_then(Structure::rejection)
            .filter(|e| self.r.can_reject_early(e, base));
        if rejection.is_some() {
            self.guard()?;
        } else {
            prepare(self)?;
        }
        let key = if base { "baseline" } else { "candidate" };
        self.ui.progress(
            key,
            json!({"revision":self.r.revision}),
            &format!("{} · checking required examples", short(&self.r.revision)),
        )?;
        self.r.usage.checks += 1;
        let members = self.r.frozen.as_ref().unwrap().plan.members();
        // Reserve the entire group before launching the first VM. Never
        // report a passing prefix as the required inventory.
        if rejection.is_none()
            && self
                .r
                .limits
                .max_guest_runs
                .is_some_and(|n| self.r.usage.guest_attempts as usize + members > usize::from(n))
        {
            return Err(Problem::exhausted(
                "Insufficient guest allowance for the required group.",
            ));
        }
        let evidence = if let Some(observed) = rejection {
            observed
        } else if self.clock.limits.group_launcher {
            let request = self
                .r
                .frozen
                .as_ref()
                .and_then(|f| {
                    f.ordered_group_digest(&self.r.revision, self.r.first_test(&self.r.revision))
                })
                .ok_or_else(|| {
                    Problem::blocked("Frozen group does not support a common launcher.")
                })?;
            let effect = self.intent("guest_group", request)?;
            let mut launcher = guest::Launcher::new(self.engine()?, &effect, true)?;
            let result = self.collect_group(base, members, structure, Some(&mut launcher));
            // A guard can fail between members. Always close the outer
            // launcher before settling the durable group effect.
            launcher.close(self.clock)?;
            self.settle(effect, &result)?;
            result?
        } else if self.r.limits.task_launcher {
            if base {
                self.open_launcher()?;
            }
            let result = self.collect_group(base, members, structure, None);
            if let Err(problem) = &result {
                self.launch_error = Some(problem.clone());
            }
            result?
        } else {
            self.collect_group(base, members, structure, None)?
        };
        let f = self.r.frozen.as_ref().unwrap();
        let mark = self.r.trace.start(self.clock, "grade", &self.r.revision);
        let grade = f.grade(&evidence, &self.r.revision, base, self.r.before.as_ref());
        let failure = match &grade {
            Ok(g) if !g.failures.is_empty() => Some(Problem::new(
                Status::Failed,
                "A required observation contradicts the frozen contract.",
            )),
            Err(e) => Some(e.clone()),
            _ => None,
        };
        self.r.trace.finish(
            self.clock,
            &self.r.task,
            mark,
            Metrics::default(),
            failure.as_ref(),
        );
        let grade = grade?;
        let retry = if self.r.limits.retry_first {
            f.failed_regression(&grade)
        } else {
            None
        };
        let mark = self
            .r
            .trace
            .start(self.clock, "record_check", &self.r.revision);
        let result = self
            .log
            .as_mut()
            .ok_or_else(history_required)?
            .check(f, &evidence, &grade, retry);
        self.r.trace.finish(
            self.clock,
            &self.r.task,
            mark,
            Metrics::default(),
            result.as_ref().err(),
        );
        result?;
        self.retry_test = retry;
        if base {
            self.r.before = Some(evidence);
        } else {
            self.r.after = Some(evidence);
        }
        self.guard()?;
        self.r.validate_regrade()?;
        let message = if !grade.not_run.is_empty() && self.r.limits.fail_fast {
            format!(
                "{} · {} tests not run",
                crate::ui::witness(&grade),
                grade.not_run.len()
            )
        } else if !grade.not_run.is_empty() {
            format!(
                "{} · {} function cases not run",
                crate::ui::witness(&grade),
                grade.not_run.len()
            )
        } else if base {
            format!("{} cases · {}", grade.total, crate::ui::witness(&grade))
        } else if grade.failures.is_empty() {
            format!("{} of {} passed · no skips", grade.passed, grade.total)
        } else {
            format!(
                "{} of {} passed · {}",
                grade.passed,
                grade.total,
                crate::ui::witness(&grade)
            )
        };
        self.ui.progress("evidence", json!(&grade), &message)?;
        Ok(grade)
    }
    fn seal(&mut self) -> Result<()> {
        self.timed("seal", |s, _| s.install_revision())
    }
    fn install_revision(&mut self) -> Result<()> {
        self.guard()?;
        self.log
            .as_mut()
            .ok_or_else(history_required)?
            .append(&Record::Revision {
                revision: self.workspace.revision.clone(),
                patch: self.workspace.patch.clone(),
            })?;
        if self.r.usage.edits == 1
            && self
                .r
                .parent
                .as_ref()
                .is_some_and(|p| p.extension.is_some())
        {
            self.r.restored = self.r.after.take().map(Box::new);
        }
        self.r.usage.edits += 1;
        self.r.revision = self.workspace.revision.clone();
        if let Some(number) = self.retry_test.take() {
            self.r.first_tests.insert(self.r.revision.clone(), number);
        }
        self.r.patch = self.workspace.patch.clone();
        self.r.after = None;
        for lookup in &mut self.r.lookups {
            lookup.invalidate(&self.workspace);
        }
        self.recent
            .refresh(|i, view| self.r.lookups[i].refresh(&mut self.workspace, view));
        self.ui.progress("change",json!({"base":self.workspace.alias(),"revision":self.r.revision,"patch_bytes":self.r.patch.len()}),
            &format!("{} · {} · private patch {} bytes",self.workspace.alias(),short(&self.r.revision),self.r.patch.len()))
    }
    fn accept(&mut self) -> Result<()> {
        self.guard()?;
        let before = self.r.grade(true)?;
        let after = self.r.grade(false)?;
        if !before.complete_pass()
            || !after.complete_pass()
            || before.total != after.total
            || self.r.revision == self.r.scope.revision
        {
            return Err(Problem::partial(
                "Required baseline and candidate evidence is incomplete.",
            ));
        }
        self.retire_launcher()?;
        if self.r.launcher.is_some() {
            return Err(Problem::recovery("Missing task launcher retirement."));
        }
        if self.r.limits.task_launcher {
            self.guard()?;
        }
        self.r
            .trace
            .first_valid_candidate_us
            .get_or_insert_with(|| self.clock.elapsed());
        if self.r.explain_change && self.r.answer.is_empty() {
            self.ui.progress(
                "retained",
                json!({"revision":self.r.revision,"pending":"cited explanation"}),
                "Passing patch retained. Only inspection and a cited explanation remain.",
            )?;
        } else {
            self.r.status = Status::Verified;
        }
        Ok(())
    }

    fn tools(&self) -> provider::ToolSet {
        let mut tools =
            provider::ToolSet::new(self.r.intent == "ask", self.r.scope.allows_deletion());
        tools.project_chat = self.trust.is_some();
        tools.guided = self.r.limits.help_level == guidance::Level::Guided;
        if let Some(plan) = &self.r.addons {
            plan.enable(&mut tools);
        }
        tools
    }

    fn direct(&mut self, req: &Request) -> Result<Box<chatgpt::ChatGpt>> {
        self.timed("account", |s, _| {
            let active = chatgpt::ChatGpt::open(
                req.account.as_deref().unwrap_or("default"),
                req.model.as_deref().unwrap_or(chatgpt::DEFAULT_MODEL),
                s.tools(),
                Some(&s.r.scope.root),
                s.clock,
            )?;
            active.confirm(s.r.registration.as_ref(), &s.r.scope.root, &s.r.task)?;
            Ok(Box::new(active))
        })
    }

    fn account(&mut self, req: &Request) -> Result<Codex> {
        self.timed("account", |s, _| {
            let bin = provider::find_cli(req.codex.as_deref(), Some(&s.r.scope.root))?;
            Codex::open(
                bin,
                req.model.clone(),
                s.tools(),
                s.clock,
                Some(&s.r.scope.root),
            )
        })
    }

    fn execute(
        &mut self,
        req: Request,
        seed: Option<String>,
        local: Option<Box<local::Client>>,
        materialized: Option<String>,
        focus: Option<Focus>,
    ) -> Result<()> {
        // This stage only selects the driver. An attached client still
        // gets no source before its response. Project chat rechecks the
        // seal after any account wait and before each opening operation
        // or model dispatch. No restore, patch or baseline can take this path.
        let deferred = self.trust.is_some()
            && self.r.host_commands.is_none()
            && self.r.sandbox.is_none()
            && matches!(req.intent, "ask" | "chat")
            && matches!(req.provider, Some(Route::Local | Route::ChatGpt))
            && (req.intent == "chat" || self.r.frozen.is_none());
        if (deferred || (self.attached_read() && self.r.frozen.is_none()))
            && req.patch.is_none()
            && seed.is_none()
            && materialized.is_none()
        {
            self.ready()?;
            self.permissions()?;
        } else {
            self.guard()?;
        }
        let mut external = materialized;
        if let Some(path) = req.patch.as_deref() {
            external = Some(self.timed("import", |s, m| {
                let patch = source::external(path, source::PATCH_CAP)?;
                if req.intent == "probe"
                    && patch != include_str!("../tests/fixtures/lanes/correct.patch")
                {
                    return Err(Problem::blocked(
                        "The guest probe requires the unmodified bundled fixture patch.",
                    ));
                }
                m.bytes_in = patch.len() as u64;
                let candidate = crate::edit::apply(&s.r.scope, &s.workspace.original, &patch)?;
                let id = s.r.scope.private_id(&candidate, &s.workspace.original)?;
                if req.expected_revision.as_ref().is_some_and(|v| *v != id) {
                    return Err(Problem::stale(
                        "Supplied patch differs from the reviewed revision.",
                    ));
                }
                Ok(patch)
            })?);
        }
        let mut prepared = None;
        let mut direct = None;
        // A normal chat may end with a cited answer. No guest code runs
        // until the agent actually requests its first private change.
        if self.r.frozen.is_some() && req.intent != "chat" {
            let first = self.check(true, |agent| {
                if agent.r.frozen.as_ref().is_some_and(|f| f.plan.vm()) {
                    if let Some(focus) = &focus
                        && seed.is_none()
                    {
                        focus.preflight(&agent.workspace)?;
                    }
                    // Do not boot a guest just to discover a missing subscription.
                    // A continuation or an external diff may finish without a model.
                    // An early local check cannot authorize dispatch after the guest.
                    if matches!(req.provider, Some(Route::Codex | Route::ChatGpt))
                        && seed.is_none()
                        && external.is_none()
                        && guest::supported_host()
                    {
                        agent.clock.admit()?;
                        if matches!(req.provider, Some(Route::ChatGpt)) {
                            direct = Some(agent.direct(&req)?);
                        } else {
                            prepared = Some(agent.account(&req)?);
                        }
                    }
                    agent.timed("isolation", |s, _| {
                        s.clock.admit()?;
                        s.engine = Some(guest::ready(s.clock)?);
                        Ok(())
                    })?;
                }
                Ok(())
            })?;
            if !first.failures.is_empty() {
                return Err(Problem::partial(
                    "The observed behavior did not reproduce the agreed baseline. No edit or model request was made.",
                ));
            }
        }
        if let Some(patch) = external {
            self.timed("external_diff", |s, _| s.workspace.import(&patch))?;
            if let Some(origin) = &self.r.parent
                && (origin.regrade.is_none() || origin.revision != self.workspace.revision)
            {
                return Err(Problem::recovery(
                    "Selected candidate changed before its check.",
                ));
            }
            if let Some(binding) = self.r.recipe.as_ref()
                && self.workspace.revision != binding.candidate
            {
                return Err(Problem::recovery(
                    "Import expansion differed from the approved candidate.",
                ));
            }
            self.seal()?;
            if let Some(binding) = self.r.recipe.as_ref() {
                binding.verify(&self.r, &self.workspace.original, &self.workspace.files)?;
            }
            if self.r.frozen.is_none() {
                return Err(Problem::partial(
                    "Patch checked for exact application only. No acceptance contract.",
                ));
            }
            let grade = self.candidate()?;
            if grade.failures.is_empty() {
                self.accept()?;
            }
            return Ok(());
        }
        if let Some(patch) = seed {
            // Install a private copy under this task's budget. A failure or
            // cancellation never changes the original receipt or patch.
            let origin = self
                .r
                .parent
                .clone()
                .ok_or_else(|| Problem::recovery("Missing parent binding."))?;
            self.timed("continue", |s, _| s.workspace.import(&patch))?;
            if self.workspace.revision != origin.revision {
                return Err(Problem::stale(
                    "The previous private revision could not be reconstructed.",
                ));
            }
            self.seal()?;
            if self.r.frozen.is_some() {
                let grade = self.candidate()?;
                // An expanded fork compared the original rows in validate_regrade.
                if origin.extension.is_none()
                    && let Some(expected) = &origin.prior_check
                    && !self.r.after.as_ref().is_some_and(|e| {
                        self.r
                            .frozen
                            .as_ref()
                            .unwrap()
                            .plan
                            .matches_prior(e, expected)
                    })
                {
                    return Err(Problem::blocked(
                        "The restored check disagrees with its prior observation. Investigate before retrying.",
                    ));
                }
                if grade.failures.is_empty() && (origin.branch.is_none() || self.r.explain_change) {
                    if origin.status == Status::Failed {
                        return Err(Problem::blocked(
                            "The same candidate now passes a check it previously failed. Investigate inconsistent evidence.",
                        ));
                    }
                    self.accept()?;
                    if !self.explaining() {
                        return Ok(());
                    }
                }
            }
            if self
                .r
                .limits
                .max_changes
                .is_some_and(|n| self.r.usage.edits >= n)
                && !self.explaining()
            {
                return Err(Problem::exhausted(
                    "The restored revision consumed the edit allowance.",
                ));
            }
        }
        let mut driver = match req
            .provider
            .ok_or_else(|| Problem::blocked("Select a decision source."))?
        {
            Route::Bedrock => Driver::Bedrock(Box::new(bedrock::Client::open(
                self.r.bedrock.as_ref().unwrap().clone(),
                &self.r.task,
                self.r.bedrock_pin.as_deref(),
                &req.aws,
            )?)),
            Route::Local => Driver::Local(
                local.ok_or_else(|| Problem::blocked("Missing local model profile."))?,
            ),
            Route::Session => Driver::Session(self.ui.session()?),
            Route::ChatGpt => {
                let client = if let Some(client) = direct {
                    client
                } else {
                    self.direct(&req)?
                };
                Driver::ChatGpt(client)
            }
            Route::Codex => {
                let client = if let Some(client) = prepared {
                    self.timed("account_recheck", |s, _| client.check_login(s.clock))?;
                    client
                } else {
                    self.account(&req)?
                };
                self.ui.progress(
                    "codex",
                    json!({"version":client.version,"account":"chatgpt"}),
                    &format!("{} · ChatGPT sign-in confirmed locally", client.version),
                )?;
                Driver::Codex(client)
            }
        };
        if self.private.is_some() {
            self.sandbox_opening(&req.goal, &driver)?;
        }
        if let Some(focus) = focus {
            // Baseline checks and any private restore have finished. Bind
            // the normal span to the actual current revision, with the same
            // progress key as a subsequent explicit inspection.
            self.guard()?;
            let value = self.timed("focus", |s, m| {
                let result = focus.inspect(&mut s.workspace)?;
                m.bytes_out = serde_json::to_vec(&result).unwrap().len() as u64;
                Ok(result)
            })?;
            self.note_observation("inspect", &value);
            self.deliver(&driver, "inspect", value, true)?;
        }
        if !req.focus_queries.is_empty() {
            // The user already made this search decision. It uses the same
            // snapshot, bounded projection and progress keys as inspect.
            self.guard()?;
            let (value, fresh) =
                self.timed("focus", |s, m| s.search_group(req.focus_queries, true, m))?;
            self.deliver(&driver, "inspect", value, fresh)?;
        }
        if let Some(selection) = self.r.follow.clone() {
            for range in selection.ranges {
                self.guard()?;
                let value = self.timed("follow", |s, m| {
                    let result = range.inspect(&mut s.workspace)?;
                    m.bytes_out = serde_json::to_vec(&result).unwrap().len() as u64;
                    Ok(result)
                })?;
                self.note_observation("inspect", &value);
                self.deliver(&driver, "inspect", value, true)?;
            }
        }
        if let Some(opening) = self.opening.take() {
            use crate::chat::Opening;
            self.guard()?;
            let value = match opening {
                Opening::GuidedMention(name) => self.mention("guided_mention", &name)?,
                Opening::Search(query) => {
                    let result = self.timed("learned_search", |s, m| {
                        let result = s.workspace.search("", &query, true)?;
                        m.bytes_out = serde_json::to_vec(&result).unwrap().len() as u64;
                        Ok(result)
                    })?;
                    self.note_search("", &query, &result);
                    Some(result)
                }
                Opening::Ranges(ranges) => {
                    let op = if ranges.len() == 1 {
                        "learned_read"
                    } else {
                        "learned_ranges"
                    };
                    let value = self.timed(op, |s, m| {
                        let result = match ranges.as_slice() {
                            [range] => {
                                s.workspace
                                    .inspect(&range.path, range.start, range.end, "")?
                            }
                            group => s.workspace.inspect_ranges(group)?,
                        };
                        m.bytes_out = serde_json::to_vec(&result).unwrap().len() as u64;
                        Ok(result)
                    })?;
                    self.note_observation("inspect", &value);
                    Some(value)
                }
            };
            if let Some(value) = value {
                self.deliver(&driver, "inspect", value, true)?;
            }
        }
        // Unlock and confirm above. Only an ordinary project conversation
        // accepts an unsent follow-up while the model is working.
        let _draft = self.trust.as_ref().and_then(|_| self.ui.draft_guard());
        self.agent_loop(&req.goal, &mut driver)
    }

    fn describe(&self, name: &str) -> Result<Value> {
        match name {
            "workspace" => {
                let mut view = if self.catalog.is_some() {
                    source::Catalog::page(&self.r.scope, &self.workspace.files, "", 0)?
                } else {
                    json!({"paths":self.r.scope.current_paths(&self.workspace.files)})
                };
                view["inventory"] = json!(&self.r.scope.inventory);
                view["revision"] = json!(self.r.revision);
                view["base"] = json!(self.workspace.alias());
                Ok(view)
            }
            "checks" => Ok(
                json!({"required":self.r.frozen.as_ref().map(|f|f.plan.describe()),
                "baseline":self.r.grade(true).ok(),"candidate":self.r.grade(false).ok()}),
            ),
            "addons" if self.tools().optional() => {
                Ok(self.addons.as_ref().expect("selected inventory").catalog())
            }
            "tools" if self.r.provider == "session" && self.ui.json => {
                Ok(provider::session_schema(self.tools()))
            }
            "tools" => Ok(provider::schema(self.tools())),
            name if self.r.provider != "session" && name.starts_with("skill-") => self
                .addons
                .as_ref()
                .and_then(|a| a.discover_skill(name))
                .ok_or_else(|| {
                    Problem::partial("Use a skill slot listed in the current selection.")
                }),
            _ => Err(Problem::partial(
                "Discover one of workspace, tools or checks.",
            )),
        }
    }
    fn explaining(&self) -> bool {
        self.r.explain_change && self.r.trace.first_valid_candidate_us.is_some()
    }
    fn context(&mut self, goal: &str) -> Result<provider::projection::Prompt> {
        self.timed("context", |s, m| {
            let prompt = s.project(goal)?;
            m.bytes_out = prompt.as_str().len() as u64;
            Ok(prompt)
        })
    }
    fn project(&mut self, goal: &str) -> Result<provider::projection::Prompt> {
        let files = match &self.catalog {
            Some(c) => c.initial(&self.r.scope, &self.workspace.files),
            None => self.r.scope.current_paths(&self.workspace.files),
        };
        let mut context = json!({
            "goal":goal,"mode":self.r.intent,"continued":self.r.parent.is_some(),"files":files,"omissions":self.r.scope.inventory.omitted,"base":self.workspace.alias(),
            "remaining_decisions":self.r.limits.max_model_calls.map(|n| n.saturating_sub(self.r.usage.decisions)),
            "remaining_edits":self.r.limits.max_changes.map(|n| n.saturating_sub(self.r.host_commands.unwrap_or(self.r.usage.edits))),
            "checks":self.describe("checks")?,
        });
        if let Some(catalog) = &self.catalog {
            context["catalog"] = catalog.summary(&self.r.scope);
        }
        if let Some(prior) = &self.conversation {
            context["conversation"] = prior.clone();
        }
        if self.r.intent == "chat" {
            context["instructions"] = json!(
                "Answer questions by inspecting and finishing with current citations. Only change code when the developer requests a change. Approved checks run automatically before the first change and after edits. A null remaining count means no task cap."
            );
        }
        if let Some(access) = &self.trust {
            let live = access.across_folders();
            let write = self.r.intent != "ask";
            context["permissions"] =
                json!({"live":live,"project_edits":write && !live,"host_commands":write && live});
            if let Some(private) = &self.private {
                let mut view = private.catalog(write);
                context["files"] = view["files"].take();
                context["omissions"] = view["omitted"].take();
                context["base"] = json!(private.base());
                context["project"] = json!(self.r.scope.root);
                context["permissions"]["sandboxed"] = json!(true);
                context["permissions"]["host_commands"] = json!(false);
                context["permissions"]["private_edits"] = json!(write);
                context["instructions"] = json!(if write {
                    "Sandboxed. Inspect original paths for current copies. Use folder/** with query to search code, folder for names. Change spans by exact old/new. Run sandbox with argv [python3 or node, script, ...] and cwd . or a relative folder (../lib, ../../lib) to preserve imports, or a copy folder. Only files inspected this turn enter the offline guest. No host commands. Cite current spans. Edits stay private. Changes and output are unverified."
                } else {
                    "Sandboxed. Inspect original paths to see current private copies. Use folder/** with query to search code, folder for names. Finish with current file citations. No edits or execution."
                });
            } else if live {
                context["project"] = json!(self.r.scope.root);
                context["instructions"] = json!(if write {
                    "Full access. Inspect any path. Use run host for commands or direct edits. No frozen files or automatic checks."
                } else {
                    "Only inspect live paths and finish. Commands and changes forbidden."
                });
            }
        }
        if let Some(addons) = &self.addons {
            addons.project(&mut context, Some(goal));
            if self.trust.is_some() && self.tools().code {
                context["addons"]["builtins"]["workspace"] = json!(
                    "return await tools.workspace({path_contains:'',offset:0}); Follow next until null. Search covers all selected files."
                );
            }
        }
        if self.r.scope.allows_deletion() {
            context["removal"] = json!(
                "Only a whole span marked deletable may be removed. Use span and delete=true. A fresh deleted=true handle cites the private absence."
            );
        }
        if self.r.explain_change {
            context["explain_change"] = json!(true);
            if self.explaining() {
                context["remaining_edits"] = json!(0);
                context["pending"] = json!(
                    "Patch retained. Explain the change, citing a current changed file with finish. Further edits are prohibited."
                );
            }
        }
        let prompt = self
            .recent
            .render(context, provider::policy(self.tools()), |view, free| {
                guidance::project(
                    &mut self.r,
                    &self.workspace,
                    self.prior_difficulty,
                    view,
                    free,
                )
            })
            .ok_or_else(|| {
                Problem::exhausted("The active observation cannot fit the model context.")
            })?;
        if prompt.as_str().len() > provider::PROMPT_BYTES {
            return Err(Problem::exhausted("Current model context exceeds 64 KiB."));
        }
        // Repeat full screening on every outgoing projection, including
        // fragments already inspected on a previous turn.
        source::safe_text(prompt.as_str())?;
        Ok(prompt)
    }

    fn request(&mut self, driver: &mut Driver, goal: &str) -> Result<String> {
        if matches!(driver, Driver::Session(_)) {
            // The prompt contains only the current revision, remaining
            // allowance and operation names. It grants no authority.
            self.clock.guard()?;
            self.r.authority()?;
            self.recheck_addons()?;
        } else if self.trust.is_some()
            && self.r.host_commands.is_none()
            && (self.r.sandbox.is_none() || matches!(driver, Driver::Local(_)))
            && matches!(driver, Driver::Local(_) | Driver::ChatGpt(_))
        {
            // Build from immutable captured bytes. Local authorization
            // exchanges no project data. Reopen all inputs in intent()
            // after that wait. For local private copies move the other
            // full comparison from here to the far side of the sync.
            self.ready()?;
            self.permissions()?;
        } else {
            self.guard()?;
        }
        let turn = self.r.usage.decisions + 1;
        let alias = self.active_base();
        match driver {
            Driver::Session(session) => {
                let mut msg = json!({"turn":turn,"base":alias,"revision":self.r.revision,
                    "decisions_left":self.r.limits.max_model_calls.map(|n| n.saturating_sub(self.r.usage.decisions)),"edits_left":self.r.limits.max_changes.map(|n| n.saturating_sub(self.r.usage.edits)),
                    "allowed":if self.r.intent=="ask"{vec!["inspect","discover","finish"]}else{vec!["inspect","discover","change","run","finish"]}});
                if self.explaining() {
                    msg["allowed"] = json!(["inspect", "discover", "run", "finish"]);
                    msg["edits_left"] = json!(0);
                    msg["pending"] = json!("explain_change");
                }
                if self.r.intent == "ask" && self.tools().optional() {
                    msg["allowed"] = json!(["inspect", "discover", "run", "finish"]);
                }
                if turn == 1
                    && let Some(addons) = &self.addons
                {
                    addons.project(&mut msg, None);
                    source::safe_text(&msg.to_string())?;
                }
                guidance::attach(&mut self.r, &mut msg, 512);
                self.ui.event(
                    "decision_required",
                    msg,
                    &format!("  Session    turn {turn} · {alias} · waiting for one JSON action"),
                )?;
                let action = self.timed("session", |s, m| session.decide(s.clock, m))?;
                self.r.usage.decisions = turn;
                Ok(action)
            }
            Driver::Local(client) => {
                let context = self.context(goal)?;
                let ready = self.timed("authorize", |s, _| {
                    client.prepare(context, s.tools(), s.clock)
                })?;
                self.ui.progress(
                    "decision",
                    json!({"turn":turn,"bytes":ready.bytes}),
                    &format!("{turn} · {} bytes to authenticated local peer", ready.bytes),
                )?;
                let effect = self.intent("local", ready.digest.clone())?;
                self.r.usage.decisions = turn;
                self.r.usage.local_requests += 1;
                let result = self.timed("local", |s, m| {
                    s.check_private_inputs()?;
                    client.guard()?;
                    ready.decide(s.clock, m, &mut s.r.usage)
                });
                self.settle(effect, &result)?;
                result
            }
            Driver::Bedrock(client) => {
                let context = self.context(goal)?;
                let ready = self.timed("authorize", |s, _| {
                    client.prepare(context, s.tools(), &s.r.scope.root)
                })?;
                self.ui.progress(
                    "decision",
                    json!({"turn":turn,"bytes":ready.body.len()}),
                    &format!("{turn} · {} bytes to AWS Bedrock", ready.body.len()),
                )?;
                let effect = self.intent("bedrock", ready.digest.clone())?;
                self.r.usage.decisions = turn;
                self.r.usage.api_key_calls += 1;
                let result = self.timed("bedrock", |s, m| {
                    if let Some(meter) = &s.meter {
                        meter.guard()?;
                    }
                    s.clock.guard()?;
                    ready.decide(s.clock, m, &mut s.r.usage)
                });
                self.settle(effect, &result)?;
                result
            }
            Driver::ChatGpt(client) => {
                self.ui.chatgpt_status = None;
                let collect_status = self.ui.inline() && self.ui.collect_chatgpt_status;
                let context = self.context(goal)?;
                let ready = self.timed("authorize", |s, _| {
                    let prefix = s.r.chatgpt.as_ref().is_some_and(|plan| plan.prefix_cache);
                    client.prepare(context, s.clock, prefix)
                })?;
                self.ui.progress(
                    "decision",
                    json!({"turn":turn,"bytes":ready.body.len()}),
                    &format!("{turn} · {} bytes to ChatGPT", ready.body.len()),
                )?;
                let effect = self.intent("chatgpt", ready.digest.clone())?;
                self.r.usage.decisions = turn;
                self.r.usage.chatgpt_requests += 1;
                let mut notice = None;
                let result = self.timed("chatgpt", |s, m| {
                    s.check_private_inputs()?;
                    ready.decide(s.clock, m, &mut s.r.usage, collect_status, |us| {
                        notice = Some(s.ui.receiving(turn, us));
                    })
                });
                self.settle(effect, &result)?;
                if let Some(sent) = notice
                    && let Err(problem) = sent.and_then(|_| self.ui.confirm_notice(self.clock))
                {
                    if result.is_ok() {
                        return Err(problem);
                    }
                    self.r.issue(problem);
                }
                let (action, status) = result?;
                self.ui.chatgpt_status = status;
                Ok(action)
            }
            Driver::Codex(codex) => {
                self.clock.admit_controller(true)?;
                let input = self.context(goal)?.into_string();
                self.ui.progress(
                    "decision",
                    json!({"turn":turn,"bytes":input.len()}),
                    &format!("{turn} · {} bytes to Codex", input.len()),
                )?;
                if turn > 1 {
                    codex.check_login(self.clock)?;
                }
                let effect = self.intent("codex", provider::action_digest(&input))?;
                self.r.usage.decisions = turn;
                self.r.usage.codex_invocations += 1;
                let result = self.timed("codex", |s, m| {
                    codex.decide(input, s.clock, m, &mut s.r.usage)
                });
                self.settle(effect, &result)?;
                result
            }
        }
    }

    fn note_observation(&mut self, op: &str, payload: &Value) -> bool {
        if self.r.host_commands.is_some() || self.r.sandbox.is_some() {
            return self.results.insert(hash_json(
                "bolt.live.observation/1",
                &(op, payload.get("revision").unwrap_or(payload)),
            ));
        }
        if op == "inspect"
            && let Some(rows) = payload["ranges"].as_array()
        {
            let mut fresh = false;
            let mut keys = Vec::with_capacity(rows.len());
            for row in rows {
                let (index, new) = self.r.remember(Lookup::span(&self.workspace, row));
                keys.push(index);
                fresh |= new;
            }
            self.last_lookup = Tracking::Ranges(keys);
            return fresh;
        }
        if op == "inspect" && payload.get("span").is_some() {
            let (index, new) = self.r.remember(Lookup::span(&self.workspace, payload));
            self.last_lookup = Tracking::Single(index);
            return new;
        }
        self.results.insert(hash_json(
            "bolt.observation/1",
            &(&self.r.revision, op, payload),
        ))
    }

    /// A frozen baseline is mandatory before any checked edit, including
    /// one proposed after several read-only turns. Propagate a failed baseline
    /// directly, outside the tool-repair loop, without installing any changes.
    fn chat_baseline(&mut self) -> Result<()> {
        if self.r.intent != "chat" || self.r.frozen.is_none() || self.r.before.is_some() {
            return Ok(());
        }
        let grade = self.check(true, |agent| {
            if agent.r.frozen.as_ref().is_some_and(|f| f.plan.vm()) {
                agent.timed("isolation", |s, _| {
                    s.clock.admit()?;
                    s.engine = Some(guest::ready(s.clock)?);
                    Ok(())
                })?;
            }
            Ok(())
        })?;
        if !grade.failures.is_empty() {
            return Err(Problem::partial(
                "The original behavior did not match the required baseline. No edit was made.",
            ));
        }
        self.guard()
    }

    fn mention(&mut self, event: &'static str, name: &str) -> Result<Option<Value>> {
        let result = self.timed(event, |s, m| {
            let Some(range) = guidance::mention::locate(&s.workspace.files, name) else {
                return Ok(None);
            };
            let result = s
                .workspace
                .inspect(&range.path, range.start, range.end, "")?;
            m.bytes_out = serde_json::to_vec(&result).unwrap().len() as u64;
            Ok(Some(result))
        })?;
        if let Some(read) = &result {
            self.note_observation("inspect", read);
        }
        Ok(result)
    }

    fn agent_loop(&mut self, goal: &str, driver: &mut Driver) -> Result<()> {
        while self
            .r
            .limits
            .max_model_calls
            .is_none_or(|n| self.r.usage.decisions < n)
        {
            if let Some(journal) = &self.log {
                journal.admit_decision(&self.r)?;
            }
            // No first-turn speculation and no extra decision. At most one
            // fresh read, never an extension of the no-progress allowance.
            if self.no_progress != 0
                && std::mem::take(&mut self.recover_mention)
                && !self.workspace.has_spans()
                && let Some(name) = guidance::mention::recovery(&self.r, goal)
            {
                self.guard()?;
                if let Some(result) = self.mention("recovery_mention", name)? {
                    self.deliver(driver, "inspect", result, true)?;
                }
            }
            let prior = self.r.usage.reported_turns;
            let action = match self.request(driver, goal) {
                Ok(raw) => Action::parse(&raw),
                Err(p) if p.status == Status::Partial && self.r.usage.reported_turns > prior => {
                    Err(p)
                }
                Err(p) => return Err(p),
            };
            // Reopen the full selection *after* the client wait. This guard
            // covers every action, including invalid requests and finish.
            self.guard()?;
            self.last_lookup = Tracking::None;
            let mut op = "decision";
            let result = match action {
                Ok(Action::Change {
                    finish: Some(_), ..
                }) if self.r.intent == "ask"
                    || self.r.host_commands.is_some()
                    || self.r.sandbox.is_some() =>
                {
                    return Err(Problem::blocked(
                        "A combined replacement requires Trusted project access.",
                    ));
                }
                Ok(Action::Change {
                    finish: Some(_), ..
                }) if !guidance::paired_finish(&self.r)
                    || self
                        .trust
                        .as_ref()
                        .is_none_or(|access| access.permissions != b'y')
                    || !matches!(self.workspace.only_span(), Some((id, true)) if self.workspace.single_line(id)) =>
                {
                    // Stop before a baseline, a write, or any other side
                    // effect. The current response must explicitly offer it.
                    Err(Problem::partial(
                        "Use change without finish. Only an offered single replacement can finish in the same decision.",
                    ))
                }
                Ok(action) => {
                    op = action.name();
                    if matches!(action, Action::Change { .. }) {
                        self.chat_baseline()?;
                    }
                    self.act(action)
                }
                Err(p) => Err(p),
            };
            let (payload, progress) = match result {
                Ok(None) => return Ok(()),
                Ok(Some(observation)) => {
                    self.mistakes = 0;
                    let new = match &observation {
                        Observation::Data(v) => self.note_observation(op, v),
                        Observation::Search { fresh, .. } => *fresh,
                        // Exact handles already bind bytes, file and revision.
                        // Reordering or regrouping old handles is not progress.
                        Observation::Files(group) => group.fresh,
                    };
                    if !new && op == "inspect" {
                        self.r.usage.repeated_reads += 1;
                        guidance::remember(&mut self.r, Reason::RepeatedLookup);
                    } else if !new && op == "run" {
                        guidance::remember(&mut self.r, Reason::UnchangedCheck);
                    }
                    let repeated_failure = if op == "change"
                        && let Observation::Data(ref data) = observation
                    {
                        let check = &data["check"];
                        if check["failures"].as_array().is_some_and(|a| !a.is_empty()) {
                            // Neither the revision ID nor the aggregate digest
                            // describes the behavior the next turn can see.
                            let key = hash_json(
                                "bolt.failed-witness/1",
                                &(
                                    &check["contract"],
                                    &check["failures"],
                                    &check["example"],
                                    &check["skips"],
                                ),
                            );
                            let same = self.failed_witness.as_ref() == Some(&key);
                            self.failed_witness = Some(key);
                            same
                        } else {
                            self.failed_witness = None;
                            false
                        }
                    } else {
                        false
                    };
                    if repeated_failure {
                        guidance::remember(&mut self.r, Reason::RepeatedFailure);
                    }
                    (observation, new && !repeated_failure)
                }
                Err(p)
                    if matches!(p.status, Status::Partial | Status::Stale)
                        && self.r.pending.is_none() =>
                {
                    self.guard()?;
                    self.r.usage.invalid_actions += 1;
                    self.mistakes += 1;
                    guidance::remember(
                        &mut self.r,
                        if op == "change" {
                            Reason::EditConflict
                        } else {
                            Reason::InvalidRequest
                        },
                    );
                    let hint = if op == "change" {
                        "Use a fresh handle and a unique exact preimage, or inspect a narrower span."
                    } else {
                        "Send one complete action. Discover tools to see the schema."
                    };
                    (
                        Observation::Data(
                            json!({"rejected":p.reason,"hint":hint,"base":self.active_base(),"fresh":std::mem::take(&mut self.conflict)}),
                        ),
                        false,
                    )
                }
                Err(p) => return Err(p),
            };
            self.no_progress = if progress { 0 } else { self.no_progress + 1 };
            self.r.authority()?;
            match payload {
                Observation::Files(group) => self.timed("render", |s, _| {
                    s.ui.read_group(&s.workspace.alias(), &group, s.clock)
                })?,
                Observation::Data(value) | Observation::Search { value, .. } => {
                    self.deliver(driver, op, value, progress)?
                }
            }
            if self.no_progress >= 2 || self.mistakes >= 2 {
                return Err(Problem::partial(
                    "Two decisions produced no new information. Stopped without another provider call.",
                ));
            }
        }
        Err(Problem::exhausted(
            "The decision limit was reached. Review the last private result.",
        ))
    }

    // An attached client owns its history. Keep its edit handles and
    // progress digests here, without retaining another copy of source.
    fn deliver(&mut self, driver: &Driver, op: &str, payload: Value, progress: bool) -> Result<()> {
        self.r.authority()?;
        self.recheck_addons()?;
        let session = matches!(driver, Driver::Session(_));
        let text = if self.ui.json {
            String::new()
        } else if session {
            format!("  {op:<10} {payload}")
        } else if self.ui.inline() {
            self.ui.activity(op, &payload)
        } else if let Some(reason) = payload.get("rejected") {
            format!("  {op:<10} {reason}")
        } else {
            format!(
                "  {op:<10} {} {}",
                payload["path"].as_str().unwrap_or(""),
                payload["span"].as_str().unwrap_or("")
            )
        };
        let mut observation = json!({"op":op,"base":self.active_base()});
        observation["result"] = payload;
        if session {
            self.ui.event("observation", observation, &text)?;
        } else {
            let bytes = self
                .recent
                .push_result(
                    std::mem::take(&mut self.last_lookup),
                    &observation,
                    !progress
                        && op == "inspect"
                        && self.r.host_commands.is_none()
                        && self.r.sandbox.is_none(),
                )
                .ok_or_else(|| {
                    Problem::exhausted(
                        "The active observation exceeds the 54 KiB context allowance.",
                    )
                })?;
            let display =
                json!({"op":op,"base":self.active_base(),"progress":progress,"bytes":bytes});
            self.ui.event("observation", display, &text)?;
        }
        Ok(())
    }

    // Strict provider schemas use the ordinary single-query shape.
    // Attached clients must explicitly request the exact line.
    fn include_citation(
        &self,
        start: usize,
        end: usize,
        query: &str,
        requested: bool,
    ) -> Result<bool> {
        if requested && (query.is_empty() || start != 0 || end != 0) {
            return Err(Problem::blocked(
                "include_line needs a literal query and start = end = 0.",
            ));
        }
        Ok(requested || self.r.provider != "session" && !query.is_empty())
    }

    fn attached_read(&self) -> bool {
        self.r.intent == "ask" && self.ui.json && self.r.provider == "session"
    }

    // A new negative answer counts for its own literal and path. The same
    // answer in a different group or order is still the same observation.
    fn note_search(&mut self, path: &str, query: &str, result: &Value) -> bool {
        let (index, new) = self
            .r
            .remember(Lookup::literal(&self.workspace, path, query, result));
        self.last_lookup = Tracking::Single(index);
        let new_citation = result
            .get("citation")
            .is_some_and(|c| self.r.remember(Lookup::span(&self.workspace, c)).1);
        new || new_citation
    }

    fn search_group(
        &mut self,
        queries: Vec<String>,
        include_line: bool,
        m: &mut Metrics,
    ) -> Result<(Value, bool)> {
        // One validated snapshot and one request. Keep the proven
        // single-literal semantics, including overlap and hit limits.
        let mut fresh = false;
        let mut results = Vec::with_capacity(queries.len());
        for query in queries {
            self.clock.guard()?;
            let mut found = self.workspace.search("", &query, include_line)?;
            if self.r.provider != "session" {
                provider::projection::bound_search(&mut found);
            }
            fresh |= self.note_search("", &query, &found);
            found["query"] = Value::String(query);
            results.push(found);
        }
        let mut value = json!({});
        value["results"] = Value::Array(results);
        m.bytes_out = serde_json::to_vec(&value).unwrap().len() as u64;
        Ok((value, fresh))
    }

    fn invoke_addon(&mut self, mode: &str, input: &str) -> Result<Value> {
        let selected = self
            .addons
            .clone()
            .ok_or_else(|| Problem::blocked("No optional tool was selected."))?;
        let kind = match mode {
            "code" => "code",
            "extension" => "extension",
            "mcp" => "mcp",
            _ => return Err(Problem::blocked("Unknown optional tool.")),
        };
        self.timed(kind, |s, m| {
            m.bytes_in = input.len() as u64;
            let result = selected.invoke(mode, input, &json!({}), |call| {
                s.guard()?;
                let (name, args) = match call {
                    crate::addons::Call::Searches(queries) => {
                        return crate::addons::searches(
                            &mut s.workspace,
                            s.clock,
                            queries,
                            |item| {
                                s.r.remember(item);
                            },
                        );
                    }
                    crate::addons::Call::Single(name, args) => (name, args),
                };
                if name == "mcp" {
                    let call = selected.mcp_call(&args)?;
                    let request = selected
                        .plan
                        .mcp_request(&s.r.task, &s.r.revision)
                        .ok_or_else(|| {
                            Problem::blocked("MCP call requires an explicit profile.")
                        })?;
                    let effect = s.intent("mcp", request)?;
                    s.r.usage.mcp_requests = 1;
                    m.effect_id = Some(effect.clone());
                    let outcome = call.run(s.clock, || s.recheck());
                    s.settle(effect, &outcome)?;
                    s.guard()?;
                    return outcome;
                }
                let r = &s.r;
                let (value, lookup) = crate::addons::builtin(&mut s.workspace, name, args, || {
                    Ok(
                        json!({"required":r.frozen.as_ref().map(|f|f.plan.describe()),
                    "baseline":r.grade(true).ok(),"candidate":r.grade(false).ok()}),
                    )
                })?;
                if let Some(item) = lookup {
                    s.r.remember(item);
                }
                Ok(value)
            })?;
            s.guard()?;
            m.bytes_out = serde_json::to_vec(&result).unwrap().len() as u64;
            Ok(result)
        })
    }

    fn live_action(&mut self, action: Action) -> Result<Option<Observation>> {
        crate::host::allowed(self.clock)?;
        let access = self
            .trust
            .as_ref()
            .filter(|a| a.permissions == b'f' && a.trusted())
            .ok_or_else(|| Problem::blocked("Full access is required."))?;
        access.check_task(&self.r, self.clock)?;
        match action {
            Action::Inspect(Inspection::Range {
                path,
                start,
                end,
                query,
                ..
            }) => self.timed("inspect", |s, m| {
                let view = s
                    .reads
                    .inspect(&s.r.scope.root, &path, start, end, &query)?;
                m.bytes_out = serde_json::to_vec(&view).unwrap().len() as u64;
                Ok(Some(Observation::Data(view)))
            }),
            Action::Run(provider::Invocation::Command { name, cwd, argv })
                if self.r.intent == "chat" && name == "host" =>
            {
                let count = self.r.host_commands.unwrap();
                if self.r.limits.max_changes.is_some_and(|n| count >= n) {
                    return Err(Problem::exhausted(
                        "Each host command reserves one change. Change limit reached.",
                    ));
                }
                let request = hash_json("bolt.host.argv/1", &(&self.r.scope.root, &cwd, &argv));
                let command = crate::ui::printable(&argv[0]);
                self.ui.event(
                    "host_command",
                    json!({"request":request}),
                    &format!(
                        "  •  Run  {}  ·  {}",
                        command,
                        crate::ui::printable(if cwd.is_empty() { "project" } else { &cwd })
                    ),
                )?;
                let effect = self.intent("host", request)?;
                self.r.host_commands = Some(count + 1);
                self.reads.invalidate();
                let result = self.timed("host", |s, m| {
                    crate::host::run(&s.r.scope.root, &cwd, &argv, s.clock, m, || s.recheck())
                });
                self.settle(effect, &result)?;
                result.map(Observation::Data).map(Some)
            }
            Action::Finish { answer, refs } => {
                if answer.trim().is_empty() {
                    return Err(Problem::partial("Provide a conclusion."));
                }
                let ran = self.r.host_commands != Some(0);
                if !ran && refs.is_empty() {
                    return Err(Problem::partial("Cite a live inspected span."));
                }
                self.r.refs = self.reads.cite(&refs)?;
                self.r.answer = answer;
                if ran {
                    self.r.issue(Problem::partial("Host commands ran directly. Changes and checks were not independently verified."));
                } else {
                    self.r.status = Status::Answered;
                }
                Ok(None)
            }
            Action::Discover { name } if name == "workspace" => Ok(Some(Observation::Data(
                json!({"project":self.r.scope.root,"live":true}),
            ))),
            _ => Err(Problem::blocked(
                "This request permits only the listed live operations.",
            )),
        }
    }

    fn finish_unchecked(&mut self) {
        self.finished_unchecked = true;
        self.r.issue(Problem::partial(
            "No test or verification contract was selected.",
        ));
    }

    fn act(&mut self, action: Action) -> Result<Option<Observation>> {
        if self.private.is_some() {
            return self.sandbox_action(action);
        }
        if self.r.host_commands.is_some() {
            return self.live_action(action);
        }

        let readonly = self.r.intent == "ask";
        let op = action.name();
        match action {
            Action::Inspect(Inspection::Catalog {
                path_contains,
                offset,
            }) => self.timed(op, |s, m| {
                if s.trust.is_none() {
                    return Err(Problem::blocked(
                        "Path pages are only available in project chat.",
                    ));
                }
                let mut page =
                    source::Catalog::page(&s.r.scope, &s.workspace.files, &path_contains, offset)?;
                page["base"] = json!(s.workspace.alias());
                m.bytes_out = serde_json::to_vec(&page).unwrap().len() as u64;
                Ok(Some(Observation::Data(page)))
            }),
            Action::Inspect(Inspection::Handle { handle }) => {
                self.timed(op, |s, m| match s.workspace.recall(&handle)? {
                    Recalled::Window(value) => {
                        m.bytes_out = serde_json::to_vec(&value).unwrap().len() as u64;
                        Ok(Some(Observation::Data(value)))
                    }
                    Recalled::File(file) => {
                        if !s.attached_read() {
                            return Err(Problem::blocked(
                                "Whole-file reads require an attached JSON ask.",
                            ));
                        }
                        s.ui.read_budget()(&file.text)?;
                        let bytes = file.text.len();
                        m.bytes_out = bytes as u64;
                        Ok(Some(Observation::Files(ReadGroup {
                            files: vec![file],
                            bytes,
                            fresh: false,
                        })))
                    }
                })
            }
            Action::Inspect(Inspection::Ranges { ranges }) => self.timed(op, |s, m| {
                let value = s.workspace.inspect_ranges(&ranges)?;
                m.bytes_out = serde_json::to_vec(&value).unwrap().len() as u64;
                Ok(Some(Observation::Data(value)))
            }),
            Action::Inspect(Inspection::Files { files }) => self.timed(op, |s, m| {
                if !s.attached_read() {
                    return Err(Problem::blocked(
                        "Whole-file reads require an attached JSON ask.",
                    ));
                }
                let group = s.workspace.read_group(files, s.ui.read_budget())?;
                for file in &group.files {
                    s.r.remember(Lookup::whole(&s.workspace, &file.path));
                }
                m.bytes_out = group.bytes as u64;
                Ok(Some(Observation::Files(group)))
            }),
            Action::Inspect(Inspection::Literals {
                queries,
                include_line,
            }) => self.timed(op, |s, m| {
                let (value, fresh) = s.search_group(queries, include_line, m)?;
                Ok(Some(Observation::Search { value, fresh }))
            }),
            Action::Inspect(Inspection::Range {
                path,
                start,
                end,
                query,
                include_line,
            }) => self.timed(op, |s, m| {
                let attached = s.attached_read();
                let value = if s.include_citation(start, end, &query, include_line)? {
                    s.workspace.search(&path, &query, true)?
                } else {
                    s.workspace
                        .inspect_window(&path, start, end, &query, attached)?
                };
                m.bytes_out = serde_json::to_vec(&value).unwrap().len() as u64;
                Ok(Some(if query.is_empty() {
                    Observation::Data(value)
                } else {
                    let fresh = s.note_search(&path, &query, &value);
                    Observation::Search { value, fresh }
                }))
            }),
            Action::Discover { name } => self.timed(op, |s, _| {
                s.describe(&name).map(Observation::Data).map(Some)
            }),
            Action::Run(provider::Invocation::Selected { name, input }) => self
                .invoke_addon(&name, &input)
                .map(Observation::Data)
                .map(Some),
            Action::Run(_) | Action::Change { .. } if readonly => Err(Problem::blocked(
                "A read-only investigation cannot change or execute code.",
            )),
            Action::Run(provider::Invocation::Command { .. }) => {
                Err(Problem::blocked("Host commands require Full access."))
            }
            Action::Run(provider::Invocation::Required { name }) => {
                if name != REQUIRED {
                    return Err(Problem::blocked(
                        "Only the frozen required check is authorized. No arbitrary commands.",
                    ));
                }
                let grade = self.r.grade(self.r.patch.is_empty())?;
                Ok(Some(Observation::Data(
                    json!({"check":grade,"source":"current task observation","new_guest":false}),
                )))
            }
            Action::Change { .. } if self.explaining() => Err(Problem::blocked(
                "The first eligible patch is retained. Explain it with current references. Use a separate fork to explore a different fix.",
            )),
            Action::Change {
                base,
                edits,
                finish,
            } => {
                if self
                    .r
                    .limits
                    .max_changes
                    .is_some_and(|n| self.r.usage.edits >= n)
                {
                    return Err(Problem::exhausted("Edit allowance exhausted."));
                }
                let mut value = self.timed(op, |s, m| {
                    let result = match s.workspace.change(&base, &edits) {
                        Ok(result) => result,
                        Err(p) => {
                            if matches!(p.status, Status::Partial | Status::Stale) {
                                s.conflict = s.workspace.refresh_edited(&edits);
                            }
                            return Err(p);
                        }
                    };
                    m.bytes_out = s.workspace.patch.len() as u64;
                    Ok(result)
                })?;
                self.seal()?;
                if self.r.frozen.is_some() {
                    match self.candidate() {
                        Ok(grade) if grade.failures.is_empty() => {
                            self.accept()?;
                            if !self.explaining() {
                                return Ok(None);
                            }
                            value["check"] = json!(grade);
                            value["pending"] = json!("explain_change");
                        }
                        Ok(grade) => value["check"] = json!(grade),
                        Err(p) if p.status == Status::Partial => {
                            value["incomplete"] = json!(p.reason)
                        }
                        Err(p) => return Err(p),
                    }
                    if Some(self.r.usage.edits) == self.r.limits.max_changes && !self.explaining() {
                        return Err(Problem::exhausted(
                            "Last edit failed the required check. No more edits allowed.",
                        ));
                    }
                } else if let Some(report) = finish {
                    // The exact span has been installed on the private
                    // revision, synced and rechecked. The ordinary delivery
                    // gate below still owns publication and its verdict.
                    self.guard()?;
                    return self.timed("finish_change", |s, _| {
                        s.r.answer = report;
                        s.finish_unchecked();
                        Ok(None)
                    });
                } else {
                    value["verification"] =
                        json!("No contract. Inspect the private result and finish with a summary.");
                }
                self.guard()?;
                value["fresh"] = json!(self.workspace.refresh_edited(&edits));
                Ok(Some(Observation::Data(value)))
            }
            Action::Finish { answer, refs } => {
                if answer.trim().is_empty() {
                    return Err(Problem::partial("Provide a brief conclusion."));
                }
                let refs = refs
                    .iter()
                    .map(|r| self.workspace.reference(r))
                    .collect::<Result<Vec<_>>>()?;
                let answer_only = readonly
                    || (self.r.intent == "chat"
                        && self.r.usage.edits == 0
                        && !self
                            .r
                            .trace
                            .spans
                            .iter()
                            .any(|span| span.operation == "change")
                        && self.r.usage.checks == 0
                        && self.r.patch.is_empty()
                        && self.r.revision == self.r.scope.revision);
                if answer_only && refs.is_empty() {
                    return Err(Problem::partial("Cite a current inspected span in refs."));
                }
                if self.explaining()
                    && !crate::edit::cites_change(
                        &refs,
                        &self.workspace.original,
                        &self.workspace.files,
                    )
                {
                    return Err(Problem::partial(
                        "Cite a current inspected span from a changed file to explain the retained patch.",
                    ));
                }
                self.r.answer = answer;
                self.r.refs = refs;
                if answer_only {
                    self.r.status = Status::Answered;
                } else if self.explaining() {
                    self.accept()?;
                } else if self.r.frozen.is_none() && !self.r.patch.is_empty() {
                    self.finish_unchecked();
                } else {
                    self.r.issue(Problem::partial(
                        "The model stopped without a complete accepted contract.",
                    ));
                }
                Ok(None)
            }
        }
    }
}
