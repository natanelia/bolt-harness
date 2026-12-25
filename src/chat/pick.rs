//! Narrow a single tree to one file for the next agent task. The preview,
//! opening focus and required identity all refer to the same captured bytes.
use super::*;
use crate::{edit::Focus, policy::Right};
use serde_json::Value;

impl Session {
    pub(super) fn pick(&mut self, spec: &str, clock: &Clock, ui: &mut Ui) -> Result<Status> {
        if spec.is_empty() || spec.contains(',') {
            return Err(Problem::blocked("Use /pick PATH or /pick PATH:START-END."));
        }
        if self.setup.scope.from.is_some() || self.setup.scope.fork.is_some() {
            return Err(Problem::blocked(
                "Select /base before narrowing a live directory.",
            ));
        }
        if self.setup.follow.is_some()
            || !self.setup.focus_queries.is_empty()
            || self
                .setup
                .focus
                .as_deref()
                .is_some_and(|focus| focus != spec)
        {
            return Err(Problem::blocked(
                "Clear /focus, /focus-query or /follow before choosing a new opening view.",
            ));
        }

        let focus = Focus::parse(spec)?;
        let path = spec.split_once(':').map_or(spec, |(p, _)| p);
        let selected = &self.setup.scope;
        let is_check = selected
            .test
            .iter()
            .chain(&selected.regressions)
            .any(|test| test.eq_ignore_ascii_case(path));
        let grant = selected.grant.narrow(path, is_check)?;
        clock.admit_controller(false)?;
        clock.limits.permit(Some(&selected.base), &[Right::Read])?;
        let (scope, original) = Scope::seal(&selected.base, &grant)?;
        let scope = Arc::new(scope);
        let mut workspace = Workspace::new(scope.clone(), original);
        let opening = focus.inspect(&mut workspace)?;
        let pin = Pin::file(path, &scope, &workspace.original, clock)?;

        // An explicit tree pin cannot be discharged by this one file.
        // Reconcile all requirements against the smaller scope first.
        let mut required = selected.pins.clone();
        for prior in &self.required {
            required.require(prior)?;
        }
        let already = required
            .reconcile(&scope, &workspace.original, clock)?
            .contains(&pin);
        if !already {
            required.require(&pin)?;
        }
        let mode = if grant.readonly() {
            "read only"
        } else {
            "private edits allowed"
        };
        let source = opening["text"]
            .as_str()
            .ok_or_else(|| Problem::recovery("No opening excerpt for the selected file."))?;
        let excerpt = source.trim_end_matches('\n').replace('\n', "\n  │ ");
        let text = format!(
            "Selected {path} · {mode} · whole file pinned {}\n  Opening lines {}–{}\n  │ {excerpt}\n  The tree and filters are no longer selected. Configured checks remain.\n  /show  inspect permissions   /clear  reset selection and checks",
            short(&pin.revision),
            opening["start"],
            opening["end"]
        );
        scope.guard(&workspace.original)?;
        clock.guard()?;
        clock.limits.permit(Some(&selected.base), &[Right::Read])?;
        let status = ui.answer(&text, Value::Null)?;
        // Commit only after a complete preview and a successful output barrier.
        self.setup.scope.grant = grant;
        self.setup.focus = Some(spec.to_owned());
        if !already {
            self.required.push(pin);
        }
        Ok(status)
    }
}
