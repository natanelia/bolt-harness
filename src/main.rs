//! NymCode. The selected model proposes actions. The harness owns state, effects and acceptance.
mod addons;
mod agent;
mod chat;
mod console;
mod contract;
mod edit;
mod guest;
mod guidance;
mod host;
mod mcp;
mod obligation;
mod policy;
mod provider;
mod recipe;
mod runtime;
mod sandbox;
mod sink;
mod source;
mod store;
mod ui;
mod wire;

use agent::Request;
use clap::{Args, Parser, Subcommand, error::ErrorKind};
use nymcode_core::problem;
use problem::{Problem, Result, Status};
use provider::{Route, chatgpt};
use runtime::{Clock, Limits};
use serde_json::json;
use std::{
    path::PathBuf,
    process::ExitCode,
    sync::{Arc, atomic::AtomicBool},
};
use store::Judgment;
use ui::Ui;

#[derive(Parser)]
#[command(
    name = "nymcode",
    version,
    about = "NymCode · coding agent with ChatGPT and Amazon Bedrock",
    long_about = "Open nymcode in a project and describe a task. Sign in with /login or choose a local model. Use /permissions to select Read only, Trusted, Sandboxed or Full access. Trusted can save changes to the project. Sandboxed works across folders on private copies. Full access runs commands directly on your computer. Scripted tasks use explicit file grants and private patches.",
    after_help = "Examples\n  nymcode chat --context src\n  nymcode login\n  nymcode login status\n  nymcode models\n  nymcode ask \"Where is rounding done?\" --file src/pricing.py\n  nymcode fix \"Handle empty carts\" --file src/pricing.py --contract ../cases.json\n  nymcode run \"Correct rounding\" --provider session --file src/pricing.py --json\n  nymcode tasks\n  nymcode review TASK_ID\n  nymcode export TASK_ID --out /absolute/path/review-copy\n  nymcode logout"
)]
struct Cli {
    #[command(subcommand)]
    command: Command,
    #[command(flatten)]
    options: Options,
}

const DEFAULT_TIMEOUT: u64 = 600;
const DEFAULT_MEMORY_MIB: u64 = 1024;
const DEFAULT_DECISIONS: u8 = 12;
const DEFAULT_EDITS: u8 = 4;

#[derive(Args)]
#[cfg_attr(test, derive(PartialEq))]
struct Options {
    /// Emit versioned JSON Lines. An absent terminal record means unknown.
    #[arg(long, global = true)]
    json: bool,
    /// Use plain scrollback without color.
    #[arg(long = "print", short = 'p', global = true)]
    plain: bool,
    /// Keep managed restrictions. Exclude implicit model accounts and external CLI discovery.
    #[arg(long, global = true)]
    bare: bool,
    /// Skip the journal for files, read, search, witness, code, skills or a stateless ask --provider session.
    #[arg(long, global = true)]
    no_history: bool,
    /// Experimental. Restart one stopped read-only launcher within each same-runtime test group.
    #[arg(long, global = true)]
    group_launcher: bool,
    /// Experimental. Keep one stopped read-only launcher across private revisions of this task.
    #[arg(long, global = true, conflicts_with = "group_launcher")]
    task_launcher: bool,
    /// Stop checking a rejected candidate after the first complete failing test file. Requires --regression.
    #[arg(long, global = true)]
    fail_fast: bool,
    /// Experimental. Enable fail-fast and try the last failed regression first on the next edit.
    #[arg(long, global = true)]
    retry_first: bool,
    /// Optional assistance after a rejected or repeated action. Auto starts minimal.
    #[arg(long, global = true, value_enum, default_value = "auto")]
    help_level: guidance::Level,
    /// Private directory outside the selected project.
    #[arg(long, global = true, value_name = "DIR")]
    state: Option<PathBuf>,
    /// Task seconds, including model waits and checks. Unset in chat, otherwise 600.
    #[arg(long,global=true,value_parser=clap::value_parser!(u64).range(0..=3600))]
    timeout: Option<u64>,
    /// Workload admission budget. The VM has separate hard limits.
    #[arg(long,global=true,default_value_t=DEFAULT_MEMORY_MIB,value_parser=clap::value_parser!(u64).range(0..=1048576))]
    memory_mib: u64,
    /// Share admission capacity across participating agent tasks in this state directory.
    #[arg(long,global=true,value_parser=clap::value_parser!(u64).range(1..=1048576))]
    pool_mib: Option<u64>,
    /// Model decision limit. Unset in chat, otherwise 12. Calls may use subscription quota.
    #[arg(long,global=true,value_parser=clap::value_parser!(u8).range(1..=32))]
    max_decisions: Option<u8>,
    /// Limit private changes, including failed candidates. Unset in chat, otherwise 4.
    #[arg(long,global=true,value_parser=clap::value_parser!(u8).range(1..=8))]
    max_edits: Option<u8>,
}

