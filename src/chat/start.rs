//! Ordinary chat asks once per project and model. Detailed reviews remain
//! available for explicit per-request controls and planning budgets.
use super::*;
use crate::policy::Right;
use crate::runtime::{Mark, Trace};
use crate::store::trust::Access;
use serde_json::json;
use std::fmt::Write as _;

#[derive(Clone, Copy, PartialEq, Eq)]
enum Choices {
    Read,
    Project,
    All,
}

// Keep the entire disclosure above the fresh-input barrier. Each effect
// appears next to its key, in both wide terminals and plain scrollback.
fn project_notice(
    ui: &Ui,
    cols: usize,
    title: &str,
    root: &str,
    route: &str,
    choices: Choices,
) -> String {
    let mut out = format!("\n  {}", ui.style(title, "1"));
    if title.len() + root.len() + 4 < cols && root.is_ascii() {
        out.push_str("  ");
    } else {
        out.push_str("\n  ");
    }
    out.push_str(&printable(root));
    let _ = write!(out, "\n  Model  {}", printable(route));
    let note = |out: &mut String, key: &str, description: &str| {
        let wide = !key.is_empty() && cols >= 68;
        let indent = if wide {
            19
        } else if key.is_empty() {
            2
        } else {
            4
        };
        if key.is_empty() {
            out.push('\n');
        } else {
            let _ = write!(out, "\n  {}", ui.style(key, "1"));
            if !wide {
                out.push('\n');
            }
        }
        let pad = if wide { indent - key.len() - 2 } else { indent };
        let _ = write!(out, "{:pad$}", "");
        // Only the static ASCII guidance wraps. Preserve complete project
        // and account identities above for copy/paste and screen readers.
        let mut used = indent;
        for word in description.split_ascii_whitespace() {
            if used > indent {
                if used + 1 + word.len() >= cols {
                    let _ = write!(out, "\n{:indent$}", "");
                    used = indent;
                } else {
                    out.push(' ');
                    used += 1;
                }
            }
            out.push_str(word);
            used += word.len();
        }
    };
    note(
        &mut out,
        "",
        "May send prompts, code (even untracked), tool results and two recent turns.",
    );
    let _ = write!(
        out,
        "\n\n  {}",
        ui.style("Saved for this project", "1;38;5;75")
    );
    note(&mut out, "[r] Read only", "Inspect code. No edits.");
    if choices != Choices::Read {
        note(
            &mut out,
            "[y] Trusted",
            "Edit directly, even without tests.",
        );
    }
    if choices == Choices::All {
        let _ = write!(out, "\n\n  {}", ui.style("This chat only", "1;38;5;75"));
        note(
            &mut out,
            "[s] Sandboxed",
            "Read across folders. Edit copies. Offline Linux guest.",
        );
        note(
            &mut out,
            "[f] Full access",
            "Run unsandboxed as you. Can use the network and change or delete files anywhere without asking.",
        );
    } else {
        note(&mut out, "", "Managed policy limits your choices.");
    }
    out
}

impl Session {
    /// A fresh goal can preview the project. Never expand an existing
    /// selection, check, continuation, or explicit scope to the entire tree.
    pub(super) fn offer_preview(&self, line: &str) -> bool {
        let setup = &self.setup;
        let selection = &setup.scope;
        !line.trim_start().starts_with('/')
            && selection.grant.no_paths()
            && selection.pins.len() == 0
            && self.required.is_empty()
            && selection.test.is_none()
            && selection.contract.is_none()
            && selection.expect.is_none()
            && selection.regressions.is_empty()
            && selection.from.is_none()
            && selection.fork.is_none()
            && selection.at.is_none()
            && setup.follow.is_none()
            && setup.focus.is_none()
            && setup.focus_queries.is_empty()
    }

