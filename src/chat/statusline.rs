//! Status fields only describe the current terminal. Their IDs never imply
//! permission to use a model, execute code or publish a change.
mod picker;
mod usage;
use self::{
    Field::*,
    usage::{Totals, compact},
};
use super::{Route, Session, branch::Branch, chatgpt, terminal, welcome};
use crate::{problem::Status, runtime::Clock, store::display};
use std::{
    path::Path,
    sync::{Arc, atomic::AtomicBool},
};
pub(crate) use usage::Summary;

macro_rules! fields {
    ($( $variant:ident $id:literal $label:literal $description:literal; )*) => {
        #[derive(Clone,Copy,PartialEq,Eq,Debug)]
        enum Field {$($variant,)*}
        impl Field {
            const ALL: &'static [Field] = &[$($variant,)*];
            fn id(self)->&'static str {match self { $($variant=>$id,)* }}
            fn name(self)->&'static str {match self { $($variant=>$label,)* }}
            fn note(self)->&'static str {match self { $($variant=>$description,)* }}
            fn from(s:&str)->Option<Self> {
                Some(match s { $($id=>$variant,)* "model-name"=>Model,"project-root"=>Project,
                    "current-dir"=>Directory,"git-branch"=>Git,"used-tokens"=>Tokens,
                    "total-input-tokens"=>Input,"total-output-tokens"=>Output,
                    "five-hour-limit"=>FiveHour,"weekly-limit"=>Week,"session-id"=>SessionId,
                    "context-window-size"=>Window,"context-usage"=>ContextUsed,_=>return None })
            }
        }
    }
}
fields! {
    Model "model" "Model" "Selected model";
    Project "project" "Project" "Project folder name";
    Git "branch" "Git branch" "Read .git/HEAD locally this session";
    State "status" "Status" "Last task outcome";
    Tokens "tokens" "Total tokens" "Reported in this chat · + means partial";
    ContextUsed "context-used" "Context used" "Last input vs /statusline window N";
    ContextLeft "context-remaining" "Context left" "Input headroom vs your window setting";
    FiveHour "five-hour" "Five-hour limit" "Last reported remaining percentage";
    Week "weekly" "Weekly limit" "Last reported remaining percentage";
    Cost "cost" "Billed cost" "Last task · only if actually reported";
    Elapsed "elapsed" "Time" "Elapsed time of the last task";
    Checks "checks" "Checks" "Check count on the last task";
    Provider "provider" "Provider" "Configured model route";
    Profile "profile" "Profile" "Requested ChatGPT account alias";
    Permission "permissions" "Permissions" "Access to files and commands";
    Directory "directory" "Directory" "Path to the selected project";
    SessionId "session" "Session" "Checkpoint ID, when enabled";
    Task "task" "Task" "Short ID for the latest task";
    Version "version" "NymCode version" "Installed release";
    System "system" "Platform" "Operating system and architecture";
    Input "input" "Input tokens" "Reported in this chat";
    Output "output" "Output tokens" "Reported in this chat";
    Cached "cached" "Cached input" "Part of input · only where reported";
    Reasoning "reasoning" "Reasoning tokens" "Part of output · only where reported";
    LastPrompt "last-input" "Last input" "Tokens in the most recent model input";
    Window "window" "Window size" "Your comparison window in tokens";
    Requests "requests" "Model requests" "Requests in this chat";
    Decisions "decisions" "Decisions" "Last task and per-task limit";
    Edits "edits" "Edits" "Private edits on the last task";
    Patch "patch" "Patch size" "Last private diff in bytes";
    Revision "revision" "Revision" "Short ID of the last private view";
    Sandbox "sandbox" "Test runner" "Last task’s execution boundary";
    FirstText "first-text" "First text" "First reported response delay";
    Memory "memory" "Memory" "Controller sample for the last task";
    TimeCap "time-limit" "Time limit" "Seconds allowed per task";
    MemoryCap "memory-limit" "Memory limit" "Workload limit per task";
    Guidance "guidance" "Guidance" "Active help level";
    History "history" "History" "Whether task receipts are kept";
    Keys "shortcuts" "Shortcuts" "Keyboard help hint";
    CacheShare "cache-share" "Cache share" "Cached / reported input · * partial";
    CacheHits "cache-hits" "Cache hits" "Requests with reads / reports · * partial";
    CacheCoverage "cache-coverage" "Cache coverage" "Cache reports / requests in this chat";
    NewInput "new-input" "New input" "Uncached input · includes cache writes";
    CacheWrites "cache-writes" "Cache writes" "New tokens written · only if reported";
}

