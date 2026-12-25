//! Narrow a single tree to exact files for the next agent task. The preview,
//! opening focus and required identity all refer to the same captured bytes.
use super::*;
use crate::{edit::Focus, policy::Right};
use serde_json::Value;

impl Session {
    pub(super) fn pick(
        &mut self,
        spec: &str,
        prior: Option<&Observation>,
        clock: &Clock,
        ui: &mut Ui,
    ) -> Result<Status> {
        if spec.is_empty() {
            return Err(Problem::blocked(
                "Use /pick matches, /pick PATH or /pick PATH:START-END,OTHER:LINE.",
            ));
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
        let selected = &self.setup.scope;
        let grant = selected.grant.narrow(&focus.paths(), |path| {
            selected
                .test
                .iter()
                .chain(&selected.regressions)
                .any(|test| test.eq_ignore_ascii_case(path))
        })?;
        clock.admit_controller(false)?;
        clock.limits.permit(Some(&selected.base), &[Right::Read])?;
        let (scope, original) = Scope::seal(&selected.base, &grant)?;
        if let Some(search) = prior {
            search.check_selection(&selected.grant, &scope, &original, clock)?;
        }
        let scope = Arc::new(scope);
        let mut workspace = Workspace::new(scope.clone(), original);
        let opening = focus.inspect(&mut workspace)?;

        // A subset of named files cannot discharge a tree pin. Reconcile
        // all requirements before preparing new pins or showing any lines.
        let mut required = selected.pins.clone();
        for prior in &self.required {
            required.require(prior)?;
        }
        let mut pins = required.reconcile(&scope, &workspace.original, clock)?;
        let previous = pins.len();
        for path in scope.entries.keys() {
            if !pins.iter().any(|p| p.path == *path) {
                let pin = Pin::file(path, &scope, &workspace.original, clock)?;
                required.require(&pin)?;
                pins.push(pin);
            }
        }
        let text = preview(&opening, &pins)?;
        scope.guard(&workspace.original)?;
        clock.guard()?;
        clock.limits.permit(Some(&selected.base), &[Right::Read])?;
        let status = ui.answer(&text, Value::Null)?;
        // Commit only after a complete preview and a successful output barrier.
        self.setup.scope.grant = grant;
        self.setup.focus = Some(spec.to_owned());
        self.required.extend(pins.into_iter().skip(previous));
        Ok(status)
    }
}

fn preview(opening: &Value, pins: &[Pin]) -> Result<String> {
    let views = match opening.get("ranges") {
        None => std::slice::from_ref(opening),
        Some(Value::Array(ranges)) if !ranges.is_empty() => ranges,
        _ => return Err(Problem::recovery("Missing opening ranges.")),
    };
    let mut text = String::new();
    for view in views {
        let (Some(path), Some(source), Some(editable)) = (
            view["path"].as_str(),
            view["text"].as_str(),
            view["editable"].as_bool(),
        ) else {
            return Err(Problem::recovery("Missing opening excerpt."));
        };
        let pin = pins
            .iter()
            .find(|p| p.path == path && !p.directory)
            .ok_or_else(|| Problem::recovery("Missing file identity."))?;
        let mode = if editable {
            "private edits allowed"
        } else {
            "read only"
        };
        let excerpt = source.trim_end_matches('\n').replace('\n', "\n  │ ");
        text.push_str(&format!(
            "Selected {path} · {mode} · whole file pinned {}\n  Opening lines {}–{}\n  │ {excerpt}\n",
            short(&pin.revision), view["start"], view["end"]
        ));
    }
    text.push_str("  The tree and filters are no longer selected. Configured checks remain.\n  /show  inspect permissions   /clear  reset selection and checks");
    Ok(text)
}
