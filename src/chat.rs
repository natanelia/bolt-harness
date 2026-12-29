//! One bounded command at a time, with the same grants and verifier as the CLI.
//! No shell or argument-string re-parsing. A prompt is never an approval.
mod branch;
mod checkpoint;
mod checks;
mod completion;
mod confirm;
mod export;
mod learning;
pub(crate) use learning::Opening;
mod login;
mod memory;
mod mentions;
pub(crate) use memory::Memory;
pub(crate) use mentions::sandbox_references;
mod palette;
mod pick;
mod proposal;
mod review;
mod start;
pub(crate) mod statusline;
#[cfg(any(target_os = "macos", test))]
mod update;
mod welcome;
use crate::{
    Command, Setup, dispatch,
    edit::Workspace,
    guidance::Level,
    problem::{Problem, Result, Status, short},
    provider::{Route, chatgpt},
    runtime::{Clock, Limits},
    source::{
        self, Scope,
        scan::{Answer, Cursor, Lookup, Observation, Pin, folder},
    },
    ui::{Ui, printable},
};
use nymcode_core::editor::{Editor, Input};
pub(crate) use nymcode_core::terminal;
pub(crate) use start::Preview;
use std::{
    io::{self, IsTerminal, Write},
    path::PathBuf,
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
};

