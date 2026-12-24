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
    stopped: Option<String>,
}
impl Launcher {
    pub fn new(effect: &str, group: bool) -> Result<Self> {
        if !valid_hex(effect, 32) {
            return Err(Problem::blocked("Invalid effect binding."));
        }
        Ok(Self {
            effect: effect.into(),
            group,
            id: None,
            python: None,
            starts: 0,
            stopped: None,
        })
    }
    pub fn effect(&self) -> &str {
        &self.effect
    }

    pub fn close(&mut self, clock: &Clock) -> Result<()> {
        if let Some(id) = self.id.take() {
            settle(&self.effect, &id, clock)?;
        }
        Ok(())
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

    fn prepare(&mut self, task: &Request, clock: &Clock, m: &mut Metrics) -> Result<()> {
        clock.admit()?;
        let python = task.entry.ends_with(".py");
        if self.starts == 0 {
            self.id = Some(create(&self.effect, task, clock, m, self.group)?);
            self.python = Some(python);
        } else {
            if !self.group
                || self.python != Some(python)
                || self.starts >= 4
                || self.stopped.is_none()
            {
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
        let start = clock.elapsed();
        let body = input(task, files)?;
        m.guest = Some(crate::runtime::GuestIntervals {
            pack_us: clock.elapsed().saturating_sub(start),
            restarted: self.starts > 0,
            ..Default::default()
        });
        let launched = self.prepare(task, clock, m).and_then(|_| {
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
        if last || !self.group || observed.is_err() {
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
            r#"{{.Id}} {{.Name}} {{.Image}} {{.State.Status}} {{.State.Running}} {{.State.Paused}} {{.State.ExitCode}} {{.State.OOMKilled}} {{.RestartCount}} {{.HostConfig.NetworkMode}} {{.HostConfig.ReadonlyRootfs}} {{.HostConfig.AutoRemove}} {{.Config.User}} {{index .Config.Labels "org.bolt.effect"}} {{len .Mounts}} {{index .HostConfig.Tmpfs "/tmp"}} {{index .Config.Cmd 0}} {{.State.Pid}} {{.State.Restarting}} {{.State.Dead}} {{or (eq .HostConfig.RestartPolicy.Name "no") (eq .HostConfig.RestartPolicy.Name "")}} {{.State.StartedAt}} {{.State.FinishedAt}}"#,
            id,
        ],
        clock,
        false,
    )
}

pub(super) fn stopped(text: &str, id: &str, effect: &str, python: bool) -> bool {
    let runtime = if python { "py" } else { "js" };
    let prefix = format!(
        "{id} /bh-{effect} {IMAGE} exited false false 0 false 0 none true false 65534:65534 {effect} 0 rw,noexec,nosuid,nodev,size=64m,mode=1777 {runtime} 0 false false true "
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
    fn restart_needs_exact_quiescent_identity_private_tmpfs_and_fresh_process() {
        let id = "a".repeat(64);
        let effect = "b".repeat(32);
        let row = format!(
            "{id} /bh-{effect} {IMAGE} exited false false 0 false 0 none true false 65534:65534 {effect} 0 rw,noexec,nosuid,nodev,size=64m,mode=1777 py 0 false false true 2026-01-01T00:00:01Z 2026-01-01T00:00:02Z"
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