    pub(super) fn project_access(
        &mut self,
        force: bool,
        clock: &Clock,
        ui: &mut Ui,
    ) -> Result<Box<Access>> {
        let setup = &self.setup;
        let base = &setup.scope.base;
        if clock.limits.bare || clock.limits.no_history || setup.addons.uses_mcp() {
            return Err(Problem::blocked(
                "This configuration requires per-request review.",
            ));
        }
        clock.limits.permit(Some(base), &[Right::Read])?;
        let (project, _) = source::root(base)?;
        let root = project
            .to_str()
            .ok_or_else(|| Problem::blocked("Select a UTF-8 project path."))?;
        source::safe_text(root)?;
        if root.contains(['\r', '\n', '\t']) {
            return Err(Problem::blocked("Select an unambiguous project path."));
        }
        let inspect = || Access::inspect(setup, self.state.as_deref(), clock);
        let mut access = inspect()?;
        let observed = access.token().map(<[u8]>::to_vec);
        if access.project != project {
            return Err(Problem::stale("The project folder changed."));
        }
        if force
            || !access.trusted()
            || (access.across_folders() && access.token() != self.memory.grant())
        {
            let title = if force {
                "Permissions"
            } else {
                "Trust this project?"
            };
            let choices = if clock.limits.policy_id.is_none() {
                Choices::All
            } else if clock
                .limits
                .permit(Some(base), &[Right::Edit, Right::Publish])
                .is_ok()
            {
                Choices::Project
            } else {
                Choices::Read
            };
            let mut description = project_notice(
                ui,
                terminal::size().0,
                title,
                root,
                &access.label(),
                choices,
            );
            if let Some(addons) = setup.addons.summary() {
                description.push_str("\n  Share selected advice and read-only tool results. Sandboxed and Full access pause these add-ons.\n");
                description.push_str(&addons);
            }
            ui.event("trust", json!({}), &description)?;
            ui.confirm_notice(clock)?;
            let choice =
                confirm::project(ui, clock, self.plain, &mut self.unfinished_confirmation)?;
            clock.guard()?;
            if access != inspect()? {
                return Err(Problem::stale(
                    "The project or model changed. Please try again.",
                ));
            }
            if choice == b's' {
                crate::sandbox::allowed(clock)?;
            }
            if choice == b'f' {
                crate::host::allowed(clock)?;
            }
            access.permissions = choice;
            if matches!(choice, b'y' | b'f') {
                clock
                    .limits
                    .permit(Some(base), &[Right::Edit, Right::Publish])?;
            }
            access.save()?;
            ui.event(
                "trusted",
                json!({}),
                match choice {
                    b'r' => "  Read only. Use /permissions to change access.",
                    b's' if !self.plain => "  Sandboxed for this chat. Private edits. Type @../ then Tab to pick a file.",
                    b's' => "  Sandboxed for this chat. Cross-folder reads and private edits only. Guest runs are offline.",
                    b'f' => "  Full access for this chat. Commands run as you in any folder.",
                    _ => "  Trusted. Use /untrust to revoke.",
                },
            )?;
        }
        self.permissions = access.permissions;
        self.memory.observe(observed.as_deref(), access.token());
        Ok(Box::new(access))
    }

