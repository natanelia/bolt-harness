//! A separate one-use input path for an inert, reviewed package. A model
//! reply, command submission or previous prompt cannot supply the response.
use super::*;
use crate::{policy::Right, store};
use serde_json::json;
use std::path::Path;

impl Session {
    pub(super) fn export_reviewed(
        &mut self,
        task: &str,
        path: &Path,
        clock: &Clock,
        ui: &mut Ui,
    ) -> Result<Status> {
        ui.bind(task);
        clock.guard()?;
        let (project, _) = source::root(&self.setup.scope.base)?;
        clock
            .limits
            .permit(Some(&project), &[Right::Read, Right::Export])?;
        let db = store::Store::open(self.state.as_deref(), Some(&project), false)?;
        let r = db.read(task)?;
        if r.sandbox.is_some() {
            let access = self
                .lookup_access(clock)?
                .filter(|a| a.permissions == b's')
                .ok_or_else(|| {
                    Problem::blocked(
                        "Choose Sandboxed in /permissions to export a private sandbox diff.",
                    )
                })?;
            let seal = store::review_sandbox(
                &db,
                &r,
                &access,
                path,
                clock,
                |destination, seal| {
                    let exact = destination
                        .to_str()
                        .filter(|p| !p.chars().any(char::is_control))
                        .ok_or_else(|| Problem::blocked("Choose a readable UTF-8 destination."))?;
                    ui.review(&r, None)?;
                    ui.progress("export", json!({"sandboxed":true}), &format!(
                    "Export private diff · unverified\n  Destination  {exact}\n  Package      {seal}\n  Files        change.patch and sandbox.json with original paths\n  No changes will be applied."))?;
                    ui.confirm_notice(clock)?;
                    confirm::prompt(
                        ui,
                        clock,
                        self.plain,
                        &mut self.unfinished_confirmation,
                        "Export",
                    )
                    .map(drop)
                },
            )?;
            return ui.answer(
                &format!(
                    "Exported private diff · unverified · checkout untouched\n  Seal      {seal}"
                ),
                json!({"seal":seal,"host_changes":false,"verified":false,"sandboxed":true}),
            );
        }
        if r.scope.root != project
            || r.status != Status::Verified
            || r.limits.policy_id != clock.limits.policy_id
        {
            return Err(Problem::blocked(
                "Select a verified patch in this project under the current policy with /review TASK_ID.",
            ));
        }
        let result = store::review_export(&db, &r, path, clock, |destination, seal| {
            let grade = r.grade(false)?;
            let impact = r
                .impact()?
                .ok_or_else(|| Problem::blocked("No patch to export."))?;
            let feedback = db.feedback(&r)?;
            ui.review(&r, Some(impact))?;
            let reviewed = feedback
                .as_ref()
                .and_then(|row| row["action"].as_str())
                .unwrap_or("pending");
            let exact = destination
                .to_str()
                .ok_or_else(|| Problem::blocked("Choose a UTF-8 path."))?;
            if exact.chars().any(char::is_control) {
                return Err(Problem::blocked(
                    "Choose a destination without control characters.",
                ));
            }
            ui.progress("export", json!({}), &format!(
                "Verified patch · {}/{} passed · human review {reviewed}\n  Task         {task}\n  Revision     {}\n  Destination  {exact}\n  Package      {seal}\n  Files        patch, inverse, manifests and receipt · checkout untouched",
                grade.passed, grade.total, r.revision))?;
            ui.confirm_notice(clock)?;
            confirm::prompt(
                ui,
                clock,
                self.plain,
                &mut self.unfinished_confirmation,
                "Export",
            )?;
            if db.feedback(&r)? != feedback || db.read(task)? != r {
                return Err(Problem::stale(
                    "The receipt or review changed during confirmation.",
                ));
            }
            clock
                .limits
                .permit(Some(&project), &[Right::Read, Right::Export])
        })?;
        ui.answer(
            &format!("Exported verified patch and inverse · checkout untouched\n  Seal      {}\n  Read back with nymcode verify-export {task} --dir DIR", result.seal),
            json!({"seal":result.seal,"host_changes":false}),
        )
    }
}
