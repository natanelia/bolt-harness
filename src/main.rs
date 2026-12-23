//! Bolt. Codex makes decisions. The harness owns state, effects and acceptance.
mod agent;
mod console;
mod contract;
mod edit;
mod guest;
mod mcp;
mod problem;
mod provider;
mod runtime;
mod sink;
mod source;
mod store;
mod ui;

use agent::Request;
use clap::{Args, Parser, Subcommand, ValueEnum, error::ErrorKind};
use problem::{Problem, Result, Status};
use provider::Route;
use runtime::{Clock, Limits};
use serde_json::json;
use std::{
    path::PathBuf,
    process::ExitCode,
    sync::{Arc, atomic::AtomicBool},
};
use ui::Ui;

#[derive(Parser)]
#[command(
    name = "bh",
    version,
    about = "Bolt · agentic coding harness for Codex",
    long_about = "Run a coding task through Codex with a sealed source selection, bounded actions and a private diff. Choose --provider session to connect your current coding client over JSON Lines. The checkout stays untouched.",
    after_help = "Examples\n  bh ask \"Where is rounding done?\" --file src/pricing.py\n  bh fix \"Handle empty carts\" --file src/pricing.py --contract ../cases.json\n  bh run \"Correct rounding\" --provider session --file src/pricing.py --json\n  bh review TASK_ID\n  bh export TASK_ID --out ../review-copy"
)]
struct Cli {
    #[command(subcommand)]
    command: Command,
    /// Emit versioned JSON Lines. An absent terminal record means unknown.
    #[arg(long, global = true)]
    json: bool,
    /// Use plain scrollback without color.
    #[arg(long = "print", short = 'p', global = true)]
    plain: bool,
    /// Private directory outside the selected project.
    #[arg(long, global = true, value_name = "DIR")]
    state: Option<PathBuf>,
    /// Wall clock limit, including model waits, guest setup and checks.
    #[arg(long,global=true,default_value_t=600,value_parser=clap::value_parser!(u64).range(0..=3600))]
    timeout: u64,
    /// Workload admission budget. The VM has separate hard limits.
    #[arg(long,global=true,default_value_t=1024,value_parser=clap::value_parser!(u64).range(0..=1048576))]
    memory_mib: u64,
    /// Upper bound on decisions. A provider request can use subscription quota.
    #[arg(long,global=true,default_value_t=12,value_parser=clap::value_parser!(u8).range(1..=32))]
    max_decisions: u8,
    /// Bound the number of distinct private changes including failed candidates.
    #[arg(long,global=true,default_value_t=4,value_parser=clap::value_parser!(u8).range(1..=8))]
    max_edits: u8,
}

#[derive(Args)]
struct Selection {
    /// Project root. Relative file paths are resolved beneath it.
    #[arg(long, default_value = ".")]
    base: PathBuf,
    /// Approve a source path for inspection and private edits. Repeat to add files.
    #[arg(long = "file", visible_alias = "include", value_name = "PATH")]
    files: Vec<String>,
    /// Additional context or helper modules. Changes to these files are denied.
    #[arg(long = "read", value_name = "PATH")]
    read: Vec<String>,
    /// User-selected JSON acceptance examples. Omit for an explicitly unverified patch.
    #[arg(long, value_name = "FILE")]
    contract: Option<PathBuf>,
}

#[derive(Args)]
struct Task {
    /// The coding request in natural language.
    #[arg(value_name = "GOAL")]
    goal: String,
    #[command(flatten)]
    scope: Selection,
    /// Codex uses the official ChatGPT login. Session consumes actions from stdin.
    #[arg(long, value_enum, default_value = "codex")]
    provider: Route,
    /// Choose a specific installed Codex executable outside the project.
    #[arg(long, value_name = "ABSOLUTE_PATH")]
    codex: Option<PathBuf>,
    /// Optional explicit Codex model. Otherwise the CLI selects its account default.
    #[arg(long, value_name = "MODEL_ID")]
    model: Option<String>,
}
impl Task {
    fn request(self, intent: &'static str) -> Request {
        Request {
            intent,
            goal: self.goal,
            base: self.scope.base,
            files: self.scope.files,
            read: self.scope.read,
            contract: self.scope.contract,
            provider: Some(self.provider),
            codex: self.codex,
            model: self.model,
            expected_revision: None,
            patch: None,
        }
    }
}

#[derive(Clone, ValueEnum)]
enum Judgment {
    Accept,
    Reject,
    Revise,
}
#[derive(Subcommand)]
enum Command {
    /// Investigate approved files and answer with versioned citations. No project execution.
    Ask(Task),
    /// Give Codex a goal. Inspect, propose edits and use check failures as feedback.
    Fix(Task),
    /// Run a bounded agent session noninteractively. Use --json for a client.
    Run(Task),
    /// Connect an existing Codex client over local MCP stdio. One task per process.
    Mcp(Selection),
    /// Independently check a unified patch without a model.
    Check {
        #[command(flatten)]
        scope: Selection,
        #[arg(long)]
        patch: PathBuf,
        /// Full candidate ID from a previous review.
        #[arg(long)]
        expected_revision: Option<String>,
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
    },
    /// Show local capabilities without contacting a model or starting a guest.
    Doctor {
        /// Check local CLI login status and rootless guest configuration.
        #[arg(long)]
        live: bool,
        #[arg(long)]
        codex: Option<PathBuf>,
    },
    /// Print the Codex structured response schema.
    Protocol {
        #[arg(long)]
        read_only: bool,
    },
}

