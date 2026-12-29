//! Local method check for the explicitly selected legacy Codex CLI provider.
pub(super) mod stream;
use super::{command, exchange, provider_error};
use crate::{
    problem::Result,
    runtime::{Clock, Metrics},
};
use std::path::Path;

// Observe the direct child without reaping it. While this controller owns
// that waitable child, its PID cannot be reassigned as another group ID.
// A daemon that deliberately detaches is outside this adapter's contract.
#[cfg(any(target_os = "linux", target_os = "macos"))]
pub(super) fn exited(child: &std::process::Child) -> std::io::Result<bool> {
    // SAFETY: waitid accepts a writable zero-initialized siginfo buffer.
    // P_PID selects only our own child. WNOWAIT leaves final reaping to Child.
    unsafe {
        let mut info: libc::siginfo_t = std::mem::zeroed();
        let rc = libc::waitid(
            libc::P_PID,
            child.id() as libc::id_t,
            &mut info,
            libc::WEXITED | libc::WNOHANG | libc::WNOWAIT,
        );
        if rc != 0 {
            return Err(std::io::Error::last_os_error());
        }
        Ok(info.si_pid() == child.id() as libc::pid_t)
    }
}

pub(super) fn cancel(child: &mut std::process::Child) {
    #[cfg(any(target_os = "linux", target_os = "macos"))]
    if let Ok(id) = libc::pid_t::try_from(child.id())
        && id > 1
        && exited(child).is_ok()
    {
        // SAFETY: process_group(0) made this still-owned child the leader.
        // Never signal a group after wait or after losing child ownership.
        unsafe {
            libc::kill(-id, libc::SIGKILL);
        }
    }
    let _ = child.kill();
    let _ = child.wait();
}

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub(super) enum Method {
    ChatGpt,
    SignedOut,
    Other,
    Unknown,
}

impl Method {
    fn message(self) -> &'static str {
        match self {
            Self::ChatGpt => {
                "Signed in with ChatGPT through Codex. Model access and quota are untested."
            }
            Self::SignedOut => {
                "Signed out. Use codex login for the explicit CLI adapter, or nymcode login for direct ChatGPT access."
            }
            Self::Other => {
                "The Codex profile uses a different sign-in method. NymCode left it unchanged. Select a ChatGPT profile in the official CLI."
            }
            Self::Unknown => {
                "Could not confirm the Codex login method. Check the official CLI before signing in. No fallback was used."
            }
        }
    }

    pub(super) fn require_chatgpt(self) -> Result<()> {
        if self == Self::ChatGpt {
            Ok(())
        } else {
            Err(provider_error(self.message()))
        }
    }
}
// Never forward a raw status line. An API-key status may include part of the
// key. Treat duplicates, conflicting modes and unexpected exits as unknown.
fn classify(stdout: &[u8], stderr: &[u8], exit: Option<i32>) -> Method {
    let mut found = None;
    for bytes in [stdout, stderr] {
        let Ok(text) = std::str::from_utf8(bytes) else {
            return Method::Unknown;
        };
        for line in text.lines().map(str::trim) {
            let method = match line {
                "Logged in using ChatGPT" if exit == Some(0) => Method::ChatGpt,
                "Not logged in" if exit == Some(1) => Method::SignedOut,
                text if text.starts_with("Logged in using ") && exit == Some(0) => Method::Other,
                "" => continue,
                text if text.starts_with("WARNING: ") => continue,
                _ => return Method::Unknown,
            };
            if found.replace(method).is_some() {
                return Method::Unknown;
            }
        }
    }
    found.unwrap_or(Method::Unknown)
}

pub(super) fn probe(binary: &Path, directory: &Path, clock: &Clock) -> Result<Method> {
    let mut cmd = command(binary, directory);
    cmd.args(["login", "status"]);
    let mut metrics = Metrics::default();
    let out = exchange(cmd, String::new(), clock, &mut metrics, 8, false)?;
    clock.guard()?;
    if metrics.truncated || metrics.bytes_err != out.stderr.len() as u64 {
        return Ok(Method::Unknown);
    }
    Ok(classify(&out.stdout, &out.stderr, metrics.command_exit))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_one_complete_matching_cli_status_is_accepted() {
        let yes = b"Logged in using ChatGPT\n";
        let no = b"Not logged in\n";
        assert_eq!(classify(yes, b"", Some(0)), Method::ChatGpt);
        assert_eq!(
            classify(
                b"",
                b"WARNING: helper unavailable\r\nNot logged in\r\n",
                Some(1)
            ),
            Method::SignedOut
        );
        for (out, err, code) in [
            (&yes[..], &no[..], Some(0)),
            (yes, yes, Some(0)),
            (yes, b"", Some(1)),
            (no, b"", Some(0)),
            (yes, b"", None),
            (yes, b"\xff", Some(0)),
            (b"", b"unexpected status", Some(1)),
        ] {
            assert_eq!(classify(out, err, code), Method::Unknown);
        }
        assert_eq!(
            classify(b"Logged in using an API key - hidden", b"", Some(0)),
            Method::Other
        );
    }
}
