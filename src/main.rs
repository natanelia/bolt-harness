mod bundle;
mod checker;
mod edits;
mod engine;
mod guest;
mod preview;
mod problem;
mod receipt;
mod runtime;
mod sink;
mod source;
mod store;
mod ui;

use checker::Language;
use clap::{Args, Parser, Subcommand, ValueEnum, error::ErrorKind};
use edits::Route;
use engine::{Input, Patch, Request};
use problem::{Problem, Result, Status};
use receipt::{Judgment, Review};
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
    about = "Bolt · bounded local repair and independent patch verification",
    after_help = "Start with 'bh preview' on any platform or 'bh demo' on the Linux runner. The preview accepts the stale-link contract only. No live model, networked guest or host publication."
)]
struct Cli {
    /// Emit versioned JSON Lines with one terminal event.
    #[arg(long, global = true)]
    json: bool,
    /// Owner-only receipt directory outside the selected project.
    #[arg(long, global = true, value_name = "DIR")]
    state: Option<PathBuf>,
    /// Use compact native scrollback.
    #[arg(short = 'p', long, global = true)]
    print: bool,
    /// Keep only compiled policy and explicit inputs (already the default).
    #[arg(long, global = true)]
    bare: bool,
    /// Elapsed seconds for the whole task, including both guests.
    #[arg(long,global=true,default_value_t=120,value_parser=clap::value_parser!(u64).range(0..=3600))]
    timeout: u64,
    /// Admission budget in MiB. Each guest has a separate hard RAM cap.
    #[arg(long,global=true,default_value_t=1024,value_parser=clap::value_parser!(u64).range(0..=1_048_576))]
    memory_mib: u64,
    /// This offline build permits no metered spend.
    #[arg(long,global=true,default_value="0",value_parser=["0","0.00"])]
    max_spend: String,
    #[command(subcommand)]
    command: Commands,
}
#[derive(Args)]
struct Selection {
    /// Working directory or snapshot:<task-id>. Only graph.py, graph.js or graph.ts is read.
    #[arg(long, value_name = "BASE")]
    base: PathBuf,
    /// Select a graph file in a mixed-language directory.
    #[arg(long, value_enum)]
    language: Option<Language>,
    /// Frozen contract ID.
    #[arg(long,default_value=checker::NAME,value_parser=[checker::NAME])]
    contract: String,
}
#[derive(Args)]
struct Fix {
    #[command(flatten)]
    selection: Selection,
    /// Guarded local operation or one structured fake-service decision.
    #[arg(long, value_enum, default_value = "agent")]
    via: Route,
}
#[derive(ValueEnum, Clone, Copy)]
enum DemoRoute {
    /// Apply a registered operation (zero model calls).
    Recipe,
    /// Use one offline, deterministic model decision.
    Agent,
    /// Check a bundled, correct unified diff.
    External,
    /// Reject a repair that loses the surviving AC link.
    ClearAll,
    /// Reject a repair that passes the report but keeps BB.
    BothRemoved,
}
fn full_revision(input: &str) -> std::result::Result<String, String> {
    if problem::valid_hex(input, 64) {
        Ok(input.to_owned())
    } else {
        Err("Use the full lowercase candidate revision printed by preview.".into())
    }
}
#[derive(Subcommand)]
enum Commands {
    /// Inspect local capabilities. --live runs an offline synthetic guest pair.
    Doctor {
        #[arg(long)]
        live: bool,
        #[arg(long, value_enum, default_value = "python")]
        language: Language,
    },
    /// Reproduce and repair the embedded stale-link example.
    Demo {
        #[arg(long, value_enum, default_value = "python")]
        language: Language,
        #[arg(long, value_enum, default_value = "agent")]
        via: DemoRoute,
    },
    /// Inspect one patch's filter and exact diff without executing any code.
    Preview(preview::Request),
    /// Create a fresh fixture directory with a broken function and three patches.
    Fixture {
        #[arg(long, value_enum, default_value = "python")]
        language: Language,
        #[arg(long)]
        out: PathBuf,
    },
    /// Locate a literal in one working file without running project code.
    Ask {
        #[arg(long, default_value = ".")]
        base: PathBuf,
        #[arg(long)]
        path: PathBuf,
        /// Independent, case-sensitive literal. Repeat up to eight times.
        #[arg(long, required = true)]
        query: Vec<String>,
        /// Maximum previews per query.
        #[arg(long, default_value_t = 40)]
        limit: usize,
    },
    /// Propose one private repair after the original failure is reproduced.
    Fix(Fix),
    /// Run the same bounded change non-interactively.
    Run(Fix),
    /// Check an exact unified diff without a model.
    Check {
        #[command(flatten)]
        selection: Selection,
        #[arg(long)]
        patch: PathBuf,
        /// Require the full candidate revision from preview before starting any guest.
        #[arg(long, value_parser = full_revision)]
        expected_revision: Option<String>,
    },
    /// Recheck the evidence, show the diff, and optionally record human feedback.
    Review {
        #[arg(required_unless_present = "bundle", conflicts_with = "bundle")]
        id: Option<String>,
        /// Inspect a portable export without executing or trusting its claim.
        #[arg(long,conflicts_with_all=["record","revision","review_ms"])]
        bundle: Option<PathBuf>,
        /// Record one human judgment. This grants no publication authority.
        #[arg(long,value_enum,requires_all=["revision","review_ms"])]
        record: Option<Judgment>,
        /// Full candidate revision printed by review.
        #[arg(long, requires = "record")]
        revision: Option<String>,
        /// Human-reported review duration, separate from machine time.
        #[arg(long, requires = "record")]
        review_ms: Option<u64>,
    },
    /// Show the diff, timing path, memory, check scope and open risks.
    Explain { id: String },
    /// Export an inert patch, base manifest and sanitized receipt to a fresh directory.
    Export {
        id: String,
        #[arg(long)]
        out: PathBuf,
    },
    /// Report publication readiness. Host writes are unavailable in this preview.
    Apply { id: String },
}

