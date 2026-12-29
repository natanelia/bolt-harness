//! Optional cold restart of the outer read-only container. Every member
//! starts a new PID 1, QEMU process, tmpfs and guest. The durable parent
//! intent remains outstanding until the container is demonstrably gone.
use super::*;

pub struct Launcher {
    effect: String,
    group: bool,
    id: Option<String>,
    python: Option<bool>,
    starts: u8,
    limit: u8,
    engine: Engine,
    stopped: Option<String>,
    // Cleanup is a one-way transition. An unacknowledged create or remove
    // can never become success just because a caller runs close again.
    retired: Option<Result<()>>,
}
impl Launcher {
    pub fn new(engine: &Engine, effect: &str, group: bool) -> Result<Self> {
        if !valid_hex(effect, 32) {
            return Err(Problem::blocked("Invalid effect binding."));
        }
        Ok(Self {
            effect: effect.into(),
            group,
            id: None,
            python: None,
            starts: 0,
            limit: if group { 4 } else { 1 },
            engine: engine.clone(),
            stopped: None,
            retired: None,
        })
    }
    pub fn for_task(engine: &Engine, effect: &str, limit: u8) -> Result<Self> {
        if !(1..=36).contains(&limit) {
            return Err(Problem::blocked("Invalid task launcher limit."));
        }
        let mut holder = Self::new(engine, effect, true)?;
        holder.limit = limit;
        Ok(holder)
    }

    pub fn effect(&self) -> &str {
        &self.effect
    }

    fn active(&self) -> Result<()> {
        match &self.retired {
            Some(Err(issue)) => Err(issue.clone()),
            Some(Ok(())) => Err(Problem::blocked("The launcher has already closed.")),
            None => Ok(()),
        }
    }

    fn created(&mut self, result: Result<String>) -> Result<()> {
        self.active()?;
        match result {
            Ok(id) => {
                self.id = Some(id);
                Ok(())
            }
            Err(problem) => {
                self.retired = Some(Err(problem.clone()));
                Err(problem)
            }
        }
    }

    pub fn close(&mut self, clock: &Clock) -> Result<()> {
        self.close_with(|engine, effect, id| {
            // An empty listing on a different daemon cannot establish
            // teardown. Preserve the original hold on any uncertainty.
            if Engine::read(clock, true).as_ref() != Ok(engine) {
                return Err(Problem::recovery(
                    "Guest engine unavailable or changed. No removal.",
                ));
            }
            settle(effect, id, clock)?;
            confirm_id_absent(id, engine.binding(), clock, true)
                .map_err(|_| Problem::recovery("Guest removal remains unconfirmed."))
        })
    }

    fn close_with(&mut self, remove: impl FnOnce(&Engine, &str, &str) -> Result<()>) -> Result<()> {
        if let Some(outcome) = &self.retired {
            return outcome.clone();
        }
        let outcome = self
            .id
            .as_ref()
            .map_or(Ok(()), |id| remove(&self.engine, &self.effect, id));
        self.retired = Some(outcome.clone());
        outcome
    }

    fn check_stopped(&self, clock: &Clock) -> Result<String> {
        let id = self
            .id
            .as_deref()
            .ok_or_else(|| Problem::recovery("Missing launcher identity."))?;
        let description = describe(id, clock)?;
        if !stopped(&description, id, &self.effect, self.python == Some(true)) {
            return Err(Problem::blocked(
                "Launcher identity, writable storage, exit or isolation changed. No restart.",
            ));
        }
        Ok(description)
    }

    fn check_engine(&self, clock: &Clock, m: &mut Metrics) -> Result<()> {
        let start = clock.elapsed();
        let result = self.engine.recheck(clock);
        let time = &mut m.guest.as_mut().unwrap().engine_check_us;
        *time = Some(
            time.unwrap_or_default()
                .saturating_add(clock.elapsed().saturating_sub(start)),
        );
        result
    }