#[derive(Args, Clone)]
#[cfg_attr(test, derive(PartialEq))]
struct Selection {
    /// Project root. Relative file paths are resolved beneath it.
    #[arg(long, default_value = ".")]
    base: PathBuf,
    #[command(flatten)]
    grant: source::Approval,
    #[command(flatten)]
    pins: source::scan::Pins,
    /// User-selected JSON acceptance examples. Omit for an explicitly unverified patch.
    #[arg(long, value_name = "FILE")]
    contract: Option<PathBuf>,
    /// Complete the one missing after value reviewed with nymcode witness. Shell arguments are visible to the host.
    #[arg(long, requires = "contract", value_name = "ID=JSON")]
    expect: Option<String>,
    /// Existing unittest or node:test file beneath --base. One assertion must fail initially.
    #[arg(long, value_name = "PATH", conflicts_with = "contract")]
    test: Option<String>,
    /// Additional frozen test file that must pass on both revisions. Up to three, each in a fresh guest.
    #[arg(long = "regression", value_name = "PATH", requires = "test")]
    regressions: Vec<String>,
    /// Start fix or run from a previous private proposal. Reconfirm scope and checks.
    #[arg(long, value_name = "TASK_ID")]
    from: Option<String>,
    /// Start a new goal on a retained patch. Preserve the original checks or append cases.
    #[arg(long, conflicts_with = "from", value_name = "TASK_ID")]
    fork: Option<String>,
    /// Exact candidate ID from nymcode revisions, or a task-local rN.
    #[arg(long, requires = "fork", value_name = "REVISION")]
    at: Option<String>,
}

#[derive(Args)]
struct Task {
    /// The coding request in natural language.
    #[arg(value_name = "GOAL")]
    goal: String,
    #[command(flatten)]
    setup: Setup,
}
#[derive(Args, Clone)]
#[cfg_attr(test, derive(PartialEq))]
struct Setup {
    #[command(flatten)]
    addons: addons::Options,
    /// Append under an existing private session ID. In chat, "new" creates one.
    #[arg(long, value_name = "ID")]
    session: Option<String>,
    /// Retain the first passing patch and require a cited explanation before delivery.
    #[arg(long)]
    explain_change: bool,
    /// Open 1–8 approved paths (first 100 lines each) or exact PATH:LINE or PATH:START-END ranges. Separate with commas. Up to 12 KiB total.
    #[arg(long, value_name = "PATH_OR_RANGES")]
    focus: Option<String>,
    /// Search approved files before the first decision. Repeat for up to four exact literals.
    #[arg(long = "focus-query", value_name = "TEXT", conflicts_with_all = ["focus", "follow"])]
    focus_queries: Vec<String>,
    /// Reopen cited lines from an answered investigation under this task's explicit grant.
    #[arg(long, conflicts_with_all = ["focus","from","fork"], value_name = "TASK_ID")]
    follow: Option<String>,
    #[command(flatten)]
    scope: Selection,
    /// ChatGPT connects directly. Bedrock supports AWS profiles and API keys. Session reads actions on stdin. Codex selects the optional CLI adapter.
    #[arg(long, value_enum, default_value = "chatgpt")]
    provider: Route,
    /// Local ChatGPT profile. The default name is default.
    #[arg(long)]
    account: Option<String>,
    /// Choose a trusted executable only with --provider codex.
    #[arg(long, value_name = "ABSOLUTE_PATH")]
    codex: Option<PathBuf>,
    /// Permit AWS charges for this task without a dollar cap. Required only for Bedrock.
    #[arg(long)]
    allow_metered: bool,
    /// External AWS rate sheet and shared local estimate limit. Does not cap the provider bill.
    #[arg(long, requires = "allow_metered", value_name = "FILE")]
    bedrock_budget: Option<PathBuf>,
    /// Request a default-TTL Bedrock cache checkpoint after tools and static instructions. Requires v2 cache prices.
    #[arg(long, requires = "bedrock_budget")]
    bedrock_cache: bool,
    /// External profile for an already running authenticated local model peer.
    #[arg(long, value_name = "FILE")]
    local_profile: Option<PathBuf>,
    /// Use this AWS profile for Bedrock. Reads the shared AWS files outside the project.
    #[arg(long, value_name = "NAME")]
    aws_profile: Option<String>,
    #[arg(skip)]
    aws: provider::bedrock::Auth,
    /// AWS commercial region. Defaults to the selected AWS profile's region.
    #[arg(long)]
    region: Option<String>,
    /// Choose a model in chat. Batch Bedrock requests require an explicit ID. For ChatGPT, use nymcode models for choices. Default gpt-6.2-sol.
    #[arg(long, value_name = "MODEL_ID")]
    model: Option<String>,
}
impl Task {
    fn request(self, intent: &'static str) -> Request {
        self.setup.request(intent, self.goal)
    }
}
impl Options {
    /// Preserve explicit values (including those equal to the batch defaults).
    /// Policy can narrow each dimension after the command has been selected.
    fn task_limits(&self, chat: bool) -> Limits {
        let mut limits = Limits::new(DEFAULT_TIMEOUT, self.memory_mib);
        limits.seconds = self.timeout.or((!chat).then_some(DEFAULT_TIMEOUT));
        limits.max_model_calls = self
            .max_decisions
            .or((!chat).then_some(DEFAULT_DECISIONS))
            .map(u32::from);
        let edits = self.max_edits.or((!chat).then_some(DEFAULT_EDITS));
        limits.max_changes = edits.map(u32::from);
        limits.max_guest_runs = edits.map(|n| n + 1);
        limits
    }
}

impl Cli {
    /// The terminal launcher takes no user options. Keep policy checks,
    /// account discovery, limits, and cancellation on the normal run_cli path.
    fn terminal() -> Self {
        Self {
            command: Command::Chat(Setup::empty(Selection::default(), Route::ChatGpt)),
            options: Options {
                json: false,
                plain: false,
                bare: false,
                no_history: false,
                group_launcher: false,
                task_launcher: false,
                fail_fast: false,
                retry_first: false,
                help_level: guidance::Level::Auto,
                state: None,
                timeout: None,
                memory_mib: DEFAULT_MEMORY_MIB,
                pool_mib: None,
                max_decisions: None,
                max_edits: None,
            },
        }
    }
}