const DEFAULT: &[Field] = &[Model, Project, Keys];
const CODING: &[Field] = &[Project, Model, State, Checks, Elapsed];
const USAGE: &[Field] = &[Model, Tokens, LastPrompt, FiveHour, Week];

fn preset(index: usize) -> &'static [Field] {
    match index {
        0 => DEFAULT,
        1 => &[Model],
        2 => CODING,
        3 => USAGE,
        _ => &[],
    }
}
fn decode(raw: &str) -> Option<Vec<Field>> {
    if raw == "off" {
        return Some(Vec::new());
    }
    let mut result = Vec::new();
    for name in raw.split(',') {
        let key = Field::from(name)?;
        if result.contains(&key) {
            return None;
        }
        result.push(key);
    }
    Some(result)
}
fn encode(fields: &[Field]) -> String {
    if fields.is_empty() {
        return "off".into();
    }
    fields.iter().map(|f| f.id()).collect::<Vec<_>>().join(",")
}

pub(super) struct Bar {
    order: Vec<Field>,
    project: String,
    pub(super) sample: Option<chatgpt::StatusSample>,
    git: Branch,
    branch: Option<String>,
    window: Option<u64>,
    last: Option<Box<Summary>>,
    totals: Totals,
}

impl Bar {
    pub(super) fn open(project: &Path, bare: bool, plain: bool) -> Self {
        let chosen = if plain || bare {
            None
        } else {
            display::load(project, bare)
                .ok()
                .flatten()
                .and_then(|raw| decode(&raw))
        };
        Self {
            order: chosen.unwrap_or_else(|| DEFAULT.to_vec()),
            project: if plain {
                String::new()
            } else {
                welcome::project(project, 56)
            },
            sample: None,
            git: Branch::default(),
            branch: None,
            window: None,
            last: None,
            totals: Totals::default(),
        }
    }
    pub(super) fn observe(&mut self, receipt: Option<Box<Summary>>) {
        if let Some(report) = receipt.as_ref() {
            self.totals.add(report.totals)
        }
        self.last = receipt;
    }
    pub(super) fn forget(&mut self) {
        self.sample = None;
        self.totals = Totals::default();
        self.last = None;
        self.git.clear();
        self.branch = None;
    }
    fn fraction(&self, remaining: bool) -> Option<u64> {
        let percentage = self
            .last
            .as_ref()?
            .last_input?
            .saturating_mul(100)
            .checked_div(self.window?)?;
        Some(if remaining {
            100u64.saturating_sub(percentage)
        } else {
            percentage
        })
    }
}

fn outcome(s: Status) -> &'static str {
    match s {
        Status::Verified => "Verified",
        Status::Answered => "Answered",
        Status::Partial => "Partial",
        Status::Exhausted => "Limit hit",
        Status::Failed => "Failed",
        Status::Blocked => "Blocked",
        Status::Stale => "Stale",
        Status::Cancelled => "Cancelled",
        Status::Unresolved => "Recovery needed",
        Status::Provider => "Provider error",
    }
}