    fn prepare(&mut self, task: &Request, clock: &Clock, m: &mut Metrics) -> Result<()> {
        clock.admit()?;
        let python = task.entry.ends_with(".py");
        if self.starts >= self.limit {
            return Err(Problem::exhausted("Launcher start allowance exhausted."));
        }
        self.check_engine(clock, m)?;
        if self.starts == 0 {
            self.created(create(&self.effect, task, clock, m, self.group))?;
            self.python = Some(python);
        } else {
            if !self.group || self.python != Some(python) || self.stopped.is_none() {
                return Err(Problem::blocked("Incompatible launcher restart."));
            }
            let start = clock.elapsed();
            let checked = self.check_stopped(clock)?;
            m.guest.as_mut().unwrap().restart_check_us =
                Some(clock.elapsed().saturating_sub(start));
            if self.stopped.as_ref() != Some(&checked) {
                return Err(Problem::blocked(
                    "The stopped launcher changed after inspection.",
                ));
            }
        }
        Ok(())
    }

    pub fn invoke(
        &mut self,
        task: &Request,
        files: &Files,
        clock: &Clock,
        m: &mut Metrics,
        last: bool,
        authorize: impl FnOnce() -> Result<()>,
    ) -> Result<ResponseBody> {
        self.active()?;
        let start = clock.elapsed();
        let body = input(task, files)?;
        m.guest = Some(crate::runtime::GuestIntervals {
            pack_us: clock.elapsed().saturating_sub(start),
            restarted: self.starts > 0,
            ..Default::default()
        });
        let launched = self.prepare(task, clock, m).and_then(|_| {
            // Creation or inspection can block. Recheck the daemon and
            // current grants before sending any approved source bytes.
            self.check_engine(clock, m)?;
            authorize()?;
            clock.admit()?;
            let id = self
                .id
                .as_deref()
                .ok_or_else(|| Problem::recovery("Missing launcher identity."))?;
            let start = clock.elapsed();
            self.starts += 1;
            let result = client(
                &["container", "start", "--attach", "--interactive", id],
                &body,
                clock,
                MAX_GUEST_S,
                false,
            );
            m.guest.as_mut().unwrap().attach_us = Some(clock.elapsed().saturating_sub(start));
            result
        });
        let cleanup = clock.elapsed();
        let observed = launched.and_then(|reply| {
            if self.group && reply.code == Some(0) {
                let checked = self.check_stopped(clock)?;
                if self.stopped.as_ref() == Some(&checked) {
                    return Err(Problem::blocked(
                        "Missing fresh process start for the next isolated check.",
                    ));
                }
                self.stopped = Some(checked);
            }
            Ok(reply)
        });
        // Cleanup runs even on cancellation, missing evidence or revoked
        // authority. Unconfirmed removal outranks every other outcome.
        if last || !self.group || !observed.as_ref().is_ok_and(|reply| reply.code == Some(0)) {
            self.close(clock)?;
        }
        let timing = m.guest.as_mut().unwrap();
        if timing.attach_us.is_some() {
            timing.cleanup_us = Some(clock.elapsed().saturating_sub(cleanup));
        }
        let rows = decode(observed?, body.len(), m)?;
        clock.guard()?;
        Ok(rows)
    }
}

pub(super) fn describe(id: &str, clock: &Clock) -> Result<String> {
    command(
        &[
            "container",
            "inspect",
            "--format",
            r#"{{.Id}} {{.Name}} {{.Image}} {{.State.Status}} {{.State.Running}} {{.State.Paused}} {{.State.ExitCode}} {{.State.OOMKilled}} {{.RestartCount}} {{.HostConfig.NetworkMode}} {{.HostConfig.ReadonlyRootfs}} {{.HostConfig.AutoRemove}} {{.Config.User}} {{index .Config.Labels "org.nymcode.effect"}} {{len .Mounts}} {{index .HostConfig.Tmpfs "/tmp"}} {{index .Config.Cmd 0}} {{.State.Pid}} {{.State.Restarting}} {{.State.Dead}} {{or (eq .HostConfig.RestartPolicy.Name "no") (eq .HostConfig.RestartPolicy.Name "")}} {{.State.StartedAt}} {{.State.FinishedAt}}"#,
            id,
        ],
        clock,
        false,
    )
}