impl Default for Selection {
    fn default() -> Self {
        Self {
            base: ".".into(),
            grant: source::Approval::default(),
            pins: source::scan::Pins::default(),
            contract: None,
            expect: None,
            test: None,
            regressions: Vec::new(),
            from: None,
            fork: None,
            at: None,
        }
    }
}

impl Setup {
    fn empty(scope: Selection, provider: Route) -> Self {
        Self {
            scope,
            provider,
            session: None,
            focus: None,
            focus_queries: Vec::new(),
            follow: None,
            explain_change: false,
            codex: None,
            account: None,
            region: None,
            aws_profile: None,
            aws: Default::default(),
            allow_metered: false,
            bedrock_budget: None,
            bedrock_cache: false,
            local_profile: None,
            addons: Default::default(),
            model: None,
        }
    }

    fn request(self, intent: &'static str, goal: String) -> Request {
        Request {
            session: self.session,
            intent,
            goal,
            explain_change: self.explain_change,
            budget: self.bedrock_budget,
            bedrock_cache: self.bedrock_cache,
            local_profile: self.local_profile,
            addons: self.addons,
            focus: self.focus,
            focus_queries: self.focus_queries,
            follow: self.follow,
            base: self.scope.base,
            grant: self.scope.grant,
            pins: self.scope.pins,
            contract: self.scope.contract,
            expect: self.scope.expect,
            test: self.scope.test,
            regressions: self.scope.regressions,
            from: self.scope.from,
            fork: self.scope.fork,
            at: self.scope.at,
            provider: Some(self.provider),
            codex: self.codex,
            account: self.account,
            model: self.model,
            region: self.region,
            aws: self
                .aws_profile
                .map(provider::bedrock::Auth::Profile)
                .unwrap_or(self.aws),
            expected_revision: None,
            patch: None,
            candidate: None,
            recipe: None,
        }
    }
}