impl Session {
    fn status_cell(&self, key: Field) -> String {
        let b = &self.bar;
        let t = &b.totals;
        let r = b.last.as_deref();
        let setup = &self.setup;
        let missing = || format!("{} —", key.name());
        let layer = || match setup.provider {
            Route::ChatGpt => "ChatGPT",
            Route::Codex => "Codex CLI",
            Route::Bedrock => "Bedrock",
            Route::Local => "Local",
            Route::Session => "Session",
        };
        match key {
            Model => welcome::label(
                setup.model.as_deref().unwrap_or_else(|| {
                    if matches!(setup.provider, Route::ChatGpt) {
                        chatgpt::DEFAULT_MODEL
                    } else {
                        layer()
                    }
                }),
                64,
            ),
            Provider => layer().into(),
            Project => b.project.clone(),
            Directory => {
                let p = &setup.scope.base;
                let cwd = (p == Path::new("."))
                    .then(|| std::env::current_dir().ok())
                    .flatten();
                welcome::label(&cwd.as_deref().unwrap_or(p).to_string_lossy(), 125)
            }
            Git => b
                .branch
                .as_ref()
                .map(|s| format!("git {s}"))
                .unwrap_or_else(|| "git —".into()),
            Profile => {
                if matches!(setup.provider, Route::ChatGpt) {
                    self.limits
                        .account(setup.account.as_deref())
                        .ok()
                        .map(|p| format!("profile {}", welcome::label(p, 40)))
                        .unwrap_or_else(missing)
                } else if matches!(setup.provider, Route::Bedrock) && setup.allow_metered {
                    match setup.aws.method() {
                        crate::provider::bedrock::Method::Profile(name) => {
                            format!("AWS {}", welcome::label(&name, 40))
                        }
                        _ => setup.aws.label().into(),
                    }
                } else {
                    missing()
                }
            }
            Permission => {
                let grants = setup.scope.grant.summary();
                if grants.is_empty() {
                    self.permission_label().into()
                } else if grants
                    .iter()
                    .any(|(mode, _)| matches!(*mode, "edit" | "edit tree" | "create" | "delete"))
                {
                    "Private edits".into()
                } else {
                    "Read only".into()
                }
            }
            State => r.map(|s| outcome(s.status)).unwrap_or("Ready").into(),
            SessionId => setup
                .session
                .as_deref()
                .map(|s| format!("session {}", welcome::label(s, 48)))
                .unwrap_or_else(missing),
            Task => self
                .last
                .as_deref()
                .map(|id| format!("task {}", crate::problem::short(id)))
                .unwrap_or_else(missing),
            Version => format!("NymCode {}", env!("CARGO_PKG_VERSION")),
            System => format!("{} {}", std::env::consts::OS, std::env::consts::ARCH),
            Tokens => t.tokens("tokens", t.input.saturating_add(t.output), t.reports),
            Input => t.tokens("in", t.input, t.reports),
            Output => t.tokens("out", t.output, t.reports),
            Cached => t.tokens("cached", t.cached, t.cache_reports),
            CacheShare => t.cache_share(),
            CacheHits => t.hits(),
            CacheCoverage => t.coverage(),
            NewInput => t.new_input(),
            CacheWrites => t.writes(),
            Reasoning => t.tokens("reasoning", t.reasoning, t.reasoning_reports),
            LastPrompt => r
                .and_then(|s| s.last_input)
                .map(|n| format!("{} last input", compact(n)))
                .unwrap_or_else(missing),
            ContextUsed => b
                .fraction(false)
                .map(|v| format!("{v}% input"))
                .unwrap_or_else(missing),
            ContextLeft => b
                .fraction(true)
                .map(|v| format!("{v}% left"))
                .unwrap_or_else(missing),
            Window => b
                .window
                .map(|n| format!("{} target", compact(n)))
                .unwrap_or_else(missing),
            FiveHour | Week => {
                let now = crate::runtime::wall_ms();
                let (tag, percent) = if key == FiveHour {
                    ("5h", b.sample.and_then(|s| s.five_hour_remaining(now)))
                } else {
                    ("weekly", b.sample.and_then(|s| s.weekly_remaining(now)))
                };
                percent.map_or_else(|| format!("{tag} —"), |n| format!("{tag} {n}% left"))
            }
            Cost => r
                .and_then(|s| s.cost)
                .map(|n| format!("USD {}.{:06}", n / 1000000, n % 1000000))
                .unwrap_or_else(missing),
            Requests => format!(
                "{} request{}",
                t.requests,
                if t.requests == 1 { "" } else { "s" }
            ),
            Elapsed => r
                .map(|s| format!("{:.2}s", s.elapsed as f64 / 1e6))
                .unwrap_or_else(missing),
            Checks => r
                .map(|s| format!("{} check{}", s.checks, if s.checks == 1 { "" } else { "s" }))
                .unwrap_or_else(missing),
            Edits => r
                .map(|s| format!("{} edit{}", s.edits, if s.edits == 1 { "" } else { "s" }))
                .unwrap_or_else(missing),
            Decisions => {
                let used = r.map_or(0, |s| s.decisions);
                match self.limits.max_model_calls {
                    Some(n) => format!("{used}/{n} decisions"),
                    None => format!("{used} decisions"),
                }
            }
            Patch => r
                .map(|s| format!("{} B patch", s.patch))
                .unwrap_or_else(missing),
            Revision => r.map(|s| format!("rev {}", s.rev)).unwrap_or_else(missing),
            Sandbox => r
                .map(|s| if s.guest { "Linux guest" } else { "No guest" }.to_owned())
                .unwrap_or_else(missing),
            FirstText => r
                .and_then(|s| s.first_text)
                .map(|n| format!("{} ms first text", n / 1000))
                .unwrap_or_else(missing),
            Memory => r
                .and_then(|s| s.memory)
                .map(|(kind, n)| format!("{kind} {n} KiB"))
                .unwrap_or_else(missing),
            TimeCap => self
                .limits
                .seconds
                .map_or_else(|| "No time limit".to_owned(), |n| format!("{n}s limit")),
            MemoryCap => format!("{} MiB limit", self.limits.memory_mib),
            Guidance => format!("{} help", self.limits.help_level.label()),
            History => if self.limits.no_history {
                "History off"
            } else {
                "Receipts on"
            }
            .into(),
            Keys => "? shortcuts".into(),
        }
    }
    pub(super) fn status_cells(&mut self, cancel: &Arc<AtomicBool>) -> Vec<String> {
        if self.bar.order.contains(&Git) {
            let clock = Clock::new(self.limits.clone(), cancel.clone());
            self.bar.branch = self.bar.git.label(&self.setup.scope.base, &clock);
        }
        self.cells_for(&self.bar.order)
    }
    fn cells_for(&self, order: &[Field]) -> Vec<String> {
        let implicit =
            self.permissions != 0 && order.contains(&Project) && !order.contains(&Permission);
        // Keep live machine access visible even when a long model or project
        // name would occupy the entire default row. Respect explicit layouts.
        let first = implicit && matches!(self.permissions, b's' | b'f') && order == DEFAULT;
        let mut cells = Vec::with_capacity(order.len() + usize::from(implicit));
        if first {
            cells.push(self.status_cell(Permission));
        }
        for &key in order {
            cells.push(self.status_cell(key));
            if implicit && !first && key == Project {
                cells.push(self.status_cell(Permission));
            }
        }
        cells
    }
}

