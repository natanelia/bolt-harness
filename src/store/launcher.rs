//! A stopped read-only container may be held across independent guest and
//! provider effects. Retirement closes only this hold. It cannot release a
//! pending model reservation, retry a lost reply or authorize a restart.
use super::*;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct LauncherLease {
    pub effect: String,
    pub engine: String,
    pub request: String,
}

impl LauncherLease {
    pub fn new(r: &Receipt, engine: String) -> Result<Self> {
        let effect = id()?;
        let request = Self::binding(r, &engine, &effect)
            .ok_or_else(|| Problem::blocked("Invalid launcher binding."))?;
        Ok(Self {
            effect,
            engine,
            request,
        })
    }

    fn binding(r: &Receipt, engine: &str, effect: &str) -> Option<String> {
        if !valid_hex(engine, 64)
            || !valid_hex(effect, 32)
            || !r.limits.task_launcher
            || r.limits.group_launcher
        {
            return None;
        }
        let content = r
            .frozen
            .as_ref()?
            .task_digest(&r.scope.revision, r.limits.max_guest_runs?)?;
        Some(hash_json(
            "bolt.launcher-lease/1",
            &(&r.task, &r.limits, content, engine, effect),
        ))
    }

    pub(super) fn matches(&self, r: &Receipt) -> bool {
        Self::binding(r, &self.engine, &self.effect).as_ref() == Some(&self.request)
    }
}

impl Receipt {
    pub(crate) fn outstanding(&self) -> bool {
        self.pending.is_some() || self.launcher.is_some() || self.host.is_none()
    }

    pub(crate) fn unresolved_effects(&self) -> Vec<&str> {
        self.pending
            .iter()
            .map(String::as_str)
            .chain(self.launcher.iter().map(|lease| lease.effect.as_str()))
            .chain(self.host.is_none().then_some(self.task.as_str()))
            .collect()
    }
}

// Older physical launches did not save the engine. Retain read-only
// replay, but never mix a legacy launch with one bound to a daemon.
#[derive(Default)]
enum Identity {
    #[default]
    Unseen,
    Legacy,
    Pinned(String),
}

impl Identity {
    fn observe(&mut self, engine: Option<&str>) -> Result<()> {
        match (&*self, engine) {
            (Self::Unseen, Some(id)) if valid_hex(id, 64) => *self = Self::Pinned(id.to_owned()),
            (Self::Unseen, None) => *self = Self::Legacy,
            (Self::Legacy, None) => (),
            (Self::Pinned(previous), Some(id)) if previous == id => (),
            _ => return Err(damaged()),
        }
        Ok(())
    }
}

#[derive(Default)]
pub(super) struct Holds {
    physical: Identity,
    issued: Option<LauncherLease>,
    retired: bool,
    starts: Vec<(String, String)>,
}

impl Holds {
    pub(super) fn held(&self) -> Option<&LauncherLease> {
        self.issued.as_ref().filter(|_| !self.retired)
    }

    pub(super) fn open(&mut self, lease: LauncherLease) -> Result<()> {
        if self.issued.is_some()
            || !valid_hex(&lease.request, 64)
            || !valid_hex(&lease.engine, 64)
            || !valid_hex(&lease.effect, 32)
        {
            return Err(damaged());
        }
        self.issued = Some(lease);
        Ok(())
    }

    pub(super) fn close(&mut self, effect: &str, active: Option<&Dispatch>) -> Result<()> {
        if self.held().is_none_or(|l| l.effect != effect)
            || active.is_some_and(|d| {
                matches!(d.operation.as_str(), "guest" | "guest_group" | "sandbox")
            })
        {
            return Err(damaged());
        }
        self.retired = true;
        Ok(())
    }

    pub(super) fn intent(
        &mut self,
        operation: &str,
        effect: &str,
        revision: &str,
        engine: Option<&str>,
    ) -> Result<()> {
        if self.issued.is_none() && matches!(operation, "guest" | "guest_group" | "sandbox") {
            return self.physical.observe(engine);
        }
        if engine.is_some() {
            return Err(damaged());
        }
        if self.issued.is_none() {
            return Ok(());
        }
        match operation {
            "guest_group" | "sandbox" => Err(damaged()),
            "guest" if self.retired || self.starts.len() >= 36 => Err(damaged()),
            "guest" => {
                self.starts.push((effect.to_owned(), revision.to_owned()));
                Ok(())
            }
            _ => Ok(()),
        }
    }

    pub(super) fn valid(&self, r: &Receipt) -> bool {
        if r.launcher.as_ref() != self.held() || (r.outstanding() && r.status != Status::Unresolved)
        {
            return false;
        }
        let Some(issued) = &self.issued else {
            // Admission may have been denied before a launcher was needed.
            return !r.limits.task_launcher
                || (!r.limits.group_launcher
                    && r.usage.guest_attempts == 0
                    && r.status != Status::Verified);
        };
        if !issued.matches(r)
            || self.starts.len() != r.usage.guest_attempts as usize
            || r.limits
                .max_guest_runs
                .is_none_or(|n| self.starts.len() > usize::from(n))
        {
            return false;
        }
        // A valid launch has a distinct logical effect per start, even
        // though Docker reports a single physical container identity.
        let mut starts = self.starts.iter().enumerate();
        let mut opened = false;
        let mut closed = false;
        for span in &r.trace.spans {
            let effect = span.metrics.effect_id.as_ref();
            match span.operation.as_str() {
                "launcher_open"
                    if !opened && span.outcome == "complete" && effect == Some(&issued.effect) =>
                {
                    opened = true
                }
                "launcher_cleanup"
                    if opened
                        && !closed
                        && (span.outcome == "complete") == self.retired
                        && effect == Some(&issued.effect) =>
                {
                    closed = true;
                }
                "launcher_open" | "launcher_cleanup" => return false,
                "baseline" | "candidate" if effect.is_some() => {
                    let Some((index, (id, revision))) = starts.next() else {
                        return false;
                    };
                    if !opened
                        || closed
                        || effect != Some(id)
                        || &span.revision != revision
                        || span
                            .metrics
                            .guest
                            .as_ref()
                            .is_some_and(|g| g.restarted != (index > 0))
                    {
                        return false;
                    }
                }
                _ => (),
            }
        }
        opened && closed && starts.next().is_none()
    }
}