// Construct the selected command's options on demand. Help and aliases
// live on the variants, so the top-level catalog stays available.
#[derive(Subcommand)]
#[command(defer = true)]
enum Command {
    /// Inspect one private planning budget and any outstanding reservation.
    Budget { id: String },
    /// List matching source paths without reading their file contents.
    Files(source::scan::FileList),
    /// Search up to eight literals over a named source tree or file, without a model.
    Search(source::scan::Search),
    /// Read a bounded UTF-8 page from an approved file without creating a task.
    Read(source::scan::ReadPage),
    /// Inspect one missing expectation locally without project execution or inference.
    Witness {
        #[arg(long, default_value = ".")]
        base: PathBuf,
        #[arg(long, value_name = "FILE")]
        contract: PathBuf,
    },
    /// Run a named extension or a read-only Code Mode program. No shell or provider.
    Code(addons::Code),
    /// Preview explicitly selected skills and tools without calling a provider.
    #[command(visible_aliases=["extensions","addons"])]
    Skills {
        #[arg(long, default_value = ".")]
        base: PathBuf,
        #[command(flatten)]
        options: addons::Options,
    },
    /// Interactive terminal with native scrollback. Starts read-only.
    #[command(visible_alias = "tui")]
    Chat(Setup),
    /// Create or recover a bounded list of task references without restoring permissions.
    Session(store::session::Command),
    /// Sign in with ChatGPT, or use nymcode login bedrock for an AWS profile or API key.
    Login(chatgpt::Login),
    /// End this NymCode session locally and revoke the renewable session at OpenAI.
    Logout {
        #[arg(long, default_value = "default")]
        account: String,
    },
    /// Fetch the current model catalog for the selected ChatGPT account.
    Models {
        #[arg(long)]
        account: Option<String>,
    },
    /// Investigate approved files and answer with versioned citations. No project execution.
    Ask(Task),
    /// Give NymCode a goal. Inspect, propose edits and use check failures as feedback.
    Fix(Task),
    /// Run a bounded agent session noninteractively. Use --json for a client.
    Run(Task),
    /// Inspect MCP tools or check a selected profile on a fresh connection. No tool invocation.
    McpProbe(addons::Probe),
    /// Offer NymCode tools over MCP stdio to an existing client. One task per process.
    Mcp(Selection),
    /// Preview or run a checked, deterministic source operation.
    #[command(subcommand)]
    Recipe(recipe::Operation),
    /// Independently check a unified patch or a saved private candidate without a model.
    Check {
        #[command(flatten)]
        scope: Selection,
        /// Read an inert unified diff. Keep source bytes and the index untouched.
        #[arg(
            long,
            required_unless_present = "candidate",
            conflicts_with = "candidate"
        )]
        patch: Option<PathBuf>,
        /// Recheck a private task. Keep its original checks and append any additional cases.
        #[arg(long, value_name = "TASK_ID", conflicts_with_all = ["from", "fork"])]
        candidate: Option<String>,
        /// Full expected ID. With --candidate this selects an exact earlier revision from nymcode revisions.
        #[arg(long)]
        expected_revision: Option<String>,
    },
    /// List this project's sessions among the 50 most recently modified checkpoints.
    Sessions {
        /// The same project root that was selected when the session was created.
        #[arg(long, default_value = ".")]
        base: PathBuf,
        /// Maximum number of matching historical entries to return.
        #[arg(long,default_value_t=10,value_parser=clap::value_parser!(u8).range(1..=50))]
        limit: u8,
    },
    /// List recent private tasks. Historical outcomes are rechecked by review.
    #[command(visible_alias = "list")]
    Tasks {
        #[arg(long,default_value_t=10,value_parser=clap::value_parser!(u8).range(1..=50))]
        limit: u8,
    },
    /// Inspect private revision history without executing project code.
    Revisions {
        id: String,
        /// Show the exact patch for rN or a full retained candidate ID.
        #[arg(long)]
        at: Option<String>,
    },
    /// Show behavior, verdict and private diff. Record optional human feedback.
    Review {
        id: String,
        #[arg(long,value_enum,requires_all=["revision","review_ms"])]
        record: Option<Judgment>,
        #[arg(long, requires = "record")]
        revision: Option<String>,
        #[arg(long, requires = "record")]
        review_ms: Option<u64>,
    },
    /// Propose, compare and revoke a reviewed local suggestion.
    #[command(subcommand)]
    Learn(store::learn::Learn),
    /// Keep an intact private task past its retention dates.
    Pin { id: String },
    /// Remove a manual retention hold without deleting the task.
    Unpin { id: String },
    /// Preview expiration, or confirm one exact removal in private history.
    Gc(store::retention::Gc),
    /// Read intact control records without restoring grants or retrying work.
    Recover {
        id: String,
        /// Omit events through this durable journal sequence.
        #[arg(long,default_value_t=0,value_parser=clap::value_parser!(u32).range(0..=192))]
        after: u32,
    },
    /// Inspect a lost guest acknowledgement. Never retry a check or contact a provider.
    Reconcile(store::Reconcile),
    /// Inspect the task trace, check results, elapsed time and token provenance.
    Explain { id: String },
    /// Write an inert patch and receipt to a fresh directory outside the project.
    Export {
        id: String,
        #[arg(long)]
        out: PathBuf,
        /// Explicitly permit export of a partial patch with no positive claim.
        #[arg(long)]
        unverified: bool,
        /// Include the checked inverse and its required postimages for review.
        #[arg(long, conflicts_with = "unverified")]
        with_undo: bool,
    },
    /// Preview or export a verified change. This build cannot take exclusive checkout control.
    Apply(store::Apply),
    /// Compare an inert package with its private task, current inputs and original seal.
    VerifyExport(store::VerifyExport),
    /// Propose an inert inverse only after the checkout matches the selected revision.
    Undo {
        id: String,
        #[arg(long)]
        out: PathBuf,
    },
    /// Report local capabilities. Remote and execution probes require an explicit target.
    Doctor {
        /// Check local NymCode sign-in status and rootless guest configuration.
        #[arg(long)]
        live: bool,
        /// Authenticate a selected local model peer without disclosing a prompt or running inference.
        #[arg(long, requires = "live", group = "live_probe", value_name = "FILE")]
        probe_local: Option<PathBuf>,
        /// Request only the selected ChatGPT model catalog. Session refresh may occur.
        #[arg(long, requires = "live", group = "live_probe", value_name = "ACCOUNT")]
        probe_chatgpt: Option<String>,
        /// Check the exact bundled lanes fixture in the isolated guest and record a receipt.
        #[arg(
            long,
            requires = "live",
            group = "live_probe",
            value_name = "FIXTURE_DIR"
        )]
        probe_guest: Option<PathBuf>,
    },
    /// Print the structured response schema.
    Protocol {
        #[arg(long)]
        read_only: bool,
        /// Show the schema used with an explicit --delete grant. Grants no rights.
        #[arg(long, conflicts_with = "read_only")]
        with_deletion: bool,
    },
}

impl Selection {
    fn independent(self) -> Request {
        Request {
            session: None,
            intent: "check",
            goal: "Check a supplied patch independently".into(),
            focus: None,
            focus_queries: Vec::new(),
            follow: None,
            explain_change: false,
            budget: None,
            bedrock_cache: false,
            local_profile: None,
            addons: Default::default(),
            base: self.base,
            grant: self.grant,
            pins: self.pins,
            contract: self.contract,
            expect: self.expect,
            test: self.test,
            regressions: self.regressions,
            from: self.from,
            fork: self.fork,
            at: self.at,
            provider: None,
            codex: None,
            account: None,
            model: None,
            region: None,
            aws: Default::default(),
            expected_revision: None,
            patch: None,
            candidate: None,
            recipe: None,
        }
    }
}