impl Bar {
    pub(super) fn cache_summary(&self) -> String {
        let t = &self.totals;
        format!(
            "{} · {} · {} · {}",
            t.cache_share(),
            t.hits(),
            t.coverage(),
            t.writes()
        )
    }

    pub(super) fn requests_quota(&self) -> bool {
        self.order.iter().any(|key| matches!(key, FiveHour | Week))
    }
}

impl Session {
    pub(super) fn show_status(&self) {
        println!("\n  This chat");
        for (title, fields) in [
            ("Model", &[Provider, Model][..]),
            ("Project", &[Project, Permission]),
            ("Limits", &[TimeCap, MemoryCap]),
            ("Usage", &[Requests, Tokens, Input, Output]),
            ("Last task", &[State, Elapsed, Edits, Checks]),
        ] {
            let row = fields
                .iter()
                .map(|k| self.status_cell(*k))
                .collect::<Vec<_>>()
                .join("  ·  ");
            println!("  {title:<12}{row}");
        }
        let totals = &self.bar.totals;
        if totals.cache_reports > 0 {
            println!(
                "  Cache       {} · {} of {} requests reported · {} with a hit",
                totals.cache_share(),
                totals.cache_reports,
                totals.requests,
                totals.positive_reads
            );
        }
        if totals.write_reports > 0 {
            println!(
                "  Input       {} · {} · {} to cache",
                self.status_cell(Cached),
                totals.new_input(),
                totals.writes()
            );
        }
        if let Some(s) = self.bar.sample {
            println!(
                "  Last call   {} in · {} out · {} · {}",
                s.input_tokens,
                s.output_tokens,
                self.status_cell(FiveHour),
                self.status_cell(Week)
            );
        }
        println!("\n  — unavailable    /show permissions    /statusline customize\n");
    }
    pub(super) fn configure_status(
        &mut self,
        arg: &str,
        cancel: &Arc<AtomicBool>,
        color: bool,
    ) -> crate::problem::Result<()> {
        let mut enable_git = false;
        let order = match arg {
            "show" => {
                println!("  Status line  {}", encode(&self.bar.order));
                return Ok(());
            }
            "list" | "help" => {
                for key in Field::ALL {
                    println!("  {:<20} {}", key.id(), key.note());
                }
                return Ok(());
            }
            "" if self.plain => {
                println!("  /statusline list   /statusline show   /statusline reset");
                return Ok(());
            }
            "" => {
                let Some((selection, git_chosen)) =
                    picker::choose(self, cancel, color).map_err(|e| {
                        crate::problem::Problem::io("Cannot open the status line picker", e)
                    })?
                else {
                    return Ok(());
                };
                enable_git = git_chosen;
                selection
            }
            "reset" | "default" => DEFAULT.to_vec(),
            "minimal" => vec![Model],
            "coding" => CODING.to_vec(),
            "usage" => USAGE.to_vec(),
            // "window" is also a field. Only a size or "off" changes the comparison target.
            value
                if value.starts_with("window ")
                    && value[7..]
                        .split_whitespace()
                        .next()
                        .and_then(Field::from)
                        .is_none() =>
            {
                let n = value[7..].trim();
                if n == "off" {
                    self.bar.window = None;
                    println!("  Window target cleared.");
                } else if let Some(size) = n
                    .parse::<u64>()
                    .ok()
                    .filter(|v| (1..=u64::from(u32::MAX)).contains(v))
                {
                    self.bar.window = Some(size);
                    println!("  Comparing the last input to {size} tokens for this chat only.");
                } else {
                    println!("  Use /statusline window N or /statusline window off.");
                }
                return Ok(());
            }
            names => {
                let keys = names.split_whitespace().collect::<Vec<_>>().join(",");
                let Some(order) = decode(&keys) else {
                    println!("  Unknown or repeated field. See /statusline list.");
                    return Ok(());
                };
                order
            }
        };
        if !order.contains(&Git) {
            self.bar.git.clear();
            self.bar.branch = None;
        } else if enable_git && !self.plain && !self.limits.bare {
            self.bar.git.select(
                &self.setup.scope.base,
                &Clock::new(self.limits.clone(), cancel.clone()),
            );
        } else if !self.bar.order.contains(&Git) {
            println!("  Git reads require a local selection in /statusline outside bare mode.");
        }
        self.bar.order = order;
        if !self.bar.requests_quota() {
            self.bar.sample = None;
        }
        if self.plain || self.limits.bare || self.limits.no_history {
            println!("  Status line updated for this chat only.");
        } else if display::save(&self.setup.scope.base, false, &encode(&self.bar.order)).is_err() {
            println!("  Could not save preferences. Status line updated for this chat only.");
        } else {
            println!("  Status line saved.");
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn vocabulary_is_closed_and_ordered() {
        assert_eq!(decode(&encode(Field::ALL)).unwrap(), Field::ALL);
        assert_eq!(decode("off"), Some(Vec::new()));
        for bad in [
            "",
            "model,model-name",
            "git-branch,branch",
            "model,not-known",
            "off,project",
            "model\nproject",
        ] {
            assert!(decode(bad).is_none());
        }
        for i in 0..5 {
            assert_eq!(decode(&encode(preset(i))).unwrap(), preset(i));
        }
    }
}