pub(super) fn stopped(text: &str, id: &str, effect: &str, python: bool) -> bool {
    let runtime = if python { "py" } else { "js" };
    let prefix = format!(
        "{id} /nymcode-{effect} {IMAGE} exited false false 0 false 0 none true false 65534:65534 {effect} 0 rw,noexec,nosuid,nodev,size=64m,mode=1777 {runtime} 0 false false true "
    );
    let Some(times) = text.strip_prefix(&prefix) else {
        return false;
    };
    let Some((started, finished)) = times.split_once(' ') else {
        return false;
    };
    let valid = |t: &str| {
        t.len() >= 20
            && t.len() <= 40
            && !t.starts_with("0001-")
            && t.ends_with('Z')
            && t.bytes()
                .all(|b| b.is_ascii_digit() || matches!(b, b'Z' | b'T' | b'.' | b'-' | b':'))
    };
    valid(started) && valid(finished) && started != finished
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn retirement_remembers_unknown_create_and_remove_without_repeating_either() {
        let effect = "e".repeat(32);
        let id = "d".repeat(64);
        let unknown = Problem::recovery("Missing acknowledgement.");
        let engine = Engine("a".repeat(64));
        let mut lost = Launcher::new(&engine, &effect, true).unwrap();
        assert_eq!(lost.created(Err(unknown.clone())), Err(unknown.clone()));
        assert_eq!(
            lost.close_with(|_, _, _| panic!("Unidentified target")),
            Err(unknown.clone())
        );
        assert!(lost.created(Ok(id.clone())).is_err());
        for outcome in [Ok(()), Err(unknown.clone())] {
            let mut holder = Launcher::new(&engine, &effect, true).unwrap();
            holder.created(Ok(id.clone())).unwrap();
            assert_eq!(
                holder.close_with(|pin, label, observed| {
                    assert_eq!(pin.binding(), engine.binding());
                    assert_eq!(label, effect);
                    assert_eq!(observed, id);
                    outcome.clone()
                }),
                outcome
            );
            assert_eq!(
                holder.close_with(|_, _, _| panic!("Unconfirmed remove retried")),
                outcome
            );
            assert!(holder.active().is_err());
            assert_eq!(holder.id.as_ref(), Some(&id));
        }
    }

    #[test]
    fn restart_needs_exact_quiescent_identity_private_tmpfs_and_fresh_process() {
        let id = "a".repeat(64);
        let effect = "b".repeat(32);
        let row = format!(
            "{id} /nymcode-{effect} {IMAGE} exited false false 0 false 0 none true false 65534:65534 {effect} 0 rw,noexec,nosuid,nodev,size=64m,mode=1777 py 0 false false true 2026-01-01T00:00:01Z 2026-01-01T00:00:02Z"
        );
        assert!(stopped(&row, &id, &effect, true));
        assert!(!stopped(&row, &id, &effect, false));
        for (a, b) in [
            ("exited", "running"),
            ("py 0 false", "py 17 false"),
            ("py 0 false", "py 0 true"),
            ("py 0 false false true", "py 0 false true true"),
            ("py 0 false false true", "py 0 false false false"),
            ("none true", "bridge true"),
            ("true false", "false false"),
            ("0 rw", "1 rw"),
            ("noexec", "exec"),
            ("65534:65534", "0:0"),
            ("01Z", "02Z"),
            (IMAGE, "sha256:changed"),
        ] {
            assert!(!stopped(&row.replace(a, b), &id, &effect, true));
        }
    }
}