fn dispatch(
    command: Command,
    state: Option<&std::path::Path>,
    ui: &mut Ui,
    clock: &Clock,
) -> Result<Status> {
    match command {
        Command::Budget { id } => {
            clock.limits.permit(None, &[policy::Right::Bedrock])?;
            let db = store::Store::open(state, None, false)?;
            let value = store::meter::show(&db, &id)?;
            let text = format!(
                "AWS estimate · {} of {} micro-USD · {} requests · {} · invoice unknown",
                value["estimated_microusd"],
                value["rates"]["limit_microusd"],
                value["requests"],
                if value["open_reservation"].is_null() {
                    "no open reservation"
                } else {
                    "reservation outstanding"
                }
            );
            ui.answer(&text, value)
        }
        Command::Code(program) => program.run(clock, ui),
        Command::McpProbe(probe) => probe.run(clock, ui),
        Command::Skills { base, options } => options.preview(&base, &clock.limits, ui),
        Command::Search(options) => options.execute(ui, clock),
        Command::Files(options) => options.execute(ui, clock),
        Command::Read(options) => options.execute(ui, clock),
        Command::Witness { base, contract } => {
            contract::witness::Question::preview(&contract, &base, clock)?.show(ui, false)
        }
        Command::Login(options) => {
            clock.limits.permit(None, &[policy::Right::Chatgpt])?;
            chatgpt::login(options, ui, clock)
        }
        Command::Logout { account } => chatgpt::logout(&account, ui, clock),
        Command::Models { account } => {
            clock.limits.permit(None, &[policy::Right::Chatgpt])?;
            chatgpt::models(clock.limits.account(account.as_deref())?, ui, clock)
        }
        Command::Chat(_) => unreachable!("chat owns the terminal"),
        Command::Session(command) => command.run(state, clock, ui),
        Command::Mcp(_) => unreachable!("MCP owns the stdio transport"),
        Command::Ask(task) => agent::run(task.request("ask"), state, clock, ui),
        Command::Fix(task) => agent::run(task.request("fix"), state, clock, ui),
        Command::Run(task) => agent::run(task.request("run"), state, clock, ui),
        Command::Recipe(op) => op.run(state, clock, ui),
        Command::Check {
            scope,
            patch,
            candidate,
            expected_revision,
        } => agent::run(
            Request {
                patch,
                candidate,
                expected_revision,
                ..scope.independent()
            },
            state,
            clock,
            ui,
        ),
        Command::Sessions { base, limit } => {
            store::session::list(state, &base, limit, clock, ui, None)
        }
        Command::Tasks { limit } => {
            let tasks = store::Store::recent(state, limit.into(), clock)?;
            let mut text = if tasks.is_empty() {
                String::from("No private tasks yet.")
            } else {
                format!(
                    "Recent tasks · historical results\n  {:32}  {:6}  {:12}  {}",
                    "TASK", "MODE", "RECORDED", "FIRST FILE"
                )
            };
            for item in &tasks {
                text.push_str(&format!(
                    "\n  {:32}  {:6}  {:12}  {}{}",
                    item["task"].as_str().unwrap_or(""),
                    item["intent"].as_str().unwrap_or("-"),
                    item["recorded"].as_str().unwrap_or("unknown"),
                    item["first_path"].as_str().unwrap_or("-"),
                    if item["same_build"] == false {
                        "  · different build"
                    } else {
                        ""
                    }
                ));
            }
            if !tasks.is_empty() {
                text.push_str(
                    "\n\n  Use nymcode review TASK_ID to recheck freshness and view the patch.",
                );
            }
            ui.answer(
                &text,
                json!({"tasks":tasks,"freshness":"historical","project_access":false}),
            )
        }
        Command::Revisions { id, at } => {
            let db = store::Store::open(state, None, false)?;
            let journal = db.history(&id, at.as_deref())?;
            ui.bind(&id);
            if let Some(patch) = &journal.patch {
                ui.diff(patch)?;
            }
            let mut summary = format!("Private revisions · {id} · historical");
            for item in &journal.rows {
                summary.push_str(&format!(
                    "\n  r{}  {}  {} bytes",
                    item.index, item.revision, item.bytes
                ));
                if item.host_rejection {
                    summary.push_str(" · source mismatch · function cases not run");
                }
                if !item.tested_files.is_empty() {
                    let numbers = item
                        .tested_files
                        .iter()
                        .map(u8::to_string)
                        .collect::<Vec<_>>();
                    summary.push_str(&format!(" · test order {}", numbers.join(" → ")));
                }
                if item.stopped_after.is_some()
                    && let Some(member) = item.tested_files.last()
                {
                    summary.push_str(&format!(
                        " · assertion failed in file {member} · remaining files not run"
                    ));
                }
            }
            if journal.receipt.outstanding() {
                summary.push_str("\n  Unresolved effect · selection is blocked");
            }
            ui.answer(&summary,json!({"task":id,"revisions":journal.rows,"pending":journal.receipt.pending,"unresolved_effects":journal.receipt.unresolved_effects(),"freshness":"historical"}))
        }
        Command::Review {
            id,
            record,
            revision,
            review_ms,
        } => {
            let note = match (record, revision, review_ms) {
                (Some(action), Some(id), Some(ms)) => Some((action, id, ms)),
                (None, None, None) => None,
                _ => {
                    return Err(Problem::blocked(
                        "Supply a decision, full revision and review time together.",
                    ));
                }
            };
            review(ui, &id, state, false, note, clock)
        }
        Command::Learn(action) => action.run(state, clock, ui),
        Command::Pin { id } => store::retention::pin(state, clock, ui, &id, true),
        Command::Unpin { id } => store::retention::pin(state, clock, ui, &id, false),
        Command::Gc(options) => options.run(state, clock, ui),
        Command::Recover { id, after } => {
            ui.bind(&id);
            store::Store::open(state, None, false)?.recover(&id, after, clock, ui)
        }
        Command::Reconcile(action) => action.run(state, clock, ui),
        Command::Explain { id } => review(ui, &id, state, true, None, clock),
        Command::Export {
            id,
            out,
            unverified,
            with_undo,
        } => {
            ui.bind(&id);
            let store = store::Store::open(state, None, false)?;
            let receipt = store.read(&id)?;
            let package = store::export(
                &store,
                &receipt,
                &out,
                store::Package::Forward {
                    unverified,
                    with_undo,
                },
                clock,
            )?;
            let undo_bytes = package.undo_bytes;
            let extra = if with_undo {
                format!(" · review undo.patch ({undo_bytes} bytes, no tests run on inverse)")
            } else {
                String::new()
            };
            ui.answer(&format!("Exported {} · {} bytes · checkout untouched{extra}\n  Seal      {}",receipt.revision,receipt.patch.len(),package.seal),
                json!({"exported":true,"revision":receipt.revision,"verified":receipt.status==Status::Verified,
                    "patch_bytes":receipt.patch.len(),"undo_bytes":undo_bytes,"seal":package.seal,"domain":package.domain,"host_changes":false}))
        }
        Command::Apply(options) => options.run(state, clock, ui),
        Command::VerifyExport(options) => options.run(state, clock, ui),
        Command::Undo { id, out } => {
            ui.bind(&id);
            let store = store::Store::open(state, None, false)?;
            let receipt = store.read(&id)?;
            let package = store::export(&store, &receipt, &out, store::Package::Undo, clock)?;
            let bytes = package.undo_bytes;
            ui.answer(&format!("Proposed inverse · {bytes} bytes · checkout untouched · review undo.patch\n  Seal      {}",package.seal),
              json!({"exported":true,"requires":receipt.revision,"restores":receipt.scope.revision,
              "undo_bytes":bytes,"seal":package.seal,"domain":package.domain,"host_changes":false,"verified":false,"checks_run":0}))
        }
        Command::Protocol {
            read_only,
            with_deletion,
        } => {
            let v = provider::schema(provider::ToolSet::new(read_only, with_deletion));
            ui.answer(&serde_json::to_string_pretty(&v).unwrap(), v)
        }
        Command::Doctor {
            live,
            probe_local,
            probe_guest,
            probe_chatgpt,
        } => {
            let mut bounded = clock.clone();
            bounded
                .limits
                .restrict_seconds(if probe_guest.is_some() { 120 } else { 25 });
            let clock = &bounded;
            if let Some(account) = probe_chatgpt {
                clock.limits.permit(None, &[policy::Right::Chatgpt])?;
                return chatgpt::probe_catalog(&account, ui, clock);
            }
            if let Some(root) = probe_guest {
                use policy::Right;
                clock
                    .limits
                    .permit(Some(&root), &[Right::Read, Right::Edit, Right::Guest])?;
                let mut grant = source::Approval::default();
                grant.add("file", "graph.py")?;
                let selection = Selection {
                    base: root.clone(),
                    grant,
                    contract: Some(root.join("acceptance.json")),
                    ..Selection::default()
                };
                return agent::run(
                    Request {
                        intent: "probe",
                        goal: "Check the bundled stale-link repair in the isolated guest".into(),
                        patch: Some(root.join("correct.patch")),
                        ..selection.independent()
                    },
                    state,
                    clock,
                    ui,
                );
            }
            if let Some(path) = probe_local {
                let project =
                    std::env::current_dir().map_err(|e| Problem::io("Cannot locate project", e))?;
                clock
                    .limits
                    .permit(Some(&project), &[policy::Right::Local])?;
                let peer = provider::local::Client::open(&path, &project)?;
                clock.admit_controller(false)?;
                peer.probe(clock)?;
                clock.guard()?;
                clock
                    .limits
                    .permit(Some(&project), &[policy::Right::Local])?;
                return ui.answer("Authenticated local model peer · no prompt or inference",json!({"route":"local","plan":peer.plan,"authenticated":true,"inference":false,"entitlement":"not applicable"}));
            }
            let login = if clock.limits.bare
                || clock
                    .limits
                    .permit(None, &[policy::Right::Chatgpt])
                    .is_err()
            {
                "implicit account lookup excluded"
            } else if provider::in_ci() {
                "subscription sign-in disabled in CI"
            } else if live {
                chatgpt::diagnose()
            } else {
                "not probed"
            };
            let vm = if clock.limits.permit(None, &[policy::Right::Guest]).is_err() {
                "blocked by managed policy"
            } else if !guest::supported_host() {
                "unsupported host profile"
            } else if live {
                if guest::ready(clock).is_ok() {
                    "local profile matched"
                } else {
                    "profile unavailable"
                }
            } else {
                "not probed"
            };
            let host = format!("{}-{}", std::env::consts::OS, std::env::consts::ARCH);
            ui.answer(&format!("NymCode {}   ·   {host}\n  Provider      direct ChatGPT · no CLI required\n  ChatGPT       {login}\n  Session       JSON Lines · local MCP stdio\n  Source        private edits and inspection\n  Text checks   available\n  Linux guest   {vm}\n  Profile       {}\n  Bedrock       /login bedrock · AWS profile or API key\n  Host apply    disabled\n  No inference or project code ran.",env!("CARGO_PKG_VERSION"),guest::PROFILE),
                json!({"version":env!("CARGO_PKG_VERSION"),"host":host,"chatgpt_direct":true,"codex_required":false,"login":login,
                    "entitlement":"unknown","session":true,"mcp_stdio":true,"text_checks":true,"guest":vm,"image":guest::IMAGE,"guest_profile":guest::PROFILE,
                    "host_memory":runtime::pressure::sample(),"bedrock":true,"aws_profiles":true,"local":cfg!(any(target_os="linux",target_os="macos")),"api_key_route":true,"host_apply":false,"inference":false}))
        }
    }
}

