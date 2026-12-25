//! Human feedback is local to the reviewed candidate. This path never
//! runs a model, releases a patch or grants authority to the next task.
use super::*;
use crate::{
    policy::Right,
    store::{Judgment, Store, Timing},
};
use serde_json::json;

impl Session {
    pub(super) fn decide(
        &mut self,
        task: &str,
        choice: Judgment,
        clock: &Clock,
        ui: &mut Ui,
    ) -> Result<Status> {
        ui.bind(task);
        clock.guard()?;
        let (project, _) = source::root(&self.setup.scope.base)?;
        clock.limits.permit(Some(&project), &[Right::Read])?;
        let store = Store::open(self.state.as_deref(), Some(&project), false)?;
        let r = store.read(task)?;
        if r.scope.root != project || r.limits.policy_id != clock.limits.policy_id {
            return Err(Problem::blocked(
                "Select a patch in this project under the current policy.",
            ));
        }
        if store.feedback(&r)?.is_some() {
            return Err(Problem::blocked(
                "This task already has a review. Use /review to inspect it.",
            ));
        }
        let impact = r
            .impact()?
            .ok_or_else(|| Problem::blocked("No private patch to assess."))?;
        if r.patch.is_empty() {
            return Err(Problem::blocked("No private patch to assess."));
        }
        clock.guard()?;
        ui.review(&r, Some(impact))?;
        ui.event("summary", json!({}), &ui.result_text(&r, None))?;
        let action = choice.label();
        ui.progress("decision", json!({}), &format!(
            "Record {action} for {task}\n  Candidate   {}\n  Local feedback only · verdict unchanged · no export or checkout write\n  Records time at the confirmation prompt. Only one review per task.",
            r.revision
        ))?;
        ui.confirm_notice(clock)?;
        let ms = confirm::prompt(
            ui,
            clock,
            self.plain,
            &mut self.unfinished_confirmation,
            "Review",
        )?;
        store.note(&r, choice, &r.revision, ms, Timing::PromptElapsed, clock)?;
        ui.answer(
            &format!("Recorded {action} · {ms} ms at confirmation prompt\n  Task       {task}\n  Candidate  {}\n  Verdict    {} · checkout untouched", r.revision, r.status.title()),
            json!({"task":task,"revision":r.revision,"action":action,"review_ms":ms,
                   "time_source":"prompt_elapsed","verdict":r.status,"host_changes":false}),
        )
    }
}