fn demo(language: Language, via: DemoRoute) -> Request {
    let (route, patch) = match via {
        DemoRoute::Agent => (Route::Agent, None),
        DemoRoute::Recipe => (Route::Recipe, None),
        DemoRoute::External => (
            Route::External,
            Some(Patch::Builtin(language.correct_patch())),
        ),
        DemoRoute::ClearAll => (
            Route::External,
            Some(Patch::Builtin(language.wrong_patch())),
        ),
        DemoRoute::BothRemoved => (
            Route::External,
            Some(Patch::Builtin(language.both_removed_patch())),
        ),
    };
    Request {
        base: Input::Bundled(language),
        language: Some(language),
        route,
        patch,
    }
}

#[cfg(windows)]
fn install_console(cancel: Arc<AtomicBool>) -> bool {
    use std::sync::{OnceLock, atomic::Ordering};
    use windows_sys::Win32::System::Console::{
        CTRL_BREAK_EVENT, CTRL_C_EVENT, SetConsoleCtrlHandler,
    };

    static FLAG: OnceLock<Arc<AtomicBool>> = OnceLock::new();
    unsafe extern "system" fn handle(signal: u32) -> i32 {
        if matches!(signal, CTRL_C_EVENT | CTRL_BREAK_EVENT)
            && let Some(flag) = FLAG.get()
        {
            flag.store(true, Ordering::SeqCst);
            return 1;
        }
        0 // Let the system handle close, logoff and shutdown.
    }

    if FLAG.set(cancel).is_err() {
        return false;
    }
    // SAFETY: The callback has the Win32 handler ABI and accesses only
    // process-lifetime atomic state initialized before registration.
    unsafe { SetConsoleCtrlHandler(Some(handle), 1) != 0 }
}