fn review(
    ui: &mut Ui,
    id: &str,
    state: Option<&std::path::Path>,
    explain: bool,
    note: Option<(Judgment, String, u64)>,
    clock: &Clock,
) -> Result<Status> {
    ui.bind(id);
    let store = store::Store::open(state, None, false)?;
    let mut r = store.read(id)?;
    if let Some((action, revision, ms)) = note {
        store.note(&r, action, &revision, ms, store::Timing::Reported, clock)?;
    }
    let impact = match r.impact() {
        Ok(impact) => impact,
        Err(problem) => {
            r.issue(problem);
            None
        }
    };
    let feedback = store.feedback(&r)?;
    ui.deliver(r.status, |ui| {
        ui.review(&r, impact)?;
        ui.result(&r, feedback, explain)
    })
}

// Only recognize the empty invocation and the two literal chat names.
// Every argument, including a flag, alias suffix or terminator, belongs to clap.
fn plain_chat(mut args: impl ExactSizeIterator<Item = std::ffi::OsString>) -> bool {
    match args.len() {
        0 => true,
        1 => args.next().is_some_and(|arg| arg == "chat" || arg == "tui"),
        _ => false,
    }
}

fn main() -> ExitCode {
    use std::io::IsTerminal;
    if plain_chat(std::env::args_os().skip(1))
        && std::io::stdin().is_terminal()
        && std::io::stdout().is_terminal()
    {
        return run_cli(Cli::terminal());
    }
    let cli = match Cli::try_parse() {
        Ok(v) => v,
        Err(e) => {
            let info = matches!(e.kind(), ErrorKind::DisplayVersion | ErrorKind::DisplayHelp);
            if std::env::args_os().any(|x| x == "--json") {
                let mut ui = Ui::new(true, true);
                if info {
                    let _ = ui.answer("", json!({"text":e.to_string()}));
                } else {
                    ui.fail(&Problem::blocked(
                        "Invalid arguments. Run nymcode --help for the supported commands.",
                    ));
                }
            } else {
                let _ = e.print();
            }
            return ExitCode::from(if info { 0 } else { 2 });
        }
    };
    run_cli(cli)
}

