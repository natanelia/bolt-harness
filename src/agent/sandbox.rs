//! A separate dispatcher for cross-folder work. Neither a malformed guest
//! request nor a provider reply can reach the unsandboxed host dispatcher.
use super::*;
use crate::{policy::Right, provider::Invocation, sandbox::runner};

impl Agent<'_> {
    /// Open an explicit selection exactly once, before buying a model decision.
    /// Use a single observation so context trimming can never send half a set.
    pub(super) fn sandbox_opening(&mut self, goal: &str, driver: &Driver) -> Result<()> {
        let selections = crate::chat::sandbox_references(goal)?;
        if selections.is_empty() {
            return Ok(());
        }
        // Revalidate any previous private draft once. Each inspect verifies
        // the current grant. request() reopens every copy before disclosure.
        self.guard()?;
        let mut views = Vec::with_capacity(selections.len());
        let mut bytes = 0;
        for request in selections {
            let Some(Observation::Data(view)) =
                self.sandbox_action(Action::Inspect(Inspection::Range {
                    path: request.path,
                    start: request.start,
                    end: request.end,
                    query: String::new(),
                    include_line: false,
                }))?
            else {
                return Err(Problem::blocked("Expected a private file inspection."));
            };
            let Some(text) = view["text"].as_str() else {
                return Err(Problem::blocked(
                    "Use a file for each @ reference. Nothing was sent.",
                ));
            };
            bytes += text.len();
            if view["span"].as_str().is_none()
                || view["start"] != request.start
                || (request.end != 0 && view["end"] != request.end)
                || bytes > 12 * 1024
            {
                return Err(Problem::blocked(
                    "Choose existing lines within 12 KiB total. Nothing was sent.",
                ));
            }
            if !views
                .iter()
                .any(|prior: &Value| prior["span"] == view["span"])
            {
                views.push(view);
            }
        }
        let selection = if views.len() == 1 {
            views.pop().unwrap()
        } else {
            let mut combined = json!({"base":self.active_base()});
            combined["ranges"] = Value::Array(views);
            combined
        };
        self.note_observation("inspect", &selection);
        self.deliver(driver, "inspect", selection, true)
    }

    pub(super) fn sandbox_action(&mut self, action: Action) -> Result<Option<Observation>> {
        let access = self
            .trust
            .as_ref()
            .filter(|a| a.permissions == b's' && a.trusted())
            .ok_or_else(|| Problem::blocked("This chat has no sandbox grant."))?;
        access.check_task(&self.r, self.clock)?;
        crate::sandbox::allowed(self.clock)?;
        let write = self.r.intent == "chat";
        match action {
            Action::Inspect(Inspection::Range {
                path,
                start,
                end,
                query,
                include_line,
            }) => self.timed("inspect", |s, m| {
                let quote = s.include_citation(start, end, &query, include_line)?;
                let view = s.private.as_mut().unwrap().inspect(
                    s.trust.as_ref().unwrap(),
                    s.clock,
                    write,
                    &crate::edit::LineRange { path, start, end },
                    &query,
                    quote,
                )?;
                m.bytes_out = serde_json::to_vec(&view).unwrap().len() as u64;
                Ok(Some(Observation::Data(view)))
            }),
            Action::Change {
                base,
                edits,
                finish: None,
            } if write => {
                if self
                    .r
                    .limits
                    .max_changes
                    .is_some_and(|n| self.r.usage.edits >= n)
                {
                    return Err(Problem::exhausted("Private edit limit reached."));
                }
                let result = self.timed("sandbox_edit", |s, m| {
                    let report = s.r.sandbox.as_mut().unwrap();
                    let result = s.private.as_mut().unwrap().change(
                        s.trust.as_ref().unwrap(),
                        s.clock,
                        &base,
                        &edits,
                        report,
                    )?;
                    s.r.usage.edits = report.edits;
                    m.bytes_out = report.patch.len() as u64;
                    Ok(result)
                })?;
                self.ui.progress(
                    "private_edit",
                    result.clone(),
                    &format!(
                        "  •  Edited {} privately",
                        match result["changed"].as_array().map_or(0, Vec::len) {
                            1 => "1 file".to_owned(),
                            count => format!("{count} files"),
                        }
                    ),
                )?;
                Ok(Some(Observation::Data(result)))
            }
            Action::Run(Invocation::Command { name, cwd, argv }) if write && name == "sandbox" => {
                self.sandbox_run(cwd, argv).map(Observation::Data).map(Some)
            }
            Action::Discover { name } if name == "workspace" => {
                let mut view = self.private.as_ref().unwrap().catalog(write);
                view["project"] = json!(self.r.scope.root);
                view["sandboxed"] = json!(true);
                Ok(Some(Observation::Data(view)))
            }
            Action::Discover { name } if name == "tools" => {
                Ok(Some(Observation::Data(provider::schema(self.tools()))))
            }
            Action::Finish { answer, refs } => {
                if answer.trim().is_empty() {
                    return Err(Problem::partial("Provide a brief conclusion."));
                }
                let completed = self.r.usage.edits > 0 || self.r.usage.guest_attempts > 0;
                if !completed && refs.is_empty() {
                    return Err(Problem::partial("Cite a current sandbox file span."));
                }
                self.r.refs = self.private.as_ref().unwrap().cite(&refs)?;
                self.r.answer = answer;
                if !completed
                    && self
                        .r
                        .trace
                        .spans
                        .iter()
                        .any(|span| span.operation == "sandbox_edit")
                {
                    self.r.issue(Problem::partial(
                        "No private edit succeeded. Inspect fresh spans before another change.",
                    ));
                } else if completed {
                    self.r
                        .issue(Problem::partial("No project files were saved."));
                } else {
                    self.r.status = Status::Answered;
                }
                Ok(None)
            }
            Action::Run(Invocation::Command { .. }) => Err(Problem::blocked(
                "Host commands cannot run under Sandboxed access. Only an authorized offline guest can run a copied script.",
            )),
            _ => Err(Problem::blocked(
                "Sandboxed access permits targeted inspections, private replacements and supported guest runs only.",
            )),
        }
    }

    fn sandbox_run(&mut self, cwd: String, argv: Vec<String>) -> Result<Value> {
        self.guard()?;
        self.clock
            .limits
            .permit(Some(&self.r.scope.root), &[Right::Guest])?;
        if self
            .r
            .limits
            .max_guest_runs
            .is_some_and(|n| self.r.usage.guest_attempts >= u32::from(n))
        {
            return Err(Problem::exhausted("Guest attempt limit reached."));
        }
        self.clock.admit()?;
        if let Some(local) = &self.r.local {
            local.admit(self.clock, true)?;
        }
        let (task, files) =
            self.private
                .as_ref()
                .unwrap()
                .prepare(&self.r.scope.root, &cwd, &argv)?;
        let request = hash_json(
            "bolt.sandbox.run/1",
            &(guest::IMAGE, guest::PROFILE, &cwd, &argv, &task, &files),
        );
        if self
            .r
            .sandbox
            .as_ref()
            .unwrap()
            .runs
            .iter()
            .any(|(_, prior)| prior == &request)
        {
            return Err(Problem::partial(
                "Already ran this program on the same sandbox inputs.",
            ));
        }
        self.timed("isolation", |s, _| {
            s.engine = Some(guest::ready(s.clock)?);
            Ok(())
        })?;
        self.ui.event(
            "sandbox_run",
            json!({"request":request}),
            &format!(
                "  •  Offline guest  ·  {} {}",
                crate::ui::printable(&argv[0]),
                crate::ui::printable(&argv[1])
            ),
        )?;
        let effect = self.intent("sandbox", request.clone())?;
        self.r.usage.guest_attempts += 1;
        self.r
            .sandbox
            .as_mut()
            .unwrap()
            .runs
            .push((effect.clone(), request));
        let response = self.timed("sandbox", |s, m| {
            let body = guest::run(s.engine()?, &effect, &task, &files, s.clock, m, || {
                s.recheck()
            })?;
            let view = runner::observe(&task, body)?;
            // Script exit is an observation. The emulator and driver have
            // separate exits, and none of them verifies a requested change.
            m.script_exit = view["code"].as_u64().and_then(|v| u8::try_from(v).ok());
            Ok(view)
        });
        self.settle(effect, &response)?;
        self.guard()?;
        response
    }
}