fn main() -> ExitCode {
    let cli = match Cli::try_parse() {
        Ok(cli) => cli,
        Err(e) => {
            let info = matches!(e.kind(), ErrorKind::DisplayHelp | ErrorKind::DisplayVersion);
            if std::env::args_os().any(|arg| arg == "--json") {
                let mut ui = Ui::new(true, false, false);
                if info {
                    ui.answer("", json!({"text":e.to_string()}))
                } else {
                    ui.error(&Problem::blocked(
                        "Invalid arguments. Run bh --help for the supported commands and limits.",
                    ))
                }
                let _ = ui.flush();
            } else if info {
                let _ = e.print();
            } else {
                eprintln!("Invalid arguments. See 'bh --help' or 'bh <command> --help'.");
            }
            return ExitCode::from(if info { 0 } else { 2 });
        }
    };
    let mut ui = Ui::new(cli.json, cli.print, cli.state.is_some());
    let cancel = Arc::new(AtomicBool::new(false));
    let clock = Clock::new(Limits::new(cli.timeout, cli.memory_mib), cancel.clone());
    #[cfg(unix)]
    let installed = [libc::SIGINT, libc::SIGTERM, libc::SIGHUP]
        .into_iter()
        .all(|signum| signal_hook::flag::register(signum, cancel.clone()).is_ok());
    #[cfg(windows)]
    let installed = install_console(cancel);
    if !installed {
        ui.error(&Problem::blocked(
            "Unable to install the cancellation handler.",
        ));
        let _ = ui.flush();
        return ExitCode::from(2);
    }
    let status = match execute(cli, &clock, &mut ui) {
        Ok(status) => status,
        Err(e) => {
            ui.error(&e);
            e.status
        }
    };
    if !ui.flush() && status.code() == 0 {
        return ExitCode::from(Status::Partial.code());
    }
    ExitCode::from(status.code())
}