// Fail before starting workers or launching children with an unclaimed
// inherited descriptor. An environment variable alone never enables a peer.
fn claim_mcp(command: &mut Command) -> crate::problem::Result<()> {
    match command {
        Command::McpProbe(probe) => probe.claim(),
        Command::Ask(Task { setup: t, .. })
        | Command::Fix(Task { setup: t, .. })
        | Command::Run(Task { setup: t, .. })
        | Command::Chat(t)
            if t.addons.uses_mcp() =>
        {
            t.addons.claim()
        }
        _ if std::env::var_os("NYMCODE_MCP_FD").is_some() => Err(Problem::blocked(
            "An inherited MCP connection needs mcp-probe or an explicit --mcp-server profile.",
        )),
        _ => Ok(()),
    }
}

fn run_cli(cli: Cli) -> ExitCode {
    let Cli {
        mut command,
        options: cli,
    } = cli;
    if let Command::Login(opts) = &command
        && opts.bedrock()
    {
        if !opts.standalone() {
            return ExitCode::from(
                Ui::new(cli.json, cli.plain)
                    .fail(&Problem::blocked("ChatGPT flags do not apply to Bedrock."))
                    .code(),
            );
        }
        command = Command::Chat(Setup::empty(Selection::default(), Route::Bedrock));
    }
    if let Err(problem) = claim_mcp(&mut command) {
        return ExitCode::from(Ui::new(cli.json, cli.plain).fail(&problem).code());
    }
    let flag = Arc::new(AtomicBool::new(false));
    if !console::install(flag.clone()) {
        if matches!(command, Command::Mcp(_)) {
            eprintln!("Unable to install the cancellation handler.");
            return ExitCode::from(2);
        }
        return ExitCode::from(
            Ui::new(cli.json, cli.plain)
                .fail(&Problem::blocked(
                    "Cannot install the cancellation handler.",
                ))
                .code(),
        );
    }
    let mut limits = cli.task_limits(matches!(command, Command::Chat(_)));
    if cli.no_history
        && !matches!(
            command,
            Command::Ask(_)
                | Command::Read(_)
                | Command::Files(_)
                | Command::Search(_)
                | Command::Witness { .. }
                | Command::Skills { .. }
                | Command::Code(_)
        )
    {
        return ExitCode::from(
            Ui::new(cli.json, cli.plain)
                .fail(&agent::history_required())
                .code(),
        );
    }
    if cli.pool_mib.is_some()
        && (cli.no_history
            || !matches!(
                command,
                Command::Ask(_)
                    | Command::Fix(_)
                    | Command::Run(_)
                    | Command::Chat(_)
                    | Command::Check { .. }
                    | Command::Recipe(_)
                    | Command::Mcp(_)
            ))
    {
        return ExitCode::from(Ui::new(cli.json, cli.plain).fail(&Problem::blocked(
            "--pool-mib requires a state directory and a coding task, chat, check, recipe or MCP session."
        )).code());
    }
    limits.pool_mib = cli.pool_mib;
    limits.help_level = cli.help_level;
    limits.no_history = cli.no_history;
    limits.group_launcher = cli.group_launcher;
    limits.task_launcher = cli.task_launcher;
    limits.fail_fast = cli.fail_fast || cli.retry_first;
    limits.retry_first = cli.retry_first;
    if let Command::Ask(Task { setup: t, .. })
    | Command::Fix(Task { setup: t, .. })
    | Command::Run(Task { setup: t, .. })
    | Command::Chat(t) = &command
    {
        if t.aws_profile.is_some() && !matches!(t.provider, Route::Bedrock) {
            return ExitCode::from(
                Ui::new(cli.json, cli.plain)
                    .fail(&Problem::blocked(
                        "--aws-profile requires --provider bedrock.",
                    ))
                    .code(),
            );
        }
        if t.allow_metered != matches!(t.provider, Route::Bedrock)
            && !(matches!(command, Command::Chat(_)) && !t.allow_metered && !cli.json)
        {
            let message = if t.allow_metered {
                "--allow-metered is only valid with --provider bedrock."
            } else {
                "Bedrock requires --allow-metered to authorize AWS charges without a dollar cap."
            };
            return ExitCode::from(
                Ui::new(cli.json, cli.plain)
                    .fail(&Problem::blocked(message))
                    .code(),
            );
        }
        if t.allow_metered {
            limits.paid_api_limit_microusd = None;
        }
    }
    if !matches!(command, Command::Logout { .. })
        && let Err(p) = limits.restrict(cli.bare)
    {
        return ExitCode::from(Ui::new(cli.json, cli.plain).fail(&p).code());
    }
    if let Command::Chat(setup) = command {
        return match chat::run(setup, cli.state, limits, flag, cli.plain, cli.json) {
            Ok(()) => ExitCode::SUCCESS,
            Err(p) => ExitCode::from(Ui::new(cli.json, cli.plain).fail(&p).code()),
        };
    }
    if let Command::Mcp(scope) = command {
        return mcp::serve(scope, cli.state, limits, flag);
    }
    let mut ui = Ui::new(cli.json, cli.plain);
    ui.watch_cancel(&flag);
    let clock = Clock::new(limits, flag);
    match dispatch(command, cli.state.as_deref(), &mut ui, &clock) {
        Ok(s) => ExitCode::from(s.code()),
        Err(p) => ExitCode::from(ui.fail(&p).code()),
    }
}