    pub(super) fn start(
        &mut self,
        goal: String,
        mode: confirm::Mode,
        mut clock: Clock,
        ui: &mut Ui,
    ) -> Result<Status> {
        if goal.len() > 4096 || goal.trim().is_empty() || !self.offer_preview(&goal) {
            return Err(Problem::blocked("Start with one request up to 4096 bytes."));
        }
        source::safe_text(&goal)?;
        clock.guard()?;
        let mut setup = self.setup.clone();
        let base = &setup.scope.base;
        if matches!(setup.provider, Route::Bedrock) {
            if !setup.allow_metered || clock.limits.paid_api_limit_microusd.is_some() {
                return Err(Problem::blocked(
                    "Connect with /login bedrock before starting a task.",
                ));
            }
            clock.limits.permit(Some(base), &[Right::Bedrock])?;
            setup.aws.current(base)?;
        }
        clock.limits.permit(Some(base), &[Right::Read])?;
        clock.admit_controller(false)?;
        let (project, _) = source::root(base)?;
        let root = project
            .to_str()
            .ok_or_else(|| Problem::blocked("Select a UTF-8 project path."))?;
        source::safe_text(root)?;
        if root.contains(['\r', '\n', '\t']) {
            return Err(Problem::blocked("Select an unambiguous project path."));
        }

        let access = if matches!(
            setup.provider,
            Route::ChatGpt | Route::Local | Route::Bedrock
        ) && setup.bedrock_budget.is_none()
            && !setup.addons.uses_mcp()
            && !clock.limits.bare
            && !clock.limits.no_history
        {
            Some(self.project_access(false, &clock, ui)?)
        } else {
            if matches!(setup.provider, Route::ChatGpt) {
                chatgpt::chat_ready(
                    setup.account.as_deref(),
                    setup.model.as_deref(),
                    &project,
                    &clock,
                )?;
            }
            let description = if ui.inline() {
                let title = ui.style("Preview this project", "1");
                format!(
                    "\n  {title}\n  {}\n  Up to 64 files · 384 KiB · includes untracked code\n  Local reads only. Review before sharing or testing.",
                    printable(root),
                )
            } else {
                format!(
                    "  Local preview · {}\n  Read up to 64 supported source files (384 KiB) here, including untracked code.\n  No model or tests yet. Review the exact files before anything is sent.",
                    printable(root),
                )
            };
            ui.event("preview", json!({}), &description)?;
            ui.confirm_notice(&clock)?;
            confirm::preview(ui, &clock, self.plain, &mut self.unfinished_confirmation)?;
            None
        };
        if let Some(across) = access.as_ref().filter(|a| a.across_folders()) {
            // Both cross-folder grants are session-only. Pin only the initial folder and account.
            // Never walk an entire disk or reuse a frozen checkout after a command.
            if across.permissions == b's' {
                crate::sandbox::allowed(&clock)?;
            } else {
                crate::host::allowed(&clock)?;
            }
            let intent = if mode == confirm::Mode::Ask {
                "ask"
            } else {
                "chat"
            };
            // These tools are defined only on a sealed workspace. Keep
            // the user's selection for a later return to project access.
            setup.addons = Default::default();
            let request = setup.request(intent, goal);
            return crate::agent::run_planned(
                request,
                self.state.as_deref(),
                &clock,
                ui,
                access.map(|a| Preview::Project(a, &mut self.memory, None)),
            );
        }
        let read_only = access.as_ref().is_some_and(|a| a.permissions == b'r');
        if read_only && mode == confirm::Mode::Fix {
            return Err(Problem::blocked(
                "Read only. Use /permissions to change permissions.",
            ));
        }
        let mut edit = !read_only
            && match mode {
                confirm::Mode::Chat => clock.limits.chat_can_edit(base, true)?,
                confirm::Mode::Ask => false,
                confirm::Mode::Fix => true,
            };
        if edit {
            clock
                .limits
                .permit(Some(base), &[Right::Read, Right::Edit])?;
        } else {
            clock.limits.permit(Some(base), &[Right::Read])?;
            clock.limits.group_launcher = false;
            clock.limits.task_launcher = false;
            clock.limits.fail_fast = false;
            clock.limits.retry_first = false;
            setup.explain_change = false;
        }
        setup
            .scope
            .grant
            .add(if edit { "scope" } else { "context" }, ".")?;
        clock.guard()?;
        let expected = access.as_deref().map(Access::root);
        // The first seal is part of the work, including test selection.
        let started = access.as_ref().map(|_| {
            let trace = Trace::new();
            let mark = trace.start(&clock, "snapshot", "working");
            (trace, mark)
        });
        let (mut scope, mut original) = Scope::seal_at(&project, &setup.scope.grant, expected)
            .map_err(|p| {
                Problem::new(
                    p.status,
                    format!("{} Try a smaller folder with /context or /scope.", p.reason),
                )
            })?;
        clock.guard()?;
        if scope.root != project {
            return Err(Problem::stale("The project changed during the preview."));
        }
        let mut hint = None;
        let mut skipped = None;
        let mut check = "None · read-only answer";
        let editable = scope.entries.values().any(|e| e.editable());
        if edit && !editable && mode == confirm::Mode::Fix {
            return Err(Problem::blocked(
                "This project has no editable source files.",
            ));
        }
        if edit && editable {
            let suggestion = proposal::suggest(&scope, &original, &goal);
            hint = suggestion.source;
            // This is a proposal, never an exception to an explicit test or
            // managed requirement. Do not start the guest during a preview.
            check = match suggestion.test {
                Some(test)
                    if crate::guest::docker_path().is_some()
                        && crate::guest::socket_present()
                        && (mode == confirm::Mode::Fix
                            || clock.limits.permit(Some(base), &[Right::Guest]).is_ok()) =>
                {
                    setup.scope.configure("test", test)?;
                    if mode == confirm::Mode::Chat {
                        "Only for changes · before and after in the isolated Linux guest"
                    } else {
                        "Required before and after · isolated Linux guest checked at start"
                    }
                }
                Some(test) => {
                    skipped = Some(test);
                    "Linux guest unavailable or not permitted · no tests will run · unverified proposal only"
                }
                None if suggestion.test_count > 1 => {
                    "Several possible tests · unverified proposal only"
                }
                None => "No matching test · unverified proposal only",
            };
        }
        // No editable source or no policy-approved check means a narrower
        // read-only request. Bind the exact narrower scope shown in the review.
        if edit
            && mode == confirm::Mode::Chat
            && (!editable
                || !clock
                    .limits
                    .chat_can_edit(&project, setup.scope.test.is_some())?)
        {
            edit = false;
            setup.scope.grant.restrict();
            setup.scope.clear_checks();
            setup.explain_change = false;
            clock.limits.group_launcher = false;
            clock.limits.task_launcher = false;
            clock.limits.fail_fast = false;
            clock.limits.retry_first = false;
            (scope, original) = Scope::seal_at(&project, &setup.scope.grant, expected)?;
            check = "None · read-only answer";
            hint = None;
            skipped = None;
        }
        let intent = if !edit {
            "ask"
        } else if mode == confirm::Mode::Fix || setup.explain_change || clock.limits.retry_first {
            "fix"
        } else {
            "chat"
        };
        if access.is_some() {
            setup.focus = mentions::selected(&scope, &goal)?;
        }
        let mut request = setup.request(intent, goal);
        clock.limits.authorize_request(&request)?;
        if let Some(access) = access {
            access.check_root(&scope)?;
            let (trace, mark) = started.expect("timed trusted capture");
            let handoff = Some(Box::new(Capture {
                trace,
                mark,
                scope,
                original,
                grant: request.grant.clone(),
                base: request.base.clone(),
            }));
            return crate::agent::run_planned(
                request,
                self.state.as_deref(),
                &clock,
                ui,
                Some(Preview::Project(access, &mut self.memory, handoff)),
            );
        }
        let kind = match intent {
            "ask" => "Read only",
            "fix" => "Private change",
            _ => "Chat · edits stay private",
        };
        let request_text = printable(&request.goal.replace(['\n', '\r', '\t'], " "));
        let mut lines = if ui.inline() {
            format!(
                "  {}  {}\n  {request_text}\n  {}\n\n  {}  {} selected · {} omitted · {}",
                ui.style("Review request", "1;38;5;75"),
                ui.style(kind, "1"),
                printable(root),
                ui.style("Files", "1"),
                scope.entries.len(),
                scope.inventory.omitted,
                short(&scope.revision)
            )
        } else {
            format!(
                "  One request · {} · {}\n  Project    {}\n  Files      {} selected · {} omitted · revision {}",
                kind,
                request_text,
                printable(root),
                scope.entries.len(),
                scope.inventory.omitted,
                short(&scope.revision)
            )
        };
        for (path, entry) in &scope.entries {
            let role = if entry.editable() {
                "edit copy"
            } else {
                "read"
            };
            let _ = write!(lines, "\n    {role:<10} {}", printable(path));
        }
        if let Some(path) = hint
            && (!ui.inline() || scope.entries.len() > 1)
        {
            let _ = write!(lines, "\n  Likely source   {}", printable(path));
        }
        if let Some(test) = &request.test {
            let _ = write!(lines, "\n  Test       {}", printable(test));
        } else if let Some(test) = skipped {
            let _ = write!(lines, "\n  Skipped    {}", printable(test));
        }
        let _ = write!(lines, "\n  Checks     {check}");
        if let Some(addons) = request.addons.summary() {
            let _ = write!(lines, "\n  Add-ons    {}", printable(&addons));
        }
        let model = self.setup.model.as_deref().unwrap_or("default");
        let route = match self.setup.provider {
            Route::ChatGpt => {
                let account = clock.limits.account(request.account.as_deref())?;
                let model = request.model.as_deref().unwrap_or(chatgpt::DEFAULT_MODEL);
                chatgpt::validate(account, model)?;
                format!("ChatGPT · {account} · {model} · account quota may apply")
            }
            Route::Local if ui.inline() => {
                let path = request
                    .local_profile
                    .as_deref()
                    .ok_or_else(|| Problem::blocked("Select a local model profile."))?
                    .to_string_lossy();
                if path.contains(['\r', '\n', '\t']) {
                    return Err(Problem::blocked("Ambiguous local profile."));
                }
                format!("local model · no metered dispatch · {path}")
            }
            Route::Local => format!(
                "local model · {} · no metered dispatch",
                request
                    .local_profile
                    .as_deref()
                    .ok_or_else(|| Problem::blocked("Select a local model profile."))?
                    .to_string_lossy()
            ),
            Route::Codex => format!("Codex · {model} · account quota may apply"),
            Route::Bedrock => format!(
                "Bedrock · {} · {} · {model} · metered AWS charges · invoice unknown",
                match request.aws.method() {
                    crate::provider::bedrock::Method::Profile(name) =>
                        format!("AWS profile {name}"),
                    _ => request.aws.label().into(),
                },
                request.region.as_deref().unwrap_or("unselected region")
            ),
            Route::Session => return Err(Problem::blocked("An attached session cannot use chat.")),
        };
        if route.contains(['\r', '\n', '\t']) {
            return Err(Problem::blocked("Ambiguous model route."));
        }
        let limits = &clock.limits;
        let route = if ui.inline() {
            let wrap = terminal::size().0.saturating_sub(14);
            let mut n = 0;
            let mut display = String::new();
            let parts = if matches!(self.setup.provider, Route::Local) {
                3
            } else {
                usize::MAX
            };
            for chunk in route.splitn(parts, " · ") {
                let width = chunk.len();
                if n > 0 && n + 3 + width > wrap {
                    display.push_str(if width > wrap {
                        "\n  "
                    } else {
                        "\n             "
                    });
                    n = 0;
                } else if n > 0 {
                    display.push_str(" · ");
                    n += 3;
                }
                n += width;
                display.push_str(chunk);
            }
            display
        } else {
            route
        };
        let _ = write!(
            lines,
            "\n  Provider   {}\n  Limits     {}",
            printable(&route),
            limits.display(!edit)
        );
        if ui.inline() {
            lines.push_str("\n  Shares this request, code and tool results as needed.\n  One request only. Your checkout stays untouched.");
        } else {
            lines.push_str("\n  Sends the request, selected code and tool results to this provider as needed.\n  No project writes. Permission ends with this request.");
        }
        request.pins.bind_preview(scope)?;
        drop(original);
        let preview = Preview::Review {
            lines,
            plain: self.plain,
            pending: &mut self.unfinished_confirmation,
        };
        crate::agent::run_planned(request, self.state.as_deref(), &clock, ui, Some(preview))
    }
}

