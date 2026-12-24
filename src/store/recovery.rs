//! Reconcile a missing local creation acknowledgement. Preserve the original
//! journal and verdict. This path has no model, patch import or guest start.
use super::*;
use crate::{guest, ui::Ui};

#[derive(Clone, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Cleanup {
    task: String,
    effect: String,
    request: String,
    container: String,
    image: String,
}

fn guest_effect(r: &Receipt, dispatch: Option<Dispatch>) -> Result<(&str, String)> {
    let effect = r
        .pending
        .as_deref()
        .ok_or_else(|| Problem::blocked("This task has no pending effect."))?;
    let record = dispatch.ok_or_else(damaged)?;
    if !matches!(record.operation.as_str(), "guest" | "guest_group") {
        return Err(Problem::recovery(
            "Subscription usage requires separate reconciliation with the provider. No retry.",
        ));
    }
    let plan = r.frozen.as_ref().ok_or_else(damaged)?;
    let request = record.request;
    let matched = if record.operation == "guest_group" {
        r.limits.group_launcher && plan.group_digest(&r.revision).as_ref() == Some(&request)
    } else {
        !r.limits.group_launcher
            && (0..plan.plan.members())
                .any(|index| plan.guest_digest(index, &r.revision).as_ref() == Some(&request))
    };
    if !matched || r.status != Status::Unresolved || !valid_hex(effect, 32) {
        return Err(Problem::recovery(
            "The original guest dispatch does not match this runtime.",
        ));
    }
    Ok((effect, request))
}

fn payload(action: &Cleanup, phase: &str) -> Vec<u8> {
    let digest = hash_json("bolt.cleanup/1", &(phase, action));
    serde_json::to_vec(&json!({"phase":phase,"action":action,"digest":digest})).unwrap()
}

impl Store {
    fn cleanup_entry(&self, task: &str, phase: &str) -> Result<Option<Cleanup>> {
        let path = format!("{task}.{phase}");
        match self.dir.symlink_metadata(&path) {
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(None),
            Err(_) => return Err(damaged()),
            Ok(_) => (),
        }
        let bytes = read_checked(&self.dir, &path, 2048).map_err(|_| damaged())?;
        let v: Value = crate::wire::parse(&bytes).map_err(|_| damaged())?;
        let action: Cleanup = serde_json::from_value(v["action"].clone()).map_err(|_| damaged())?;
        if bytes != payload(&action, phase)
            || action.task != task
            || !valid_hex(&action.container, 64)
        {
            return Err(damaged());
        }
        Ok(Some(action))
    }
    fn persist_cleanup(&self, action: &Cleanup, phase: &str) -> Result<()> {
        put(
            &self.dir,
            &format!("{}.{phase}", action.task),
            &payload(action, phase),
        )
        .map_err(|_| {
            Problem::recovery(
                "Cannot durably record guest cleanup. Inspect again before proceeding.",
            )
        })?;
        if self.cleanup_entry(&action.task, phase)?.as_ref() != Some(action) {
            return Err(damaged());
        }
        Ok(())
    }
    pub fn reconcile(
        &self,
        task: &str,
        approved: Option<&str>,
        clock: &Clock,
        ui: &mut Ui,
    ) -> Result<Status> {
        if approved.is_some_and(|v| !valid_hex(v, 64)) {
            return Err(Problem::blocked(
                "Use the full container ID shown by bh reconcile.",
            ));
        }
        let (r, dispatch) = self.load(task)?;
        let (effect, request) = guest_effect(&r, dispatch)?;
        let intent = self.cleanup_entry(task, "cleanup")?;
        let proof = self.cleanup_entry(task, "resolved")?;
        if let Some(a) = &intent
            && (a.effect != effect
                || a.request != request
                || a.image != guest::IMAGE
                || approved.is_some_and(|id| id != a.container))
        {
            return Err(damaged());
        }
        if proof.is_some() && proof != intent {
            return Err(damaged());
        }
        let resolved = |a: &Cleanup| {
            json!({"effect":a.effect,"container":a.container,
            "resolution":"unused_guest_absent","original_status":r.status,"verified":false,
            "retried":false,"host_changes":false,"next":"Use a new check for any verification claim."})
        };
        let done = "Unused guest cleanup recorded · original check remains unverified · no retry";
        if let Some(a) = proof {
            return ui.answer(done, resolved(&a));
        }
        // A bare absence immediately after a lost acknowledgement cannot
        // prove the daemon has finished its work. Require a positive match.
        guest::ready(clock)?;
        let id = guest::list(effect, clock)?;
        if id.is_empty() {
            if let Some(a) = intent {
                // Positive identity and the intended removal are already durable.
                // Do not repeat an external write after a lost response.
                self.persist_cleanup(&a, "resolved")?;
                return ui.answer(done, resolved(&a));
            }
            return Err(Problem::recovery(
                "No matching guest was observed. A missing creation reply is still unresolved.",
            ));
        }
        guest::require_created(effect, &id, clock)?;
        let action = Cleanup {
            task: task.to_owned(),
            effect: effect.to_owned(),
            request,
            container: id.clone(),
            image: guest::IMAGE.into(),
        };
        if intent.as_ref().is_some_and(|a| a != &action) {
            return Err(damaged());
        }
        ui.progress(
            "unused_guest",
            json!({"effect":effect,"container":id,"image":guest::IMAGE,"started":false}),
            &format!("Never started · {id}"),
        )?;
        if approved != Some(id.as_str()) {
            return Err(Problem::recovery(format!(
                "No guest removed. To remove this exact unused container run bh reconcile {task} --remove-unstarted {id}"
            )));
        }
        clock.guard()?;
        if intent.is_none() {
            self.persist_cleanup(&action, "cleanup")?;
        }
        // Recheck the exact journal intent and container after the durability
        // barrier. A changed ID, uncertain controller or running guest blocks.
        let (again, open) = self.load(task)?;
        if again != r || guest_effect(&again, open)?.0 != effect {
            return Err(damaged());
        }
        clock.guard()?;
        guest::remove_created(effect, &id, clock)?;
        self.persist_cleanup(&action, "resolved")?;
        ui.answer(done, resolved(&action))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn cleanup_is_create_only_bound_to_task_and_damaged_records_fail_closed() {
        let temp = tempfile::tempdir().unwrap();
        let store = Store::open(Some(&temp.path().join("private")), None, true).unwrap();
        let task = "a".repeat(32);
        let a = Cleanup {
            task: task.clone(),
            effect: "b".repeat(32),
            request: "c".repeat(64),
            container: "d".repeat(64),
            image: guest::IMAGE.into(),
        };
        assert!(store.cleanup_entry(&task, "cleanup").unwrap().is_none());
        store.persist_cleanup(&a, "cleanup").unwrap();
        assert!(store.persist_cleanup(&a, "cleanup").is_err());
        let data = payload(&a, "resolved");
        let path = temp.path().join(format!("private/{task}.resolved"));
        for n in [0, 1, data.len() - 1] {
            std::fs::write(&path, &data[..n]).unwrap();
            assert!(store.cleanup_entry(&task, "resolved").is_err());
        }
        std::fs::write(&path, payload(&a, "cleanup")).unwrap();
        assert!(store.cleanup_entry(&task, "resolved").is_err());
        std::fs::write(&path, &data).unwrap();
        assert_eq!(store.cleanup_entry(&task, "resolved").unwrap(), Some(a));
    }
}
