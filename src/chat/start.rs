//! An unscoped conversational request can start with a local project preview.
//! A single request may answer or edit. A second fresh input approves
//! this request's exact files, check, route and limits. No grant is retained.
use super::*;
use crate::policy::Right;
use serde_json::json;
use std::fmt::Write as _;

impl Session {
    /// A fresh goal can preview the project. Never expand an existing
    /// selection, check, continuation, or explicit scope to the entire tree.
    pub(super) fn offer_preview(&self, line: &str) -> bool {
        let setup = &self.setup;
        let selection = &setup.scope;
        !line.trim_start().starts_with('/')
            && selection.grant.summary().is_empty()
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
        let mut edit = match mode {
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
        let (mut scope, mut original) = Scope::seal(&project, &setup.scope.grant).map_err(|p| {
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
            (scope, original) = Scope::seal(&project, &setup.scope.grant)?;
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
        let mut request = setup.request(intent, goal);
        clock.limits.authorize_request(&request)?;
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
                "Bedrock · {} · {model} · metered AWS charges · invoice unknown",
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
        let preview = Preview {
            lines,
            plain: self.plain,
            pending: &mut self.unfinished_confirmation,
        };
        crate::agent::run_planned(request, self.state.as_deref(), &clock, ui, Some(preview))
    }
}

/// A one-shot terminal prompt. Both the account and the source have already
/// been frozen by the same path that will perform the task.
pub(crate) struct Preview<'a> {
    lines: String,
    plain: bool,
    pending: &'a mut bool,
}

impl Preview<'_> {
    pub(crate) fn confirm(
        mut self,
        task: &crate::store::Receipt,
        ui: &mut Ui,
        clock: &Clock,
    ) -> Result<()> {
        clock.guard()?;
        if let Some(local) = &task.local {
            let _ = write!(
                self.lines,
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
                self.lines,
                "\n  Estimate   {} · {} micro-USD shared planning limit",
                printable(&rates.account_label),
                rates.limit_microusd
            );
        }
        ui.event("preview", json!({}), &self.lines)?;
        ui.confirm_notice(clock)?;
        confirm::prompt(ui, clock, self.plain, self.pending, "Request")?;
        ui.previewed(task);
        Ok(())
    }
}