/// Only a fresh project chat can construct this. It owns the actual working
/// bytes and the unchanged selection, never a journal or an earlier turn.
pub(crate) struct Capture {
    trace: Trace,
    mark: Mark,
    scope: Scope,
    original: source::Original,
    grant: source::Approval,
    base: PathBuf,
}

impl Capture {
    fn take(
        mut self,
        request: &crate::agent::Request,
    ) -> Result<(Trace, Mark, Scope, source::Original)> {
        let stale = || Problem::stale("Selection changed during capture. Start a fresh request.");
        if request.base != self.base || !request.regressions.is_empty() {
            return Err(stale());
        }
        // Automatic test selection is allowed to pin an existing protected
        // test. It cannot add a file, role, or new directory to the seal.
        if let Some(test) = &request.test {
            if self
                .scope
                .entries
                .get(test)
                .is_none_or(|entry| entry.writable || !entry.manifest.present)
            {
                return Err(stale());
            }
            self.grant.pin_test(test)?;
        }
        if self.grant != request.grant {
            return Err(stale());
        }
        Ok((self.trace, self.mark, self.scope, self.original))
    }
}

/// Bind the frozen task to project trust or to an exact, interactive review.
pub(crate) enum Preview<'a> {
    Project(Box<Access>, &'a mut Memory, Option<Box<Capture>>),
    Review {
        lines: String,
        plain: bool,
        pending: &'a mut bool,
    },
}