const GUIDE: &str =
    "  Ask a question or describe a change. You can trust this project once for future chats.
  /permissions  change access    /project PATH  change working folder\n  /untrust      forget saved access for this project
  /statusline   customize the bottom bar        /status  usage and limits
  /cache [auto|prefix]   see reuse or choose ChatGPT cache boundaries
  /login        ChatGPT or Amazon Bedrock       /login status  check locally
  /bedrock      AWS profile or API key          /openai  sign in with ChatGPT
  /logout       remove the Bedrock sign-in
  /read PATH    approve one file for reading     /file PATH    allow private editing
  /context DIR  approve a read-only code tree    /scope DIR    allow private edits
  /glob PATTERN filter trees by path or filename (repeat to include more patterns)
  /pick PATH or /pick a.py:2,b.py:5-7  narrow one tree and pin the selected files
  /pick matches   select all matching lines from the last tree search
  /create PATH  allow one new private file       /focus PATH,…  opening excerpts
  /focus src/a.py:30-40,src/b.py:7              exact opening lines
  /focus-query TEXT    preselect a search for the next task (up to four, no text clears)
  /delete PATH  allow private removal only       checkout stays untouched
  /follow [ID]  re-read citations on next turn   /follow clear  drop this selection
  /clear        clear the selection              /show         permissions and model
  /contract PATH  choose JSON examples           /test PATH    choose failing test
  /witness      inspect a missing expectation    /expect JSON  supply its after value
  /regression PATH  add a required test          /checks       show acceptance inputs
  /fail-fast on|off|retry  stop at a failing file · retry runs it first after an edit
  /checks clear  reset future checks             /preview [ID] inspect publication impact
  /files        list names in one tree           /more         next page
  /find TEXT    local literal search            /view PATH    local excerpt
  /find-all [\"tax\",\"rate\"]    group searches · --parallel to recheck · --live for one pass
  /find @../lib rate   search another folder locally (Sandboxed)
  @../app/cart.py:3-7  include lines in the first model request (Sandboxed)
  /view PATH:2,40-46   read exact lines together (up to eight ranges, 12 KiB total)
  /require      keep last live scan              /require clear  drop chat requirements
  /ask GOAL     require read-only access          /fix GOAL     request a change
  /skill PATH   select advisory SKILL.md         /skills clear
  /extension PATH  add a read-only tool pack     /extensions clear
  /code-mode on|off  read-only programs          /addons       show · clear to remove
  /tools        list selected add-ons and extension tool names locally
  /mcp [clear]       show or drop the launcher-selected MCP tool
  /sessions [N] list saved sessions             /session      show the current one
  /session new  save future tasks               /session close    detach
  /session 1    inspect row 1                    /session open 1   start a fresh chat there
  /tasks        recent tasks                     /review [ID]  inspect results and diff
  /accept [ID]  /revise [ID]  /reject [ID]       review and record one local decision
  /export DIR   export a verified patch and inverse or a private sandbox diff after review
  /history [ID] retained revisions              /resume ID    continue unfinished work
  /fork [ID]    start from a retained patch     /rewind rN    choose a previous patch
  /base         select the working view         /why [ID]     guidance, evidence and timing
  /suggest ID   show reviewed suggestion         /forget ID    revoke a suggestion
  /stop         cancel active work
  /learning [auto|off|reset]   manage local routines for repeated questions
  /help-level auto|minimal|guided                /forget       clear chat memory
  /edit         recall previous input            /exit         leave NymCode";

struct Session {
    permissions: u8,
    chatgpt_route: (Option<String>, Option<String>),
    memory: Memory,
    bar: statusline::Bar,
    setup: Setup,
    state: Option<PathBuf>,
    limits: Limits,
    plain: bool,
    last: Option<String>,
    session_page: Vec<String>,
    reviewed_last: bool,
    cursor: Option<Cursor>,
    last_scan: Option<Observation>,
    last_folder: Option<folder::Proof>,
    required: Vec<Pin>,
    question: Option<String>,
    unfinished_confirmation: bool,
}
enum Action {
    Done,
    Permissions,
    Project(PathBuf),
    Checkpoint(Option<String>),
    Sessions(u8),
    Start(String, confirm::Mode),
    Goal(Box<crate::agent::Request>),
    Command(Box<Command>),
    Lookup(Lookup),
    Folder(String, Vec<String>, Option<folder::Proof>, bool),
    Login(login::Request),
    Pick(String, Option<Observation>),
    Witness(PathBuf),
    Export(String, PathBuf),
    Decide(String, crate::Judgment),
}
fn split(line: &str) -> (&str, &str) {
    let line = line.trim();
    if !line.starts_with('/') {
        return ("ask", line);
    }
    let (verb, rest) = line[1..]
        .split_once(char::is_whitespace)
        .unwrap_or((&line[1..], ""));
    (verb, rest.trim())
}

// Plain terminals submit one line at a time. The editor also accepts
// several literal lines as a single request. Neither path runs the text.
fn local_queries(op: &str, arg: &str) -> Result<Vec<String>> {
    let queries = if op == "find-all" {
        serde_json::from_str::<Vec<String>>(arg)
            .map_err(|_| Problem::blocked(r#"Use /find-all ["literal", "another literal"]."#))?
    } else {
        // Stop at the first over-limit member, even for a large paste.
        arg.lines().take(5).map(str::to_owned).collect()
    };
    crate::edit::validate_literals(&queries)?;
    Ok(queries)
}

impl Session {
    fn new(setup: Setup, state: Option<PathBuf>, limits: Limits, plain: bool) -> Self {
        Self {
            permissions: 0,
            chatgpt_route: if matches!(setup.provider, Route::ChatGpt) {
                (setup.account.clone(), setup.model.clone())
            } else {
                (None, None)
            },
            memory: Memory::default(),
            bar: statusline::Bar::open(&setup.scope.base, limits.bare || limits.no_history, plain),
            setup,
            state,
            limits,
            plain,
            last: None,
            session_page: Vec::new(),
            reviewed_last: false,
            cursor: None,
            last_scan: None,
            last_folder: None,
            required: vec![],
            question: None,
            unfinished_confirmation: false,
        }
    }

    // This describes only the requested route. Do not open the vault or
    // contact the provider while setting up or reviewing a selection.
    fn profile(&self) -> Result<Option<String>> {
        if matches!(self.setup.provider, Route::ChatGpt) {
            let profile = self.limits.account(self.setup.account.as_deref()).ok();
            let model = self
                .setup
                .model
                .as_deref()
                .unwrap_or(chatgpt::DEFAULT_MODEL);
            // Validate the requested model even when bare mode has no account.
            chatgpt::validate(profile.unwrap_or("default"), model)?;
            Ok(Some(match profile {
                Some(alias) => {
                    format!("  Profile    {alias} · requested model {model} · login unchecked")
                }
                None => String::from("  Profile    none · --bare requires --account for ChatGPT"),
            }))
        } else if self.setup.account.is_some() {
            Err(Problem::blocked("--account is only for ChatGPT."))
        } else {
            Ok(None)
        }
    }

    fn selection_changed(&mut self) {
        self.memory.clear();
        if self.permissions != b'r' {
            self.permissions = 0;
        }
    }

    fn permission_label(&self) -> &'static str {
        match self.permissions {
            b'y' => "Trusted",
            b's' => "Sandboxed",
            b'f' => "Full access",
            b'r' => "Read only",
            _ => "No files selected",
        }
    }
    fn show(&self) {
        let setup = &self.setup;
        let grants = setup.scope.grant.summary();
        let base = printable(&setup.scope.base.to_string_lossy());
        println!(
            "  Root       {base}\n  Provider   {}  ·  {}  ·  {}\n  Limits     {}",
            setup.provider.name(),
            printable(setup.model.as_deref().unwrap_or("default")),
            if self.limits.bare
                && setup.account.is_none()
                && matches!(setup.provider, Route::ChatGpt)
            {
                "no account selected"
            } else if matches!(setup.provider, Route::Bedrock) && !setup.allow_metered {
                "signed out · /login bedrock"
            } else if setup.local_profile.is_some() {
                "selected local model peer · no metered dispatch"
            } else if setup.bedrock_cache {
                "AWS estimate · default-TTL cache checkpoint · invoice unknown"
            } else if setup.bedrock_budget.is_some() {
                "shared local AWS estimate · invoice unknown"
            } else if setup.allow_metered {
                "metered AWS charges · no dollar ceiling"
            } else {
                "account quota may apply"
            },
            self.limits.display(false)
        );
        if self.memory.prefix_cache {
            println!("  Cache      Explicit prefix for project chat · writes can cost more");
        }
        if let Some(id) = &setup.session {
            println!("  Session    {id} · task references only");
        }
        if let Some(mib) = self.limits.pool_mib {
            println!("  Shared     {mib} MiB requested across participating tasks");
        }
        println!("  Help       {}", self.limits.help_level.label());
        if let Some(summary) = setup.addons.summary() {
            println!("{summary}");
        }
        for (mode, p) in grants.iter().take(12) {
            println!("  {mode:<10} {}", printable(p));
        }
        for pattern in setup.scope.grant.globs.iter().take(8) {
            println!("  Glob       {}", printable(pattern));
        }
        if grants.len() > 12 {
            println!("  … and {} more grants", grants.len() - 12);
        }
        if setup.scope.pins.len() != 0 {
            println!(
                "  Required   {} earlier scans must match before a task can start",
                setup.scope.pins.len()
            );
        }
        for pin in &self.required {
            println!(
                "  Require    {} · {} · {}",
                if pin.directory { "tree" } else { "file" },
                printable(&pin.path),
                short(&pin.revision)
            );
        }
        if grants.is_empty() {
            if self.permissions != 0 && self.offer_preview("") {
                println!(
                    "  Permissions  {} · /permissions to change",
                    self.permission_label()
                );
            } else if self.offer_preview("") {
                println!("  No files selected. Describe a task to use this project.");
            } else {
                println!("  No files selected. Start with /read PATH or /context DIR.");
            }
        } else if grants
            .iter()
            .any(|(kind, _)| matches!(*kind, "edit" | "edit tree" | "create" | "delete"))
        {
            println!(
                "  Describe what you need. Changes stay private. Use /ask for read-only access."
            );
        }
        if let Some(id) = &setup.follow {
            println!(
                "  Follow     {} · next turn · fresh excerpts only",
                printable(id)
            );
        }
        if let Some(file) = &setup.focus {
            println!("  Focus      {}", printable(file));
        }
        if !setup.focus_queries.is_empty() {
            println!(
                "  Focus      {} literal searches · next task only · terms and matching excerpts go to the selected provider",
                setup.focus_queries.len()
            );
        }
        if !grants.is_empty() && setup.scope.test.is_none() && setup.scope.contract.is_none() {
            println!("  Checks     None selected · patches will be unverified");
        }
        if self.limits.fail_fast {
            println!(
                "  Fail fast  on for /fix · needs /test and /regression · full group required for a pass"
            );
            if self.limits.retry_first {
                println!(
                    "  Test order  retry the failed regression first on the next private edit"
                );
            }
        }
        if let Some(file) = &setup.scope.test {
            println!("  Test       {}", printable(file));
            for item in &setup.scope.regressions {
                println!("  Required   {}", printable(item));
            }
        }
        if let Some(file) = &setup.scope.contract {
            println!("  Contract   {}", printable(&file.to_string_lossy()));
            if setup.scope.expect.is_some() {
                println!(
                    "  Witness    answer selected for the next /fix · /expect clear discards it"
                );
            } else if self.question.is_some() {
                println!("  Witness    waiting for /expect JSON");
            }
        }
        if let Some(task) = &setup.scope.fork {
            println!(
                "  Fork       {} · {}",
                printable(task),
                printable(setup.scope.at.as_deref().unwrap_or("latest"))
            );
        }
        if let Some(task) = &setup.scope.from {
            println!("  Continue   {}", printable(task));
        }
    }
    fn cache_command(&mut self, arg: &str, clock: &Clock) -> Result<()> {
        let direct = matches!(self.setup.provider, Route::ChatGpt);
        let model = self
            .setup
            .model
            .as_deref()
            .unwrap_or(chatgpt::DEFAULT_MODEL);
        let available = direct
            && chatgpt::supports_prefix(model)
            && !self.limits.bare
            && !self.limits.no_history
            && !self.setup.addons.uses_mcp();
        match arg {
            "" => {}
            "auto" | "prefix" if !available => {
                return Err(Problem::blocked(
                    "This route has no ChatGPT prefix controls. Use /cache to see reported usage.",
                ));
            }
            "auto" | "prefix" => {
                let prefix = arg == "prefix";
                if prefix && self.lookup_access(clock)?.is_none() {
                    return Err(Problem::blocked(
                        "Choose /permissions for this project before enabling prefix caching.",
                    ));
                }
                if prefix != self.memory.prefix_cache {
                    // Never compare a learned saving across different write policies.
                    self.memory.learning.forget();
                    self.memory.prefix_cache = prefix;
                }
            }
            _ => {
                return Err(Problem::blocked(
                    "Use /cache, /cache auto or /cache prefix.",
                ));
            }
        }
        println!("  This chat  {}", self.bar.cache_summary());
        if available {
            let current = if self.memory.prefix_cache {
                "prefix"
            } else {
                "auto"
            };
            println!("  ChatGPT project chat · {current}");
            println!("  /cache auto    Let the service choose.");
            println!(
                "  /cache prefix  Reuse policy and request. Writes can cost more, hits are uncertain."
            );
        }
        Ok(())
    }

    fn review_id(&self, arg: &str) -> Result<String> {
        if arg.is_empty()
            && self.permissions == b's'
            && let Some(draft) = &self.memory.draft
        {
            return self.select_id(&draft.task);
        }
        self.select_id(arg)
    }

    fn select_id(&self, id: &str) -> Result<String> {
        let id = if id.is_empty() {
            self.last.as_deref().unwrap_or("")
        } else {
            id
        };
        if !crate::problem::valid_hex(id, 32) {
            return Err(Problem::blocked("Select a full task ID from /tasks."));
        }
        Ok(id.into())
    }
    fn parse(&mut self, op: &str, arg: &str, ordinary: bool) -> Result<Action> {
        let (op, arg) = if arg.is_empty() && matches!(op, "bedrock" | "openai") {
            ("login", op)
        } else {
            (op, arg)
        };
        if matches!(op, "project" | "permissions" | "untrust" | "login") {
            // A newly granted project, even with the same permission, starts
            // with a fresh comparison. The model prefix is independent.
            self.last_scan = None;
            self.cursor = None;
        }
        if op == "session" {
            return self.history_action(arg);
        }
        if op == "sessions" {
            let limit = if arg.is_empty() {
                10
            } else {
                arg.parse().map_err(|_| {
                    Problem::blocked("Use /sessions or /sessions N for 1 to 50 rows.")
                })?
            };
            return Ok(Action::Sessions(limit));
        }
        if op == "project" && !arg.is_empty() {
            return Ok(Action::Project(PathBuf::from(arg)));
        }
        if op == "permissions" && arg.is_empty() {
            return Ok(Action::Permissions);
        }
        if op == "untrust" && arg.is_empty() {
            self.permissions = 0;
            self.memory.clear();
            if crate::store::trust::revoke(self.state.as_deref(), &self.setup.scope.base)? {
                println!("  Project trust removed.");
            } else {
                println!("  No saved trust for this project.");
            }
            return Ok(Action::Done);
        }
        if op == "login" {
            return Ok(Action::Login(login::Request::parse(arg)?));
        }
        if op == "logout"
            && (arg == "bedrock"
                || (arg.is_empty() && matches!(self.setup.provider, Route::Bedrock)))
        {
            return Ok(Action::Login(login::Request::Disconnect {
                all: !arg.is_empty(),
            }));
        }
        if op == "logout" {
            return Err(Problem::blocked(
                "Use /logout bedrock to remove a saved AWS sign-in. For ChatGPT, run nymcode logout outside chat.",
            ));
        }
        if arg.is_empty() && matches!(op, "tools" | "addons" | "skills" | "extensions" | "mcp") {
            let listing =
                self.setup
                    .addons
                    .listing(&self.setup.scope.base, &self.limits, op == "tools")?;
            println!("{listing}");
            return Ok(Action::Done);
        }
        let matches = if op == "pick" && arg == "matches" {
            self.last_scan.take()
        } else {
            None
        };
        // A continuation must not cross a selection or branch transition.
        // Consume it before dispatch so any error also clears it.
        if matches!(
            op,
            "read"
                | "file"
                | "context"
                | "scope"
                | "create"
                | "delete"
                | "glob"
                | "clear"
                | "base"
                | "resume"
                | "fork"
                | "rewind"
                | "forget"
                | "view"
                | "find"
                | "find-all"
                | "pick"
                | "fix"
                | "ask"
        ) {
            self.cursor = None;
            if !matches!(op, "view" | "find" | "find-all") || arg.is_empty() {
                self.last_scan = None;
            }
        }
        let mut setup = self.setup.clone();
        // A missing expectation is a developer decision. Copy it to a
        // single submission only, even when the task fails before dispatch.
        if matches!(
            op,
            "ask" | "fix" | "clear" | "base" | "resume" | "fork" | "rewind"
        ) {
            self.question = None;
            self.setup.scope.expect = None;
        }
        let command = match op {
            "help" if !self.plain && arg.is_empty() => {
                self.quick_help();
                return Ok(Action::Done);
            }
            "help" => {
                println!("{GUIDE}");
                if !self.plain {
                    println!("  Ctrl+J        add another search term before submitting /find");
                }
                return Ok(Action::Done);
            }
            "require" if arg == "clear" => {
                self.required.clear();
                println!("  Chat scan requirements cleared. Startup conditions still apply.");
                self.show();
                return Ok(Action::Done);
            }
            "require" if arg.is_empty() => {
                let scan = self.last_scan.as_ref().ok_or_else(|| Problem::blocked(
                    "First use /view or /find with one live source grant. A private view cannot be a live requirement.",
                ))?;
                let scan = scan.pin();
                if !self.required.contains(scan) {
                    for pin in self.required.iter().chain(std::iter::once(scan)) {
                        setup.scope.pins.require(pin)?;
                    }
                    self.required.push(scan.clone());
                }
                println!(
                    "  Later tasks must match this scan. Use /require clear to remove chat requirements."
                );
                self.show();
                return Ok(Action::Done);
            }
            "skill" | "skills" | "extension" | "extensions" | "code-mode" | "addons" | "mcp" => {
                self.setup
                    .addons
                    .update(op, arg, &setup.scope.base, &self.limits)?;
                if setup.addons != self.setup.addons {
                    self.selection_changed();
                }
                println!(
                    "{}",
                    self.setup
                        .addons
                        .summary()
                        .as_deref()
                        .unwrap_or("  No add-ons selected.")
                );
                return Ok(Action::Done);
            }
            "show" => {
                // A requested preview must not present stale add-ons as still available.
                drop(
                    self.setup
                        .addons
                        .load(&self.setup.scope.base, &self.limits)?,
                );
                if let Some(profile) = self.profile()? {
                    println!("{profile}");
                }
                self.show();
                return Ok(Action::Done);
            }
            "learning" => {
                println!("  {}", self.memory.learning.command(arg)?);
                return Ok(Action::Done);
            }
            "help-level" => {
                self.limits.help_level = match arg {
                    "guided" => Level::Guided,
                    "auto" => Level::Auto,
                    "minimal" => Level::Minimal,
                    _ => return Err(Problem::blocked("Use /help-level auto, minimal or guided.")),
                };
                self.memory.learning.forget();
                println!(
                    "  Help · {} · no additional model requests",
                    self.limits.help_level.label()
                );
                return Ok(Action::Done);
            }
            "stop" => {
                println!("  No active task.");
                return Ok(Action::Done);
            }
            "fail-fast" => {
                self.limits.fail_fast = match arg {
                    "on" | "retry" => true,
                    "off" => false,
                    _ => {
                        return Err(Problem::blocked(
                            "Use /fail-fast on, /fail-fast off or /fail-fast retry.",
                        ));
                    }
                };
                self.limits.retry_first = arg == "retry";
                if self.limits.fail_fast {
                    self.show();
                } else {
                    println!("  Fail fast  off · run the full test group");
                }
                return Ok(Action::Done);
            }
            "witness" if arg.is_empty() => {
                self.question = None;
                if setup.scope.expect.is_some() {
                    return Err(Problem::blocked(
                        "An answer is pending. Use /expect clear before reviewing another witness.",
                    ));
                }
                let path = setup
                    .scope
                    .contract
                    .ok_or_else(|| Problem::blocked("Use /contract PATH before /witness."))?;
                return Ok(Action::Witness(path));
            }
            "expect" => {
                if arg == "clear" {
                    self.question = None;
                    self.setup.scope.expect = None;
                    println!("  Pending witness and answer cleared.");
                } else {
                    let id = self.question.as_deref().ok_or_else(|| {
                        Problem::blocked(
                            "Use /witness to review the missing expectation before /expect JSON.",
                        )
                    })?;
                    let value = crate::contract::witness::answer(arg)?;
                    self.setup.scope.expect = Some(format!("{id}={value}"));
                    self.question = None;
                    println!(
                        "  Answer selected for one submission. The next /fix rechecks the contract. No task has run."
                    );
                }
                return Ok(Action::Done);
            }
            "checks" if arg.is_empty() || arg == "clear" => {
                if arg == "clear" {
                    self.question = None;
                    self.setup.scope.clear_checks();
                }
                self.show();
                return Ok(Action::Done);
            }
            "test" | "regression" | "contract" => {
                self.setup.scope.configure(op, arg)?;
                self.show();
                println!("  Future changes use these inputs. No check has run.");
                return Ok(Action::Done);
            }
            "clear" if arg.is_empty() => {
                self.setup.scope.clear_checks();
                self.setup.scope.grant = Default::default();
                if self.setup.addons.pinned().is_some() {
                    self.selection_changed();
                }
                self.setup.addons = Default::default();
                self.required.clear();
                self.setup.focus = None;
                self.setup.focus_queries.clear();
                self.setup.follow = None;
                self.setup.scope.from = None;
                self.setup.scope.fork = None;
                self.setup.scope.at = None;
                println!(
                    "  Source selection cleared. Checks, add-ons and branch selection cleared for future tasks."
                );
                return Ok(Action::Done);
            }
            "read" | "file" | "context" | "scope" | "create" | "delete" | "glob" => {
                setup.scope.grant.add(op, arg)?;
                setup.scope.pinned()?;
                self.setup.scope.grant = setup.scope.grant;
                self.show();
                return Ok(Action::Done);
            }
            "follow" => {
                if arg == "clear" {
                    self.setup.follow = None;
                } else {
                    if setup.focus.is_some()
                        || !setup.focus_queries.is_empty()
                        || setup.scope.from.is_some()
                        || setup.scope.fork.is_some()
                    {
                        return Err(Problem::blocked(
                            "Clear /focus or /focus-query and select /base before following an answer.",
                        ));
                    }
                    self.setup.follow = Some(self.select_id(arg)?);
                }
                self.show();
                return Ok(Action::Done);
            }
            "focus-query" => {
                if arg.is_empty() {
                    self.setup.focus_queries.clear();
                } else {
                    if setup.focus.is_some() || setup.follow.is_some() {
                        return Err(Problem::blocked(
                            "Clear /focus or /follow before selecting search terms.",
                        ));
                    }
                    setup.focus_queries.push(arg.into());
                    crate::edit::validate_literals(&setup.focus_queries)?;
                    self.setup.focus_queries = setup.focus_queries;
                }
                self.show();
                return Ok(Action::Done);
            }
            "focus" => {
                if !arg.is_empty() {
                    if !setup.focus_queries.is_empty() {
                        return Err(Problem::blocked(
                            "Use /focus-query alone to clear preselected searches.",
                        ));
                    }
                    if setup.follow.is_some() {
                        return Err(Problem::blocked(
                            "Use /follow clear before selecting a focus.",
                        ));
                    }
                    crate::edit::Focus::parse(arg)?;
                }
                self.setup.focus = (!arg.is_empty()).then(|| arg.into());
                self.show();
                return Ok(Action::Done);
            }
            "pick" if arg == "matches" => {
                let prior = matches.ok_or_else(|| {
                    Problem::blocked("First use /find or /find-all with one live tree selected.")
                })?;
                return Ok(Action::Pick(prior.selection()?.to_string(), Some(prior)));
            }
            "pick" => return Ok(Action::Pick(arg.into(), None)),
            "files" if arg.is_empty() => return Ok(Action::Lookup(Lookup::Files)),
            "find" | "find-all" => {
                let previous = self.last_folder.take();
                // Only the grouped form accepts an option. In /find a
                // leading dash is always part of the literal search.
                let (mut parallel, mut live, mut arg) = (false, false, arg);
                if op == "find-all" {
                    for _ in 0..2 {
                        if !parallel && let Some(rest) = arg.strip_prefix("--parallel ") {
                            parallel = true;
                            arg = rest.trim_start();
                        } else if !live && let Some(rest) = arg.strip_prefix("--live ") {
                            live = true;
                            arg = rest.trim_start();
                        } else {
                            break;
                        }
                    }
                }
                if let Some((folder, words)) =
                    mentions::folder_search(arg).inspect_err(|_| self.last_scan = None)?
                {
                    self.last_scan = None;
                    if live {
                        return Err(Problem::blocked(
                            "Use --live in the selected project root. Omit it to search another folder.",
                        ));
                    }
                    if self.permissions != b's' {
                        return Err(Problem::blocked(
                            "Choose Sandboxed in /permissions to search another folder.",
                        ));
                    }
                    return Ok(Action::Folder(
                        folder.into(),
                        local_queries(op, words)?,
                        previous,
                        parallel,
                    ));
                }
                // Consume the previous observation on a malformed request too.
                let queries = match local_queries(op, arg) {
                    Ok(q) => q,
                    Err(e) => {
                        self.last_scan = None;
                        return Err(e);
                    }
                };
                return Ok(Action::Lookup(Lookup::Find {
                    queries,
                    parallel,
                    live,
                }));
            }
            "view" if !arg.is_empty() => return Ok(Action::Lookup(Lookup::View(arg.into()))),
            "more" if arg.is_empty() => {
                let cursor = self
                    .cursor
                    .take()
                    .ok_or_else(|| Problem::partial("No next page. Start a fresh /view PATH."))?;
                return Ok(Action::Lookup(Lookup::More(cursor)));
            }
            "suggest" => Command::Learn(crate::store::learn::Learn::Show {
                id: self.select_id(arg)?,
            }),
            "forget" => Command::Learn(crate::store::learn::Learn::Revert {
                id: self.select_id(arg)?,
            }),
            "history" => Command::Revisions {
                id: self.select_id(arg)?,
                at: None,
            },
            "base" if arg.is_empty() => {
                self.setup.scope.fork = None;
                self.setup.scope.at = None;
                self.setup.scope.from = None;
                if self.permissions == b's' {
                    self.memory.leave_live();
                    println!("  Starting from disk. Private edits remain in /tasks.");
                } else {
                    println!("  Next /fix starts from the working view. No files changed.");
                }
                return Ok(Action::Done);
            }
            "resume" | "fork" | "rewind" => {
                if setup.follow.is_some() {
                    return Err(Problem::blocked(
                        "Use /follow clear before selecting a branch.",
                    ));
                }
                let (task, at) = if op == "rewind" {
                    let (which, revision) = arg.split_once(' ').unwrap_or(("", arg));
                    (self.select_id(which)?, Some(revision))
                } else {
                    (self.select_id(arg)?, None)
                };
                let db = crate::store::Store::open(self.state.as_deref(), None, false)?;
                let history = db.history(&task, at)?;
                if history.receipt.outstanding() || history.receipt.status == Status::Unresolved {
                    return Err(Problem::recovery(
                        "Unresolved effect. Branch selection blocked.",
                    ));
                }
                if op == "resume" && history.receipt.status == Status::Verified {
                    return Err(Problem::blocked(
                        "This patch already passed. Use /fork for a new goal.",
                    ));
                }
                let row = history.chosen()?;
                let grant = self.setup.scope.pinned()?;
                self.limits
                    .permit(Some(&self.setup.scope.base), &[crate::policy::Right::Read])?;
                let (current, _) = Scope::seal(&self.setup.scope.base, &grant)?;
                if current != *history.receipt.scope {
                    return Err(Problem::stale(
                        "Repeat the same project selection before choosing a revision.",
                    ));
                }
                history.receipt.current()?;
                self.setup.scope.from = (op == "resume").then(|| task.clone());
                self.setup.scope.fork = (op != "resume").then(|| task.clone());
                self.setup.scope.at = (op != "resume").then(|| row.revision.clone());
                self.last = Some(task.clone());
                println!(
                    "  Selected {task} · r{} · {}. Next /fix revalidates grants and checks. /base clears selection.",
                    row.index, row.revision
                );
                return Ok(Action::Done);
            }
            "export" => {
                if arg.is_empty() || arg.chars().any(char::is_control) {
                    return Err(Problem::blocked(
                        "Use /export DIR with a new directory outside the project.",
                    ));
                }
                // An explicit /review ID selects that exact package. After
                // a question or a failed turn, default to the active draft.
                let task = if self.reviewed_last {
                    self.select_id("")?
                } else {
                    self.review_id("")?
                };
                return Ok(Action::Export(task, PathBuf::from(arg)));
            }
            "tasks" => Command::Tasks { limit: 10 },
            "doctor" => Command::Doctor {
                live: false,
                probe_local: None,
                probe_chatgpt: None,
                probe_guest: None,
            },
            "preview" => Command::Apply(crate::store::Apply::preview(self.select_id(arg)?)),
            "accept" | "reject" | "revise" => {
                if op != "accept" {
                    self.memory.learning.forget();
                }
                let action = match op {
                    "accept" => crate::Judgment::Accept,
                    "revise" => crate::Judgment::Revise,
                    _ => crate::Judgment::Reject,
                };
                return Ok(Action::Decide(self.select_id(arg)?, action));
            }
            "review" => Command::Review {
                id: self.review_id(arg)?,
                record: None,
                revision: None,
                review_ms: None,
            },
            "why" | "explain" => Command::Explain {
                id: self.select_id(arg)?,
            },
            "ask" | "fix" if !arg.is_empty() => {
                if setup.scope.grant.no_paths() {
                    return Err(Problem::blocked(
                        "Select project files with /read or /file, or describe the task without a command for a preview.",
                    ));
                }
                for pin in &self.required {
                    setup.scope.pins.require(pin)?;
                }
                // A follow reference and preselected searches are for one
                // submission, even if dispatch fails.
                self.setup.follow = None;
                self.setup.focus_queries.clear();
                if self.permissions == b'r' {
                    if op == "fix" {
                        return Err(Problem::blocked(
                            "Read only. Use /permissions to change permissions.",
                        ));
                    }
                    setup.scope.grant.restrict();
                }
                if ordinary
                    && !setup.scope.grant.readonly()
                    && self.limits.chat_can_edit(
                        &setup.scope.base,
                        setup.scope.contract.is_some() || setup.scope.test.is_some(),
                    )?
                {
                    let repair = setup.scope.from.is_some()
                        || setup.scope.fork.is_some()
                        || setup.explain_change
                        || self.limits.retry_first;
                    let intent = if repair { "fix" } else { "chat" };
                    return Ok(Action::Goal(Box::new(
                        setup.request(intent, arg.to_owned()),
                    )));
                }
                if op == "ask" || self.permissions == b'r' {
                    setup.explain_change = false;
                    setup.scope.clear_checks();
                    setup.scope.from = None;
                    setup.scope.fork = None;
                    setup.scope.at = None;
                    Command::Ask(crate::Task {
                        goal: arg.to_owned(),
                        setup,
                    })
                } else {
                    Command::Fix(crate::Task {
                        goal: arg.to_owned(),
                        setup,
                    })
                }
            }
            _ => {
                return Err(Problem::blocked(
                    "Unknown command or missing argument. Use /help.",
                ));
            }
        };
        Ok(Action::Command(Box::new(command)))
    }
    // Never authorize a new root or live read using only the displayed choice.
    fn full_access(&self, clock: &Clock) -> Result<crate::store::trust::Access> {
        crate::host::allowed(clock)?;
        if self.permissions != b'f' || !self.offer_preview("") {
            return Err(Problem::blocked("Set Full access with /permissions first."));
        }
        let access =
            crate::store::trust::Access::inspect(&self.setup, self.state.as_deref(), clock)?;
        if access.permissions != b'f' || !access.trusted() || access.token() != self.memory.grant()
        {
            return Err(Problem::blocked(
                "Full access has expired. Check /permissions.",
            ));
        }
        clock.admit_controller(false)?;
        access.guard()?;
        Ok(access)
    }

    /// Resolve this terminal's existing project grant for local source tools.
    /// A path in scrollback, a previous answer or a saved choice from a
    /// different terminal cannot expand an explicit selection.
    fn lookup_access(&self, clock: &Clock) -> Result<Option<crate::store::trust::Access>> {
        if !self.offer_preview("") || self.memory.grant().is_none() {
            return Ok(None);
        }
        let access =
            crate::store::trust::Access::inspect(&self.setup, self.state.as_deref(), clock)?;
        if !access.trusted()
            || access.permissions != self.permissions
            || access.token() != self.memory.grant()
        {
            return Err(Problem::blocked(
                "Project access changed. Check /permissions before reading files.",
            ));
        }
        Ok(Some(access))
    }

    fn change_project(
        &mut self,
        path: &std::path::Path,
        clock: &Clock,
        ui: &mut Ui,
    ) -> Result<Status> {
        if self.setup.session.is_some() {
            return Err(Problem::blocked(
                "This checkpoint belongs to the current project. Use absolute paths for other folders.",
            ));
        }
        let access = self.full_access(clock)?;
        clock
            .limits
            .permit(Some(path), &[crate::policy::Right::Read])?;
        let (path, _) = source::root(path)?;
        access.guard()?;
        clock.guard()?;
        self.setup.scope.base = path;
        self.session_page.clear();
        self.last = None;
        self.cursor = None;
        self.last_scan = None;
        self.permissions = 0;
        self.memory.clear();
        self.bar = statusline::Bar::open(
            &self.setup.scope.base,
            self.limits.bare || self.limits.no_history,
            self.plain,
        );
        ui.answer(
            "Folder changed. Check permissions on your next request.",
            serde_json::json!({}),
        )
    }

    fn local_folder(
        &mut self,
        name: &str,
        queries: &[String],
        previous: Option<folder::Proof>,
        parallel: bool,
        ui: &mut Ui,
        clock: &Clock,
    ) -> Result<Status> {
        clock
            .limits
            .permit(Some(&self.setup.scope.base), &[crate::policy::Right::Read])?;
        let access = self
            .lookup_access(clock)?
            .ok_or_else(|| Problem::blocked("Sandboxed access expired. Check /permissions."))?;
        let (proof, result) = folder::find(
            &access,
            clock,
            name,
            queries,
            folder::View::Local { parallel },
            previous.as_slice(),
        )?;
        crate::sandbox::check(&access, clock)?;
        let status = result.local(name, ui)?;
        self.last_folder = Some(proof);
        Ok(status)
    }

    fn lookup(
        &self,
        request: Lookup,
        ui: &mut Ui,
        clock: &Clock,
        recent: Option<&Observation>,
    ) -> Result<Answer> {
        clock
            .limits
            .permit(Some(&self.setup.scope.base), &[crate::policy::Right::Read])?;
        clock.guard()?;
        if let Lookup::View(name) = &request
            && self.permissions == b's'
        {
            crate::sandbox::allowed(clock)?;
            let access = self
                .lookup_access(clock)?
                .ok_or_else(|| Problem::blocked("Sandboxed access expired. Check /permissions."))?;
            access.current(clock)?;
            let range = mentions::preview_range(name)?;
            let result = crate::sandbox::preview(&access, &range, clock)?;
            access.current(clock)?;
            let mut text = String::new();
            if self.memory.draft.is_some() {
                text.push_str("On disk · /review for the private diff\n");
            }
            text.push_str(result["text"].as_str().unwrap_or_default());
            if result["more"] == true && range.end == 0 {
                if result["directory"] == true {
                    text.push_str("… More names. Select a folder or file.");
                } else {
                    text.push_str("… Preview shortened. Use /view PATH:START-END.");
                }
            }
            return Ok(Answer {
                status: ui.answer(&text, result)?,
                cursor: None,
                scan: None,
            });
        }
        if let Lookup::View(name) = &request
            && self.permissions == b'f'
            && self.offer_preview("")
            && (std::path::Path::new(name).is_absolute()
                || name.starts_with("~/")
                || name.starts_with("../"))
        {
            let access = self.full_access(clock)?;
            let result = crate::host::Reads::default().inspect(&access.project, name, 1, 0, "")?;
            access.guard()?;
            clock.guard()?;
            let mut text = result["text"].as_str().unwrap_or_default().to_owned();
            if result["more"] == true {
                text.push_str("… Preview shortened. Ask for a specific range.");
            }
            return Ok(Answer {
                status: ui.answer(&text, result)?,
                cursor: None,
                scan: None,
            });
        }
        let mut grant = self.setup.scope.grant.clone();
        let access = self.lookup_access(clock)?;
        if access.is_some() {
            grant.add("context", ".")?;
        }
        let selected = self
            .setup
            .scope
            .from
            .as_ref()
            .or(self.setup.scope.fork.as_ref());
        if selected.is_none() && grant.no_paths() && !request.is_listing() {
            return Err(Problem::blocked(
                "No source files selected. Use /permissions for this project or /read PATH for one file.",
            ));
        }
        if request.is_listing() {
            if selected.is_some() {
                return Err(Problem::blocked(
                    "Use /files on the live tree. Clear the selected private revision first.",
                ));
            }
            grant.restrict();
            return request.listing(&self.setup.scope.base, &grant, ui, clock, access.as_ref());
        }
        if selected.is_none() {
            grant.restrict();
            if let Some(result) = request.live(
                &self.setup.scope.base,
                &grant,
                ui,
                clock,
                recent,
                access.as_ref(),
            ) {
                return result;
            }
            if access.is_some() {
                return Err(Problem::blocked(
                    "Choose an eligible source path inside this project.",
                ));
            }
        } else {
            grant = self.setup.scope.pinned()?;
        }
        if matches!(
            request,
            Lookup::Find { parallel: true, .. } | Lookup::Find { live: true, .. }
        ) {
            return Err(Problem::blocked(
                "Use --parallel or --live with a single /context . or /scope . selection.",
            ));
        }
        // Live scans and name listings admit themselves. This branch
        // reconstructs a bounded selection or private revision instead.
        clock.admit_controller(false)?;
        let (scope, base) = Scope::seal(&self.setup.scope.base, &grant)?;
        let scope = Arc::new(scope);
        let mut workspace = Workspace::new(scope.clone(), base);
        if let Some(id) = selected {
            let db = crate::store::Store::open(self.state.as_deref(), None, false)?;
            let history = db.history(id, self.setup.scope.at.as_deref())?;
            if history.receipt.scope != scope {
                return Err(Problem::stale(
                    "Selected inputs or permissions have changed.",
                ));
            }
            history.receipt.current()?;
            let revision = &history.chosen()?.revision;
            workspace.import(history.patch.as_ref().unwrap_or(&history.receipt.patch))?;
            if &workspace.revision != revision {
                return Err(Problem::recovery(
                    "The selected revision could not be reconstructed.",
                ));
            }
        }
        let mut text = format!(
            "  Local  ·  {}  ·  {} selected files",
            short(&workspace.revision),
            scope.entries.len()
        );
        let (value, cursor) = if let Lookup::Find { queries, .. } = request {
            let grouped = queries.len() > 1;
            for query in queries {
                clock.guard()?;
                let result = workspace.preview_search(&query, grouped)?;
                if grouped {
                    text.push_str(&format!("\n{query} · {} matches", result["matches"]));
                } else {
                    text.push_str(&format!("  ·  {} matches", result["matches"]));
                }
                let hits = result["hits"].as_array().unwrap();
                for hit in hits {
                    text.push_str(&format!(
                        "\n  {}:{}  {}",
                        hit["path"].as_str().unwrap_or(""),
                        hit["line"],
                        hit["excerpt"].as_str().unwrap_or("")
                    ));
                }
                if result["truncated"] == true {
                    text.push_str(&format!("\n  Showing first {} matches.", hits.len()));
                }
            }
            // Chat is terminal-only. Release each set of structured hits
            // as soon as its bounded display is ready.
            (serde_json::Value::Null, None)
        } else {
            let page = request.sealed_page(&scope, &workspace.files, &workspace.revision)?;
            text.push_str(&page.text);
            (page.value, page.cursor)
        };
        scope.guard(&workspace.original)?;
        clock.guard()?;
        clock
            .limits
            .permit(Some(&self.setup.scope.base), &[crate::policy::Right::Read])?;
        Ok(Answer {
            status: ui.answer(&text, value)?,
            cursor,
            scan: None,
        })
    }

    fn perform(&mut self, action: Action, cancel: &Arc<AtomicBool>, ui: &mut Ui) -> Status {
        let mut limits = self.limits.clone();
        if matches!(&action, Action::Export(..)) {
            limits.restrict_seconds(90);
        }
        if matches!(&action, Action::Command(cmd) if matches!(cmd.as_ref(), Command::Ask(_))) {
            // Repair-only options never apply to an investigation. Keep
            // them configured for the next repair without granting execution.
            limits.group_launcher = false;
            limits.task_launcher = false;
            limits.fail_fast = false;
            limits.retry_first = false;
        }
        let clock = Clock::new(limits, cancel.clone());
        let reviewing = matches!(&action, Action::Command(cmd) if matches!(cmd.as_ref(), Command::Review { .. }));
        let result = match action {
            Action::Project(path) => self.change_project(&path, &clock, ui),
            Action::Checkpoint(request) => self.checkpoint(request, &clock, ui),
            Action::Sessions(limit) => {
                self.session_page.clear();
                crate::store::session::list(
                    self.state.as_deref(),
                    &self.setup.scope.base,
                    limit,
                    &clock,
                    ui,
                    Some(&mut self.session_page),
                )
            }
            Action::Permissions => self
                .project_access(true, &clock, ui)
                .map(|_| Status::Answered),
            Action::Start(goal, mode) => self.start(goal, mode, clock, ui),
            Action::Goal(request) => crate::agent::run(*request, self.state.as_deref(), &clock, ui),
            Action::Login(request) => self.login(request, ui, &clock),
            Action::Folder(path, queries, previous, parallel) => {
                self.cursor = None;
                self.last_scan = None;
                self.local_folder(&path, &queries, previous, parallel, ui, &clock)
            }
            Action::Lookup(request) => {
                self.cursor = None;
                let prior = self.last_scan.take();
                self.lookup(request, ui, &clock, prior.as_ref())
                    .map(|mut answer| {
                        self.cursor = answer.cursor;
                        if let Some(scan) = &mut answer.scan {
                            scan.after_view(prior);
                        }
                        self.last_scan = answer.scan;
                        if matches!(self.cursor, Some(Cursor::Paths(_))) {
                            println!("  /more  next page of names");
                        } else if self.cursor.is_some() {
                            println!("  /more  next page of this revision");
                        }
                        answer.status
                    })
            }
            Action::Witness(path) => {
                crate::contract::witness::Question::preview(&path, &self.setup.scope.base, &clock)
                    .and_then(|question| {
                        let status = question.show(ui, true)?;
                        self.question = Some(question.identity);
                        Ok(status)
                    })
            }
            Action::Pick(spec, prior) => self.pick(&spec, prior.as_ref(), &clock, ui),
            Action::Decide(task, choice) => self.decide(&task, choice, &clock, ui),
            Action::Export(task, path) => self.export_reviewed(&task, &path, &clock, ui),
            Action::Command(command) => dispatch(*command, self.state.as_deref(), ui, &clock),
            Action::Done => unreachable!(),
        };
        if let Some(id) = ui.current_task() {
            self.last = Some(id.to_owned());
            self.reviewed_last = reviewing && result.is_ok();
        }
        result.unwrap_or_else(|p| ui.fail(&p))
    }
}

pub fn run(
    mut setup: Setup,
    state: Option<PathBuf>,
    limits: Limits,
    cancel: Arc<AtomicBool>,
    plain: bool,
    json: bool,
) -> Result<()> {
    if json
        || !io::stdin().is_terminal()
        || !io::stdout().is_terminal()
        || !io::stderr().is_terminal()
    {
        return Err(Problem::blocked(
            "Chat requires an interactive terminal. Use nymcode run --json for automation.",
        ));
    }
    if matches!(setup.provider, Route::Session) {
        return Err(Problem::blocked(
            "The attached session owns stdin. Use nymcode ask, fix or run --provider session.",
        ));
    }
    setup.addons.pin(&setup.scope.base, &limits)?;
    let plain = plain || std::env::var("TERM").is_ok_and(|t| t == "dumb");
    let mut writer = None;
    let mut watcher = None;
    let mut session = Session::new(setup, state, limits, plain);
    // Reject invalid explicit choices before creating a session checkpoint.
    let profile = if session.setup.account.is_some() || session.setup.model.is_some() {
        session.profile()?
    } else {
        None
    };
    if let Some(id) = &session.setup.session {
        let clock = Clock::new(session.limits.clone(), cancel.clone());
        let (id, latest, count) = crate::store::session::start_chat(
            session.state.as_deref(),
            &session.setup.scope.base,
            id,
            &clock,
        )?;
        session.setup.session = Some(id);
        session.last = latest;
        if let Some(task) = &session.last {
            println!(
                "  Reopened turn {count} · {task} · /review for the receipt. No grants or conversation restored."
            );
        }
    }
    #[cfg(unix)]
    let terminating = {
        let signal = Arc::new(AtomicBool::new(false));
        signal_hook::flag::register(signal_hook::consts::SIGTERM, signal.clone())
            .map_err(|e| Problem::io("Cannot watch terminal shutdown", e))?;
        signal
    };
    let color = !plain && std::env::var_os("NO_COLOR").is_none();
    let mut editor = if plain {
        println!(
            "\n  NymCode   {}   ·   /permissions to change access",
            env!("CARGO_PKG_VERSION")
        );
        if let Some(profile) = profile {
            println!("{profile}");
        }
        session.show();
        if matches!(session.setup.provider, Route::ChatGpt | Route::Bedrock) {
            println!("  /login  ChatGPT or Amazon Bedrock    /login status  check this profile");
        }
        println!(
            "  /help  commands    /find  local search    /fix  request a change    /exit  quit"
        );
        Editor::default()
    } else {
        session.welcome(color, profile.as_deref());
        Editor::interactive(palette::COMMANDS, color).with_arguments("login", palette::PROVIDERS)
    };
    #[cfg(target_os = "macos")]
    let mut updates = update::Updates::open(&session.limits);
    let mut picker = completion::Picker::default();
    if matches!(session.setup.provider, Route::Bedrock) {
        // An existing launcher may supply the paid route and model without
        // a bearer token. Keep batch jobs pinned to their exact credential.
        let needs_identity = session.setup.aws_profile.is_none()
            && session.setup.bedrock_budget.is_none()
            && std::env::var_os("AWS_BEARER_TOKEN_BEDROCK").is_none_or(|v| v.is_empty());
        if needs_identity
            || !session.setup.allow_metered
            || session.setup.model.is_none()
            || (session.setup.region.is_none() && session.setup.aws_profile.is_none())
        {
            session.setup.allow_metered = false;
            session.limits.paid_api_limit_microusd = Some(0);
            let mut ui = Ui::chat(plain, writer.take());
            ui.watch_cancel(&cancel);
            let control = terminal::Watcher::new(cancel.clone())
                .map_err(|e| Problem::io("Cannot monitor sign-in", e))?;
            control
                .during(|| {
                    session.perform(Action::Login(login::Request::Bedrock), &cancel, &mut ui)
                })
                .map_err(|_| Problem::recovery("Lost terminal control during sign-in."))?;
            writer = ui.finish_chat();
            watcher = Some(control);
            if !session.setup.allow_metered {
                // Failed or cancelled setup leaves no live credentials. Allow
                // a fresh explicit /login to choose a different profile.
                session.setup.aws_profile = None;
                if session.setup.bedrock_budget.is_none() {
                    session.setup.region = None;
                    session.setup.model = None;
                }
            }
        } else {
            let clock = Clock::new(session.limits.clone(), cancel.clone());
            if let Some(name) = session.setup.aws_profile.take() {
                session.setup.aws = crate::provider::bedrock::Auth::Profile(name);
                let region = session
                    .setup
                    .aws
                    .select(&session.setup.scope.base, &clock)?;
                if session.setup.region.is_none() {
                    session.setup.region = region;
                }
            } else {
                clock.limits.permit(
                    Some(&session.setup.scope.base),
                    &[crate::policy::Right::Bedrock],
                )?;
                session.setup.aws = crate::provider::bedrock::Auth::environment(false)?;
            }
            crate::provider::bedrock::Plan::new(
                session.setup.region.as_deref().unwrap_or_default(),
                session.setup.model.as_deref().unwrap_or_default(),
            )?;
        }
    }
    loop {
        cancel.store(false, Ordering::Release);
        #[cfg(unix)]
        if terminating.load(Ordering::Acquire) {
            return Err(Problem::new(Status::Cancelled, "Terminal closed."));
        }
        io::stdout()
            .flush()
            .map_err(|e| Problem::io("Terminal disconnected", e))?;
        // A deadline or signal may have interrupted a partially typed
        // confirmation. Its suffix must never become a goal or command.
        #[cfg(target_os = "macos")]
        if let Some(message) = updates.poll() {
            println!("  {message}");
        }
        let discard = std::mem::take(&mut session.unfinished_confirmation);
        let label = if discard {
            println!("  Unfinished confirmation. Press Enter to discard the rest of the line.");
            "discard"
        } else {
            "nymcode"
        };
        if !plain && !discard {
            editor.set_status(session.status_cells(&cancel));
        }
        let line = match editor
            .prompt_with_notice(
                label,
                plain,
                &cancel,
                &mut |draft| picker.request(&session, draft),
                || {
                    #[cfg(target_os = "macos")]
                    if !discard {
                        return updates.poll();
                    }
                    None
                },
            )
            .map_err(|e| Problem::io("Cannot read interactive command", e))?
        {
            Input::Clear => {
                println!("  Cleared.");
                continue;
            }
            Input::Exit => break,
            Input::Submit(_) if discard => continue,
            Input::Submit(line) => line,
        };
        if line.trim().is_empty() {
            continue;
        }
        if let Err(p) = source::safe_text(&line) {
            session.last_folder = None;
            println!("  {}", p.reason);
            continue;
        }
        let (op, arg) = split(&line);
        if !matches!(op, "find" | "find-all") {
            session.last_folder = None;
        }
        match op {
            "exit" | "quit" if arg.is_empty() => break,
            #[cfg(target_os = "macos")]
            "update" => {
                updates.command(arg);
                continue;
            }
            "statusline" => {
                session.configure_status(arg, &cancel, color)?;
                continue;
            }
            "cache" => {
                let clock = Clock::new(session.limits.clone(), cancel.clone());
                if let Err(p) = session.cache_command(arg, &clock) {
                    println!("  {}", p.reason);
                }
                continue;
            }
            "status" if arg.is_empty() => {
                session.show_status();
                continue;
            }
            "forget" if arg.is_empty() => {
                editor.forget();
                session.bar.forget();
                session.memory.forget();
                session.session_page.clear();
                session.question = None;
                session.setup.scope.expect = None;
                session.last = None;
                session.cursor = None;
                session.last_scan = None;
                session.setup.follow = None;
                session.setup.focus_queries.clear();
                println!("  In-memory prompt history cleared. Task receipts are retained.");
                continue;
            }
            "edit" if arg.is_empty() => {
                editor.restore();
                continue;
            }
            _ => {}
        }
        let goal = matches!(op, "ask" | "fix");
        if goal || matches!(op, "login" | "bedrock" | "openai") {
            session.bar.sample = None;
        }
        let parsed = if goal && !arg.is_empty() && session.offer_preview(arg) {
            session.cursor = None;
            session.last_scan = None;
            let mode = if !line.trim_start().starts_with('/') {
                confirm::Mode::Chat
            } else if op == "fix" {
                confirm::Mode::Fix
            } else {
                confirm::Mode::Ask
            };
            Ok(Action::Start(arg.to_owned(), mode))
        } else {
            session.parse(op, arg, !line.trim_start().starts_with('/'))
        };
        let action = match parsed {
            Ok(Action::Done) => continue,
            Ok(action) => action,
            Err(p) => {
                if goal && !arg.is_empty() {
                    editor.remember(line);
                    println!("  {} Use /edit after updating your selection.", p.reason);
                } else {
                    println!("  {}", p.reason);
                }
                continue;
            }
        };
        if goal {
            if session.limits.help_level == Level::Guided {
                println!(
                    "  Ctrl+C stops work. NymCode shows the result here. Use /review for the full diff."
                );
            }
            editor.remember(line);
        }
        let control = match &watcher {
            Some(control) => control,
            None => watcher.insert(
                terminal::Watcher::new(cancel.clone())
                    .map_err(|e| Problem::io("Cannot monitor terminal cancellation", e))?,
            ),
        };
        let mut ui = Ui::chat(plain, writer.take());
        ui.collect_chatgpt_status = goal && !plain && session.bar.requests_quota();
        ui.watch_cancel(&cancel);
        if !plain && goal {
            ui.drafts = Some(control.drafts());
        }
        let switching =
            matches!(action, Action::Checkpoint(_)).then(|| session.setup.session.clone());
        // The previous request stays in the local editor for explicit
        // /edit after sign-in. Nothing is inserted or resent automatically.
        let logout = matches!(action, Action::Login(login::Request::Disconnect { .. }));
        let outcome = control
            .during(|| session.perform(action, &cancel, &mut ui))
            .map_err(|_| {
                Problem::recovery("Lost terminal control. Inspect the last task before continuing.")
            })?;
        if switching.is_some_and(|old| old != session.setup.session)
            || logout && matches!(outcome, Status::Answered)
        {
            editor.forget();
        }
        let started = ui.current_task().is_some();
        let proposal = ui.patch_shown && outcome == Status::Partial;
        if goal && started {
            session.bar.sample = ui.chatgpt_status.take();
            session.bar.observe(ui.summary.take());
        }
        writer = ui.finish_chat();
        let pending = if !plain && goal {
            control
                .drafts()
                .restore(&mut editor)
                .unwrap_or_else(|reason| {
                    println!("  {reason}");
                    false
                })
        } else {
            false
        };
        if goal && outcome.code() != 0 && !started {
            if session.limits.help_level != Level::Minimal {
                println!("  /edit  recall this request");
            }
        } else if goal && outcome.code() != 0 && !proposal {
            if session.limits.help_level != Level::Minimal {
                let hint = if plain {
                    "/edit  append to previous request"
                } else {
                    "Ctrl+U  clear draft"
                };
                println!("  /why  evidence    /review  changes    {hint}");
            }
            if !plain && !pending {
                editor.restore();
            }
        }
        if pending {
            println!("  Draft ready · Enter to send · Ctrl+U to clear");
        }
        if outcome == Status::Unresolved {
            return Err(Problem::recovery(
                "Resolve the uncertain effect before starting more work. No retry.",
            ));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn single_literals_are_opaque_and_grouped_terms_keep_their_order() {
        assert_eq!(local_queries("find", "[1,2]").unwrap(), ["[1,2]"]);
        assert_eq!(
            local_queries("find", "tax\nrate\na/b\nΔ").unwrap(),
            local_queries("find-all", r#"["tax","rate","a/b","\u0394"]"#).unwrap()
        );
        assert_eq!(
            local_queries("find-all", r#"["  ","a, \"b\""]"#).unwrap(),
            ["  ", "a, \"b\""]
        );
        assert!(local_queries("find", &"ñ".repeat(80)).is_ok());
    }

    #[test]
    fn one_bad_literal_or_ambiguous_group_stops_the_entire_request() {
        for invalid in [
            "",
            "[]",
            "{}",
            r#"["x",null]"#,
            r#"["x",""]"#,
            r#"["x","x"]"#,
            r#"["x","\u0078"]"#,
            r#"["a","b","c","d","e"]"#,
            r#"["x","y\nz"]"#,
            r#"["x","\u001b"]"#,
            r#"["x","\u200f"]"#,
            r#"["x","api\u005fkey="]"#,
            r#"["x"] trailing"#,
        ] {
            assert!(local_queries("find-all", invalid).is_err(), "{invalid}");
        }
        for invalid in ["", "one\n\ntwo", "a\na", "a\nb\nc\nd\ne", &"ñ".repeat(81)] {
            assert!(local_queries("find", invalid).is_err());
        }
    }
}
