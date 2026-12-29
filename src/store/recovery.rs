//! Reconcile a lost local guest acknowledgement. Preserve the original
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
    #[serde(default, skip_serializing_if = "Option::is_none")]
    engine: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    stopped: Option<String>,
}
#[derive(clap::Args)]
pub struct Reconcile {
    id: String,
    /// Remove only the exact named, never-started NymCode container.
    #[arg(
        long,
        value_name = "FULL_CONTAINER_ID",
        conflicts_with = "remove_stopped"
    )]
    remove_unstarted: Option<String>,
    /// Remove one quiescent group or task launcher from a prior inspection.
    #[arg(long, value_name = "FULL_CONTAINER_ID", requires = "observed")]
    remove_stopped: Option<String>,
    /// Digest of the exact stopped invocation shown by reconcile.
    #[arg(long, value_name = "STATE_DIGEST", requires = "remove_stopped")]
    observed: Option<String>,
}

impl Reconcile {
    pub fn run(&self, state: Option<&Path>, clock: &Clock, ui: &mut Ui) -> Result<Status> {
        ui.bind(&self.id);
        let id = self
            .remove_unstarted
            .as_deref()
            .or(self.remove_stopped.as_deref());
        if self.remove_unstarted.is_some() && self.remove_stopped.is_some()
            || self.remove_stopped.is_some() != self.observed.is_some()
            || id.is_some_and(|v| !valid_hex(v, 64))
            || self.observed.as_ref().is_some_and(|v| !valid_hex(v, 64))
        {
            return Err(Problem::blocked(
                "Supply the exact full ID and state shown by nymcode reconcile.",
            ));
        }
        // Reconciliation can close a lost cleanup acknowledgement, even on a
        // read-only inspection. Serialize the whole operation with maintenance.
        let store = Store::open_with(state, None, false, cfg!(target_os = "linux"))?;
        store.reconcile(
            &self.id,
            id.map(|v| (v, self.observed.as_deref())),
            clock,
            ui,
        )
    }
}

impl Cleanup {
    fn valid(&self) -> bool {
        valid_hex(&self.task, 32)
            && valid_hex(&self.effect, 32)
            && valid_hex(&self.request, 64)
            && valid_hex(&self.container, 64)
            && self.engine.as_ref().is_none_or(|v| valid_hex(v, 64))
            && self
                .stopped
                .as_ref()
                .is_none_or(|v| self.engine.is_some() && valid_hex(v, 64))
    }

    fn approval(&self) -> (&str, Option<&str>) {
        (&self.container, self.stopped.as_deref())
    }

    fn instruction(&self) -> String {
        if let Some(state) = &self.stopped {
            format!(
                "nymcode reconcile {} --remove-stopped {} --observed {state}",
                self.task, self.container
            )
        } else {
            format!(
                "nymcode reconcile {} --remove-unstarted {}",
                self.task, self.container
            )
        }
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
struct PendingGuest<'a> {
    effect: &'a str,
    request: &'a str,
    engine: Option<&'a str>,
}

impl PendingGuest<'_> {
    fn require_engine(&self, current: &str) -> Result<()> {
        if self.engine != Some(current) || !valid_hex(current, 64) {
            return Err(Problem::recovery(
                "The pending guest belongs to an unknown or different engine. No removal.",
            ));
        }
        Ok(())
    }
}