impl<'a> Preview<'a> {
    pub(crate) fn live(&self) -> bool {
        matches!(self,Self::Project(a, _, _) if a.across_folders())
    }
    pub(crate) fn sandboxed(&self) -> bool {
        matches!(self,Self::Project(a, _, _) if a.permissions == b's')
    }
    pub(crate) fn project_root(&self) -> Option<(&std::path::Path, &str)> {
        match self {
            Self::Project(access, _, _) => Some(access.root()),
            Self::Review { .. } => None,
        }
    }

    pub(crate) fn transfer(
        &mut self,
        req: &crate::agent::Request,
    ) -> Result<Option<(Trace, Mark, Scope, source::Original)>> {
        let Self::Project(access, _, captured) = self else {
            return Ok(None);
        };
        let Some(bytes) = captured.take() else {
            return Ok(None);
        };
        access.check_root(&bytes.scope)?;
        bytes.take(req).map(Some)
    }

    pub(crate) fn confirm(
        self,
        task: &crate::store::Receipt,
        ui: &mut Ui,
        clock: &Clock,
    ) -> Result<Option<(Box<Access>, &'a mut Memory)>> {
        clock.guard()?;
        let (mut lines, plain, pending) = match self {
            Self::Project(access, memory, _) => {
                access.check_task(task, clock)?;
                ui.previewed(task, true);
                return Ok(Some((access, memory)));
            }
            Self::Review {
                lines,
                plain,
                pending,
            } => (lines, plain, pending),
        };
        if let Some(local) = &task.local {
            let _ = write!(
                lines,
                "\n  Local      {} · endpoint {} · {} MiB",
                short(&local.model),
                short(&local.endpoint),
                local.memory_mib
            );
        }
        if let Some(aws) = &task.bedrock
            && let Some(rates) = &aws.rates
        {
            let _ = write!(
                lines,
                "\n  Estimate   {} · {} micro-USD shared planning limit",
                printable(&rates.account_label),
                rates.limit_microusd
            );
        }
        ui.event("preview", json!({}), &lines)?;
        ui.confirm_notice(clock)?;
        confirm::prompt(ui, clock, plain, pending, "Request")?;
        ui.previewed(task, false);
        Ok(None)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn permission_choices_keep_consequences_and_duration_in_narrow_scrollback() {
        let ui = Ui::new(false, true);
        let mut expected = String::new();
        for cols in [124, 80, 72, 68, 67, 52, 40, 34] {
            let notice = project_notice(
                &ui,
                cols,
                "Permissions",
                "/work/site",
                "offline demo",
                Choices::All,
            );
            assert!(notice.lines().all(|s| s.len() < cols), "{cols}\n{notice}");
            let text = notice
                .split_ascii_whitespace()
                .collect::<Vec<_>>()
                .join(" ");
            if cols == 80 {
                assert!(
                    !notice
                        .lines()
                        .any(|line| line.split_whitespace().count() == 1)
                );
            }
            assert!(text.contains("untracked"));
            assert!(text.contains("Saved for this project [r] Read only"));
            assert!(text.contains("[y] Trusted Edit directly, even without tests."));
            assert!(
                text.contains("This chat only [s] Sandboxed Read across folders. Edit copies.")
            );
            assert!(text.contains(
                "Offline Linux guest. [f] Full access Run unsandboxed as you. Can use the network"
            ));
            assert!(text.contains("delete files anywhere without asking."));
            if expected.is_empty() {
                expected = text;
            } else {
                assert_eq!(expected, text);
            }
        }
        for choices in [Choices::Project, Choices::Read] {
            let notice = project_notice(&ui, 80, "Permissions", "/project", "demo", choices);
            assert!(notice.contains("Managed policy") && notice.contains("[r] Read only"));
            assert_eq!(notice.contains("[y] Trusted"), choices == Choices::Project);
            assert!(!notice.contains("[s]") && !notice.contains("[f]"));
        }
        let path = "/work/名字/checkout";
        let model = "ChatGPT (personal, requested model), using your plan";
        let notice = project_notice(&ui, 40, "Trust this project?", path, model, Choices::All);
        assert!(notice.contains(path) && notice.contains(model));
    }
}

#[cfg(test)]
mod capture_tests {
    use super::*;
    use std::fs;