// A deterministic rendezvous in the unit-test executable only. Never put a
// test control, artificial delay or configurable callback into a shipped CLI.
#[cfg(all(test, target_os = "linux"))]
thread_local! {
    static SYNC_OBSERVER: std::cell::RefCell<Option<std::os::unix::net::UnixStream>> =
        const { std::cell::RefCell::new(None) };
}

#[cfg(all(test, target_os = "linux"))]
pub(super) fn after_intent() {
    use std::io::{Read, Write};
    let Some(mut observer) = SYNC_OBSERVER.take() else {
        return;
    };
    observer.write_all(b"persisted").unwrap();
    let mut byte = [0];
    observer.read_exact(&mut byte).unwrap();
    assert_eq!(byte, [1]);
}

#[cfg(all(test, target_os = "linux"))]
#[test]
#[ignore = "starts a scripted peer and a second copy of this test in a private terminal"]
fn recheck_after_intent() {
    use clap::Parser;
    use std::{env, os::unix::net::UnixStream, process::Command, time::Duration};

    let Ok(scenario) = env::var("NYMCODE_SELECTION_TEST") else {
        let status = Command::new("python3")
            .args(["-ISB", "scripts/check_sandbox_sync.py"])
            .arg(env::current_exe().unwrap())
            .status()
            .unwrap();
        assert!(status.success());
        return;
    };
    assert!(matches!(scenario.as_str(), "unchanged" | "stale"));
    let segment = UnixStream::connect("../sync.sock").unwrap();
    segment
        .set_read_timeout(Some(Duration::from_secs(15)))
        .unwrap();
    SYNC_OBSERVER.set(Some(segment));
    let root = std::fs::canonicalize("..").unwrap();
    let state = root.join("state");
    let profile = root.join("model/profile.json");
    let cli = crate::Cli::try_parse_from([
        "nymcode",
        "chat",
        "--state",
        state.to_str().unwrap(),
        "--provider",
        "local",
        "--local-profile",
        profile.to_str().unwrap(),
    ])
    .unwrap();
    assert_eq!(crate::run_cli(cli), std::process::ExitCode::SUCCESS);
    assert!(SYNC_OBSERVER.take().is_none());
    let logs: Vec<_> = std::fs::read_dir(&state)
        .unwrap()
        .map(|e| e.unwrap().path())
        .filter(|p| p.extension().is_some_and(|s| s == "nymcode"))
        .collect();
    assert_eq!(logs.len(), 1);
    let store = crate::store::Store::open(Some(&state), None, false).unwrap();
    let task = store
        .read(logs[0].file_stem().unwrap().to_str().unwrap())
        .unwrap();
    assert_eq!(task.usage.local_requests, 1); // The durable attempt was counted.
    assert!(task.pending.is_none() && task.host_commands.is_none());
    assert_eq!(task.usage.edits, 0);
    if scenario == "stale" {
        assert_eq!(task.status, Status::Stale);
        assert!(task.answer.is_empty() && task.refs.is_empty());
        assert_eq!(task.usage.reported_turns, 0);
    } else {
        assert_eq!(task.status, Status::Answered);
        assert_eq!(task.usage.reported_turns, 1);
    }
}
