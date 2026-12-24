//! Interactive ChatGPT sign-in. The official CLI owns the login screen,
//! callback, credential store and refresh. Bolt only reads a bounded status.
use super::{command, exchange, find_cli, in_ci, provider_error, stage};
use crate::{
    problem::{Problem, Result, Status},
    runtime::{Clock, Metrics},
    ui::Ui,
};
use serde_json::json;
use std::{
    env,
    io::{self, IsTerminal},
    path::{Path, PathBuf},
    process::Stdio,
    thread,
    time::Duration,
};

#[derive(clap::Args)]
pub struct Login {
    /// Check local sign-in without opening a browser or requesting inference.
    #[command(subcommand)]
    action: Option<Action>,
    /// Use the official device code flow in a terminal, for example over SSH.
    #[arg(long)]
    device_auth: bool,
    /// Absolute path to the trusted Codex CLI.
    #[arg(long, global = true)]
    codex: Option<PathBuf>,
}

#[derive(clap::Subcommand)]
enum Action {
    /// Report the local login method. No browser or model request.
    Status,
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
                "Signed out. Run bh login in a terminal or bh login --device-auth over SSH."
            }
            Self::Other => {
                "The Codex profile uses a different sign-in method. Bolt left it unchanged. Select a ChatGPT profile in the official CLI."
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

    fn report(self, ui: &mut Ui) -> Result<Status> {
        let (method, status) = match self {
            Self::ChatGpt => ("chatgpt", Status::Answered),
            Self::SignedOut => ("signed_out", Status::Provider),
            Self::Other => ("other", Status::Provider),
            Self::Unknown => ("unknown", Status::Provider),
        };
        ui.event(
            "terminal",
            json!({
                "status":status, "exit":status.code(), "result":{
                    "login":method,"credential_owner":"codex","entitlement":"unknown",
                    "inference":false,"api_key_route":false,"mcp":false
                }
            }),
            self.message(),
        )?;
        Ok(status)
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

fn authenticate(binary: &Path, directory: &Path, device: bool, clock: &Clock) -> Result<()> {
    let mut cmd = command(binary, directory);
    cmd.args(["login", "-c", r#"forced_login_method="chatgpt""#]);
    if device {
        cmd.arg("--device-auth");
    } else {
        // Support the desktop opener without honoring a BROWSER command or
        // passing the full shell environment to the sign-in process.
        #[cfg(target_os = "linux")]
        for key in [
            "DISPLAY",
            "WAYLAND_DISPLAY",
            "XDG_RUNTIME_DIR",
            "DBUS_SESSION_BUS_ADDRESS",
            "XAUTHORITY",
        ] {
            if let Some(value) = env::var_os(key) {
                cmd.env(key, value);
            }
        }
    }
    // Only the trusted client writes login instructions directly to the
    // user's terminal. No URL, user code or credential goes through Ui.
    clock.admit_controller(true)?;
    let mut child = cmd
        .stdin(Stdio::null())
        .stdout(Stdio::inherit())
        .stderr(Stdio::inherit())
        .spawn()
        .map_err(|_| provider_error("Cannot start the official Codex login."))?;
    let uncertain = "Sign-in was not confirmed. Check bh login status before trying again.";
    loop {
        if let Err(problem) = clock.guard() {
            let _ = child.kill();
            let _ = child.wait();
            return Err(Problem::new(problem.status, uncertain));
        }
        match child.try_wait() {
            Ok(Some(exit)) if exit.success() => return Ok(()),
            Ok(Some(_)) => return Err(provider_error(uncertain)),
            Ok(None) => thread::sleep(Duration::from_millis(40)),
            Err(_) => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(Problem::recovery(uncertain));
            }
        }
    }
}

fn local_profile(
    selected: Option<&Path>,
    clock: &Clock,
) -> Result<(PathBuf, tempfile::TempDir, Method)> {
    clock.admit_controller(true)?;
    let cwd =
        env::current_dir().map_err(|e| Problem::io("Cannot locate the current directory", e))?;
    // Login selects no project. Exclude executable and configuration paths
    // supplied by the working directory. A user's home can itself be the CWD.
    let home = env::home_dir().and_then(|p| p.canonicalize().ok());
    let root = if home.is_some() && home == cwd.canonicalize().ok() {
        None
    } else {
        Some(cwd.as_path())
    };
    // PATH must never select an executable under the working directory.
    // From HOME, permit an explicit absolute selection for a per-user
    // installation (for example, npm under ~/.nvm).
    let binary = find_cli(selected, if selected.is_some() { root } else { Some(&cwd) })?;
    let (directory, _) = stage(&binary, root, clock)?;
    let current = probe(&binary, directory.path(), clock)?;
    Ok((binary, directory, current))
}

pub fn diagnose(selected: Option<&Path>, clock: &Clock) -> &'static str {
    match local_profile(selected, clock) {
        Ok((_, _, method)) => method.message(),
        Err(_) => "unknown · no ChatGPT login confirmed",
    }
}

pub fn run(options: Login, ui: &mut Ui, clock: &Clock) -> Result<Status> {
    let status_only = options.action.is_some();
    if in_ci() {
        return Err(Problem::blocked(
            "ChatGPT subscription sign-in is disabled in CI.",
        ));
    }
    if status_only && options.device_auth {
        return Err(Problem::blocked(
            "Use bh login status without --device-auth.",
        ));
    }
    if !status_only
        && (ui.json
            || !io::stdin().is_terminal()
            || !io::stdout().is_terminal()
            || !io::stderr().is_terminal())
    {
        return Err(Problem::blocked(
            "Sign-in needs an interactive terminal. For a local check use bh login status --json.",
        ));
    }
    let (binary, directory, current) = local_profile(options.codex.as_deref(), clock)?;
    if status_only || current != Method::SignedOut {
        return current.report(ui);
    }
    ui.event("progress",json!({"operation":"login"}),
             "Sign in with ChatGPT using the official Codex CLI. Its profile is shared with standalone Bolt tasks. Keep the link and any device code private.")?;
    authenticate(&binary, directory.path(), options.device_auth, clock)?;
    // A zero exit or human-readable success message is not proof of the
    // configured route. Confirm the login method in a separate invocation.
    probe(&binary, directory.path(), clock)?.report(ui)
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