fn dispatch(cli: Cli, ui: &mut Ui, clock: &Clock) -> Result<Status> {
    let state = cli.state.as_deref();
    match cli.command {
        Command::Mcp(_) => unreachable!("MCP owns the stdio transport"),
        Command::Ask(task) => agent::run(task.request("ask"), state, clock, ui),
        Command::Fix(task) => agent::run(task.request("fix"), state, clock, ui),
        Command::Run(task) => agent::run(task.request("run"), state, clock, ui),
        Command::Check {
            scope,
            patch,
            expected_revision,
        } => agent::run(
            Request {
                intent: "check",
                goal: "Check a supplied patch independently".into(),
                base: scope.base,
                files: scope.files,
                read: scope.read,
                contract: scope.contract,
                provider: None,
                codex: None,
                model: None,
                expected_revision,
                patch: Some(patch),
            },
            state,
            clock,
            ui,
        ),
        Command::Review {
            id,
            record,
            revision,
            review_ms,
        } => review(ui, &id, state, false, record, revision, review_ms),
        Command::Explain { id } => review(ui, &id, state, true, None, None, None),
        Command::Export {
            id,
            out,
            unverified,
        } => {
            ui.bind(&id);
            let store = store::Store::open(state, None, false)?;
            let receipt = store.read(&id)?;
            store::export(&receipt, &out, unverified)?;
            ui.answer(&format!("Exported {} · {} bytes · checkout untouched",receipt.revision,receipt.patch.len()),
                json!({"exported":true,"revision":receipt.revision,"verified":receipt.status==Status::Verified,
                    "patch_bytes":receipt.patch.len(),"host_changes":false}))
        }
        Command::Protocol { read_only } => {
            let v = provider::schema(read_only);
            ui.answer(&serde_json::to_string_pretty(&v).unwrap(), v)
        }
        Command::Doctor { live, codex } => {
            let binary = provider::find_cli(codex.as_deref(), None);
            let found = binary.is_ok();
            let login = if live {
                match binary.and_then(|b| provider::Codex::open(b, None, true, clock, None)) {
                    Ok(_) => "ChatGPT sign-in reported · entitlement untested",
                    Err(_) => "unknown · no ChatGPT login confirmed",
                }
            } else {
                "not probed"
            };
            let vm = if !guest::supported_host() {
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
            ui.answer(&format!("Bolt {}   ·   {host}\n  Codex CLI     {}\n  ChatGPT       {login}\n  Session       JSON Lines · available\n  Source        private edits and inspection\n  Text checks   available\n  Linux guest   {vm}\n  API keys      disabled\n  Host apply    disabled\n  No inference or project code ran.",env!("CARGO_PKG_VERSION"),if found{"found"}else{"not found"}),
                json!({"version":env!("CARGO_PKG_VERSION"),"host":host,"codex_installed":found,"login":login,
                    "entitlement":"unknown","session":true,"text_checks":true,"guest":vm,"image":guest::IMAGE,
                    "api_key_route":false,"host_apply":false,"inference":false}))
        }
    }
}

fn review(
    ui: &mut Ui,
    id: &str,
    state: Option<&std::path::Path>,
    explain: bool,
    record: Option<Judgment>,
    revision: Option<String>,
    review_ms: Option<u64>,
) -> Result<Status> {
    ui.bind(id);
    let store = store::Store::open(state, None, false)?;
    let mut r = store.read(id)?;
    if let Some(action) = record {
        let label = match action {
            Judgment::Accept => "accept",
            Judgment::Reject => "reject",
            Judgment::Revise => "revise",
        };
        store.note(&r, label, revision.as_deref().unwrap(), review_ms.unwrap())?;
    }
    if let Err(problem) = r.current() {
        r.issue(problem);
    }
    let feedback = store.feedback(&r)?;
    if let Ok(grade) = r.grade(false) {
        ui.progress("behavior", json!(&grade), &grade.example.to_string())?;
    }
    ui.diff(&r.patch)?;
    ui.result(&r, feedback, explain)
}

fn main() -> ExitCode {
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
                        "Invalid arguments. Run bh --help for the supported commands.",
                    ));
                }
            } else {
                let _ = e.print();
            }
            return ExitCode::from(if info { 0 } else { 2 });
        }
    };
    let flag = Arc::new(AtomicBool::new(false));
    if !console::install(flag.clone()) {
        if matches!(cli.command, Command::Mcp(_)) {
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
    let mut limits = Limits::new(cli.timeout, cli.memory_mib);
    limits.max_model_calls = cli.max_decisions;
    limits.max_changes = cli.max_edits;
    limits.max_guest_runs = cli.max_edits + 1;
    if let Command::Mcp(scope) = cli.command {
        return mcp::serve(scope, cli.state, limits, flag);
    }
    let mut ui = Ui::new(cli.json, cli.plain);
    let clock = Clock::new(limits, flag);
    match dispatch(cli, &mut ui, &clock) {
        Ok(s) => ExitCode::from(s.code()),
        Err(p) => ExitCode::from(ui.fail(&p).code()),
    }
}