fn execute(cli: Cli, clock: &Clock, ui: &mut Ui) -> Result<Status> {
    let state = cli.state.as_deref();
    let req = match cli.command {
        Commands::Doctor { live: false, .. } => {
            let supported = guest::supported_host();
            let docker = guest::docker_path().is_some();
            let socket = guest::socket_present();
            let host = format!("{}-{}", std::env::consts::OS, std::env::consts::ARCH);
            let readiness = if !supported {
                "unsupported host profile"
            } else if docker && socket {
                "unprobed"
            } else {
                "local prerequisites missing"
            };
            let hint = if supported && docker && socket {
                "Use bh doctor --live for a synthetic check."
            } else {
                "Use bh preview for a read-only example without a guest."
            };
            let text = format!(
                "Bolt {}   ·   {host}\n  Read-only inspection   available\n  Patch preview          available\n  Rootless Docker CLI    {docker}\n  Local socket           {socket}\n  Linux guest            {readiness}\n  Image                  {}\n  Providers              offline fake only   ·   $0.00\n  Host publication       unavailable\n  No network or guest was started. {hint}",
                env!("CARGO_PKG_VERSION"),
                guest::IMAGE
            );
            ui.answer(&text,json!({"host":host,"version":env!("CARGO_PKG_VERSION"),"read_only":true,"static_preview":true,
                "docker_cli":docker,"socket_present":socket,"runner":guest::IMAGE,"guest":readiness,
                "provider":"offline fake only","network_probe":false,"host_apply":false,"dedicated_cgroup":false}));
            return Ok(Status::Answered);
        }
        Commands::Doctor {
            live: true,
            language,
        } => demo(language, DemoRoute::Recipe),
        Commands::Demo { language, via } => demo(language, via),
        Commands::Preview(req) => {
            clock.guard()?;
            if clock.limits.memory_mib < 4 {
                return Err(Problem::exhausted(
                    "A static preview requires a 4 MiB admission budget.",
                ));
            }
            ui.preview_plan(&req)?;
            let result = preview::inspect(&req)?;
            clock.guard()?;
            ui.preview(&result);
            return Ok(Status::Answered);
        }
        Commands::Fixture { language, out } => {
            store::fixture(&out, language)?;
            ui.answer("Created a fresh fixture, correct.patch, clear-all.patch and both-removed.patch.",json!({"language":language,"files":[language.file(),"correct.patch","clear-all.patch","both-removed.patch"]}));
            return Ok(Status::Answered);
        }
        Commands::Ask {
            base,
            path,
            query,
            limit,
        } => {
            clock.guard()?;
            if clock.limits.memory_mib < 4 {
                return Err(Problem::exhausted(
                    "A bounded source query requires a 4 MiB admission budget.",
                ));
            }
            ui.inspection(&path, query.len())?;
            let result = source::ask(&base, &path, &query, limit)?;
            clock.guard()?;
            ui.readout(&result);
            return Ok(Status::Answered);
        }
        Commands::Fix(f) | Commands::Run(f) => Request {
            base: Input::Working(f.selection.base),
            language: f.selection.language,
            route: f.via,
            patch: None,
        },
        Commands::Check {
            selection,
            patch,
            expected_revision,
        } => Request {
            base: Input::Working(selection.base),
            language: selection.language,
            route: Route::External,
            patch: Some(Patch::File {
                path: patch,
                expected_revision,
            }),
        },
        Commands::Apply { .. } => {
            return Err(Problem::blocked(
                "Exclusive control of a live checkout is unavailable. Use bh export for an inert patch. No file was applied.",
            ));
        }
        Commands::Export { id, out } => {
            let db = store::Store::open(state, None, false)?;
            let mut r = db.load(&id)?;
            r.refresh();
            let review = db.review(&r)?;
            if r.status != Status::Verified {
                ui.report(&r, review.as_ref(), true, false, None);
                return Ok(r.status);
            }
            store::export(&out, &r, review.as_ref())?;
            ui.answer("Exported change.patch, base.json and receipt.json. COMPLETE marks a finished export. The checkout is untouched.",
                json!({"id":id,"revision":r.candidate_id(),"files":["change.patch","base.json","receipt.json","COMPLETE"],"applied":false}));
            return Ok(Status::Answered);
        }
        Commands::Review {
            bundle: Some(dir), ..
        } => {
            let result = bundle::inspect(&dir)?;
            let text = format!(
                "Portable inspection   ·   {}\n  Recorded before   {}\n  Recorded after    {}\n  Patch and manifest agree. The original run is unauthenticated.\n  No checks were rerun and no live files were compared.\n\n{}",
                result.task,
                checker::show_links(&result.recorded_before.output),
                checker::show_links(&result.recorded_after.output),
                result
                    .patch
                    .lines()
                    .map(|s| source::visible(s, 2048))
                    .collect::<Vec<_>>()
                    .join("\n")
            );
            ui.answer(&text, json!(result));
            return Ok(Status::Answered);
        }
        command @ (Commands::Review { .. } | Commands::Explain { .. }) => {
            let (id, explain, record) = match command {
                Commands::Review {
                    id: Some(id),
                    bundle: None,
                    record,
                    revision,
                    review_ms,
                } => (
                    id,
                    false,
                    record.map(|decision| (decision, revision.unwrap(), review_ms.unwrap())),
                ),
                Commands::Explain { id } => (id, true, None),
                _ => unreachable!(),
            };
            let db = store::Store::open(state, None, false)?;
            let mut r = db.load(&id)?;
            r.refresh();
            if let Some((decision, revision, review_ms)) = record {
                db.record_review(
                    &r,
                    Review {
                        task: id,
                        revision,
                        review_ms,
                        decision,
                        recorded_ms: runtime::wall_ms(),
                    },
                )?;
            }
            let review = db.review(&r)?;
            ui.report(&r, review.as_ref(), true, explain, None);
            return Ok(r.status);
        }
    };
    let receipt = engine::run(req, clock, state, ui)?;
    ui.report(&receipt, None, false, false, Some(clock.elapsed()));
    Ok(receipt.status)
}

#[cfg(test)]
mod verification_tests;