#[test]
fn all_cli_options_and_groups_have_consistent_bindings() {
    use clap::CommandFactory;
    let mut cli = Cli::command();
    cli.build();
    cli.debug_assert();
}

#[test]
fn terminal_defaults_match_every_chat_option() {
    let initial = Cli::terminal();
    let Command::Chat(setup) = initial.command else {
        panic!("A fresh terminal must open chat");
    };
    for name in ["chat", "tui"] {
        let parsed = Cli::try_parse_from(["nymcode", name]).unwrap();
        let Command::Chat(from_cli) = parsed.command else {
            panic!("Expected chat alias");
        };
        assert!(initial.options == parsed.options);
        assert!(setup == from_cli);
    }
    assert!(setup.scope.grant.summary().is_empty() && setup.scope.grant.globs.is_empty());
    assert_eq!(setup.scope.pins.len(), 0);
    assert!(!setup.allow_metered && matches!(setup.provider, Route::ChatGpt));
}

#[test]
fn only_no_options_on_a_real_terminal_take_the_direct_path() {
    let fast = |args: &[&str]| plain_chat(args.iter().map(std::ffi::OsString::from));
    for args in [&[][..], &["chat"], &["tui"]] {
        assert!(fast(args));
    }
    for args in [
        &["--help"][..],
        &["--json"],
        &["login"],
        &["--"],
        &["chat "],
        &["chat", "--"],
        &["chat", "-p"],
        &["--bare", "tui"],
        &["tui", "--file", "read.py"],
        &["chat", "--provider", "bedrock"],
        &["tui", "--allow-metered"],
    ] {
        assert!(!fast(args));
    }
}

#[test]
fn interactive_defaults_leave_only_task_caps_unset() {
    let options = Cli::terminal().options;
    let chat = options.task_limits(true);
    let batch = options.task_limits(false);
    assert!(!chat.expired(u64::MAX));
    assert!(chat.display(false).starts_with("No task limit"));
    assert_eq!(chat.memory_mib, batch.memory_mib);
    assert_eq!(chat.paid_api_limit_microusd, Some(0));
    let stored = serde_json::to_value(&chat).unwrap();
    for key in [
        "seconds",
        "max_model_calls",
        "max_changes",
        "max_guest_runs",
    ] {
        assert_eq!(stored.get(key), Some(&serde_json::Value::Null));
        let mut incomplete = stored.clone();
        incomplete.as_object_mut().unwrap().remove(key);
        assert!(serde_json::from_value::<Limits>(incomplete).is_err());
    }
    let parse = |args: &[&str]| Cli::try_parse_from(args).unwrap().options.task_limits(true);
    let capped = parse(&[
        "nymcode",
        "chat",
        "--timeout",
        "600",
        "--max-decisions",
        "12",
        "--max-edits",
        "4",
    ]);
    assert_eq!(capped, batch);
    assert!(!capped.expired(599_999_999));
    assert!(capped.expired(600_000_000));
    assert!(parse(&["nymcode", "tui", "--timeout", "0"]).expired(0));
    let edits = parse(&["nymcode", "--max-edits", "2", "chat"]);
    assert_eq!(edits.max_guest_runs, Some(3));
    assert_eq!(edits.max_changes, Some(2));
    assert!(edits.seconds.is_none() && edits.max_model_calls.is_none());
}