    #[test]
    fn the_working_view_moves_once_and_never_authorizes_a_different_selection() {
        let tmp = tempfile::tempdir().unwrap();
        let base = tmp.path().to_path_buf();
        fs::write(base.join("cart.py"), "dirty = 1\n").unwrap();
        fs::write(base.join("test_cart.py"), "assert True\n").unwrap();
        let mut grant = source::Approval::default();
        grant.add("scope", ".").unwrap();
        let clock = Clock::new(Limits::new(10, 1024), Arc::new(AtomicBool::new(false)));
        let capture = || {
            let trace = Trace::new();
            let mark = trace.start(&clock, "snapshot", "working");
            let (scope, original) = Scope::seal(&base, &grant).unwrap();
            Capture {
                trace,
                mark,
                scope,
                original,
                grant: grant.clone(),
                base: base.clone(),
            }
        };
        let request = || {
            Setup::empty(
                crate::Selection {
                    base: base.clone(),
                    grant: grant.clone(),
                    ..Default::default()
                },
                Route::Local,
            )
            .request("chat", "Inspect cart.py".into())
        };
        let mut other = request();
        other.base.push("other");
        assert!(capture().take(&other).is_err());
        let mut restricted = request();
        restricted.grant.restrict();
        assert!(capture().take(&restricted).is_err());
        let mut selected = request();
        selected.test = Some("cart.py".into());
        selected.grant.pin_test("cart.py").unwrap();
        assert!(capture().take(&selected).is_err());
        let mut checked = request();
        checked.test = Some("test_cart.py".into());
        checked.grant.pin_test("test_cart.py").unwrap();
        let c = capture();
        let bytes = c.original["cart.py"].as_ptr();
        let (_, _, scope, original) = c.take(&checked).unwrap();
        assert_eq!(original["cart.py"].as_ptr(), bytes);
        let (independent, _) = Scope::seal(&base, &checked.grant).unwrap();
        assert_eq!(scope, independent);
        scope.guard(&original).unwrap();
        fs::write(base.join("cart.py"), "dirty = 2\n").unwrap();
        assert!(scope.guard(&original).is_err());
        fs::write(base.join("cart.py"), "dirty = 1\n").unwrap();
        fs::write(base.join("new.py"), "pass\n").unwrap();
        assert!(scope.guard(&original).is_err());
    }
}