fn guest_effect<'a>(r: &'a Receipt, dispatch: Option<&'a Dispatch>) -> Result<PendingGuest<'a>> {
    if let Some(lease) = &r.launcher {
        if r.status != Status::Unresolved || !lease.matches(r) {
            return Err(damaged());
        }
        return Ok(PendingGuest {
            effect: &lease.effect,
            request: &lease.request,
            engine: Some(&lease.engine),
        });
    }
    let effect = r
        .pending
        .as_deref()
        .ok_or_else(|| Problem::blocked("This task has no pending effect."))?;
    let record = dispatch.ok_or_else(damaged)?;
    if !matches!(
        record.operation.as_str(),
        "guest" | "guest_group" | "sandbox"
    ) {
        return Err(Problem::recovery(
            "Provider usage requires separate reconciliation with the provider. No retry.",
        ));
    }
    if r.limits.task_launcher {
        return Err(Problem::recovery(
            "A logical guest run cannot identify a task launcher. No removal.",
        ));
    }
    let request = &record.request;
    let matched = if record.operation == "sandbox" {
        r.sandbox.as_ref().is_some_and(|s| {
            s.runs
                .iter()
                .any(|(id, digest)| id == effect && digest == request)
        })
    } else if record.operation == "guest_group" {
        let plan = r.frozen.as_ref().ok_or_else(damaged)?;
        r.limits.group_launcher
            && plan
                .ordered_group_digest(&r.revision, r.first_test(&r.revision))
                .as_ref()
                == Some(request)
    } else {
        let plan = r.frozen.as_ref().ok_or_else(damaged)?;
        !r.limits.group_launcher
            && (0..plan.plan.members())
                .any(|index| plan.guest_digest(index, &r.revision).as_ref() == Some(request))
    };
    if !matched || r.status != Status::Unresolved || !valid_hex(effect, 32) {
        return Err(Problem::recovery(
            "The original guest dispatch does not match this runtime.",
        ));
    }
    Ok(PendingGuest {
        effect,
        request,
        engine: record.engine.as_deref(),
    })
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
        if bytes != payload(&action, phase) || action.task != task || !action.valid() {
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
    fn reconcile(
        &self,
        task: &str,
        approved: Option<(&str, Option<&str>)>,
        clock: &Clock,
        ui: &mut Ui,
    ) -> Result<Status> {
        clock.guard()?;
        let (r, dispatch) = self.load(task)?;
        r.authority()?;
        let pending = guest_effect(&r, dispatch.as_ref())?;
        let PendingGuest {
            effect, request, ..
        } = pending;
        let group_python = if r.limits.group_launcher || r.limits.task_launcher {
            Some(
                r.frozen
                    .as_ref()
                    .and_then(|plan| plan.plan.request(0))
                    .ok_or_else(damaged)?
                    .entry
                    .ends_with(".py"),
            )
        } else {
            None
        };
        let intent = self.cleanup_entry(task, "cleanup")?;
        let proof = self.cleanup_entry(task, "resolved")?;
        if let Some(a) = &intent
            && (a.effect != effect
                || a.request != request
                || a.image != guest::IMAGE
                || pending.engine.is_some() && pending.engine != a.engine.as_deref()
                || a.stopped.is_some() && group_python.is_none()
                || approved.is_some_and(|permit| permit != a.approval()))
        {
            return Err(damaged());
        }
        if proof.is_some() && proof != intent {
            return Err(damaged());
        }
        let resolved = |a: &Cleanup| {
            json!({"effect":a.effect,"container":a.container,
            "resolution":if a.stopped.is_some() {"stopped_launcher_absent"} else {"unused_guest_absent"},
            "observed":a.stopped,"original_status":r.status,"verified":false,
            "other_pending":r.pending.as_deref().filter(|id| *id != effect),
            "retried":false,"host_changes":false,"next":"Use a new check for any verification claim."})
        };
        let done = if r.pending.as_deref().is_some_and(|id| id != effect) {
            "Guest cleanup recorded · the other effect remains unresolved · no verification or retry"
        } else {
            "Guest cleanup recorded · original check remains unverified · no retry"
        };
        let report = |ui: &mut Ui, a: &Cleanup| {
            if r.pending.as_deref().is_some_and(|id| id != effect) {
                ui.report(Status::Unresolved, done, resolved(a))
            } else {
                ui.answer(done, resolved(a))
            }
        };
        if let Some(a) = proof {
            return report(ui, &a);
        }
        // A completed historical proof can be displayed above. A legacy
        // launch with no original pin confers no new authority on restart.
        if pending.engine.is_none() {
            return Err(Problem::recovery(
                "The original guest engine was not recorded. No removal.",
            ));
        }
        let engine = guest::ready(clock)
            .map_err(|_| {
                Problem::recovery("The original guest engine cannot be verified. No removal.")
            })?
            .binding()
            .to_owned();
        pending.require_engine(&engine)?;
        let id = guest::list(effect, clock)?;
        if id.is_empty() {
            if let Some(a) = intent {
                // The exact target and intended removal were already durable.
                // Never repeat an external write following a lost reply.
                guest::confirm_absent(effect, &a.container, &engine, clock)?;
                r.authority()?;
                self.persist_cleanup(&a, "resolved")?;
                return report(ui, &a);
            }
            return Err(Problem::recovery(
                "No matching guest was observed. A missing creation reply is still unresolved.",
            ));
        }
        let stopped = guest::inspect_cleanup(effect, &id, group_python, clock)?;
        let action = Cleanup {
            task: task.to_owned(),
            effect: effect.to_owned(),
            request: request.to_owned(),
            container: id.clone(),
            image: guest::IMAGE.into(),
            engine: Some(engine.clone()),
            stopped,
        };
        if intent.as_ref().is_some_and(|a| a != &action) {
            return Err(damaged());
        }
        clock.guard()?;
        r.authority()?;
        let stopped = action.stopped.is_some();
        let description = if stopped {
            "Stopped test launcher"
        } else {
            "Never started"
        };
        ui.progress(
            if stopped { "stopped_launcher" } else { "unused_guest" },
            json!({"effect":effect,"container":id,"image":guest::IMAGE,"started":stopped,"observed":action.stopped}),
            &format!("{description} · {id}"),
        )?;
        if approved != Some(action.approval()) {
            return Err(Problem::recovery(format!(
                "No guest removed. To remove only the observed container run {}",
                action.instruction()
            )));
        }
        clock.guard()?;
        if intent.is_none() {
            self.persist_cleanup(&action, "cleanup")?;
        }
        guest::remove_observed(
            effect,
            &id,
            &engine,
            group_python,
            action.stopped.as_deref(),
            clock,
            || {
                // Revalidate all bindings and approvals after the durability
                // barrier and the last blocking daemon round trip.
                let (again, open) = self.load(task)?;
                if again != r
                    || guest_effect(&again, open.as_ref())? != pending
                    || self.cleanup_entry(task, "cleanup")?.as_ref() != Some(&action)
                    || self.cleanup_entry(task, "resolved")?.is_some()
                {
                    return Err(damaged());
                }
                again.authority()?;
                clock.guard()
            },
        )?;
        self.persist_cleanup(&action, "resolved")?;
        report(ui, &action)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn cleanup_is_scoped_to_the_engine_recorded_before_dispatch() {
        let id = "3".repeat(64);
        let pending = PendingGuest {
            effect: "task",
            request: "request",
            engine: Some(&id),
        };
        assert!(pending.require_engine(&id).is_ok());
        for other in ["", &"4".repeat(64)] {
            assert!(pending.require_engine(other).is_err());
        }
        let legacy = PendingGuest {
            engine: None,
            ..pending
        };
        assert!(legacy.require_engine(&id).is_err());
        let malformed = PendingGuest {
            engine: Some("unconfirmed"),
            ..pending
        };
        assert!(malformed.require_engine("unconfirmed").is_err());
    }

    #[test]
    fn stopped_authority_cannot_be_used_for_another_invocation_or_for_creation() {
        let mut a = Cleanup {
            task: "a".repeat(32),
            effect: "b".repeat(32),
            request: "c".repeat(64),
            container: "d".repeat(64),
            image: guest::IMAGE.into(),
            engine: Some("e".repeat(64)),
            stopped: Some("f".repeat(64)),
        };
        assert!(a.valid());
        assert!(a.instruction().contains("--remove-stopped"));
        assert!(a.instruction().contains("--observed"));
        assert_ne!(a.approval(), (a.container.as_str(), None));
        let original = payload(&a, "cleanup");
        a.stopped = Some("1".repeat(64));
        assert_ne!(payload(&a, "cleanup"), original);
        a.engine = None;
        assert!(!a.valid());
        a.stopped = None;
        assert!(a.valid());
        assert!(a.instruction().contains("--remove-unstarted"));
        let old = String::from_utf8(payload(&a, "cleanup")).unwrap();
        assert!(!old.contains("stopped") && !old.contains("engine"));
    }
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
            engine: None,
            stopped: None,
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
