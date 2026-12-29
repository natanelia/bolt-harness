//! AWS owns the browser, SSO cache, role exchange and temporary keys. Only
//! use CLI v2 for a selected profile which requires those capabilities.
use super::{
    Credentials, Problem, Result,
    profiles::{Files, Profiles},
    provider_error,
};
use crate::{
    provider::outside_project,
    runtime::{Clock, Deadline},
};
use std::{
    env,
    io::Read,
    path::{Path, PathBuf},
    process::{Command, Stdio},
    thread,
    time::{Duration, SystemTime},
};
use zeroize::Zeroizing;

fn missing() -> Problem {
    provider_error(
        "This profile needs AWS CLI v2. Install it or choose a local AWS key profile or a Bedrock API key.",
    )
}

fn program(project: &Path) -> Result<PathBuf> {
    #[cfg(unix)]
    let programs = [
        PathBuf::from("/usr/local/bin/aws"),
        PathBuf::from("/opt/homebrew/bin/aws"),
        PathBuf::from("/usr/bin/aws"),
        env::home_dir().ok_or_else(missing)?.join(".local/bin/aws"),
    ];
    #[cfg(windows)]
    let programs = [
        PathBuf::from(env::var_os("ProgramFiles").ok_or_else(missing)?)
            .join("Amazon/AWSCLIV2/aws.exe"),
    ];
    for program in programs {
        if !program.is_absolute() {
            continue;
        }
        let Ok(binary) = program.canonicalize() else {
            continue;
        };
        outside_project(Some(project), &program)?;
        outside_project(Some(project), &binary)?;
        let meta = binary.metadata().map_err(|_| missing())?;
        if !meta.is_file() {
            continue;
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::MetadataExt;
            // SAFETY: geteuid takes no arguments.
            if meta.mode() & 0o022 != 0
                || meta.mode() & 0o111 == 0
                || !(meta.uid() == 0 || meta.uid() == unsafe { libc::geteuid() })
            {
                continue;
            }
        }
        return Ok(binary);
    }
    Err(missing())
}

pub(super) struct Session {
    pub credentials: Credentials,
    pub expires: Option<String>,
}

// AWS CLI v2 emits the process credential protocol in UTC. An ambiguous
// expiry is never treated as unlimited.
fn expiration(t: &str) -> Result<String> {
    let bad =
        || provider_error("AWS returned an unsupported session expiry. Refresh the AWS profile.");
    let t = t
        .strip_suffix('Z')
        .or_else(|| t.strip_suffix("+00:00"))
        .ok_or_else(bad)?;
    let (t, suffix) = match t.split_once('.') {
        Some((_, "")) => return Err(bad()),
        Some(parts) => parts,
        None => (t, ""),
    };
    if t.len() != 19
        || !suffix.bytes().all(|b| b.is_ascii_digit())
        || !t.bytes().zip(b"0000-00-00T00:00:00").all(|(v, &k)| {
            if k == b'0' {
                v.is_ascii_digit()
            } else {
                v == k
            }
        })
    {
        return Err(bad());
    }
    let number = |range: std::ops::Range<usize>| t[range].parse::<u64>().map_err(|_| bad());
    let last = match number(5..7)? {
        2 => 28 + u64::from(super::sigv4::leap(number(0..4)?)),
        4 | 6 | 9 | 11 => 30,
        1..=12 => 31,
        _ => return Err(bad()),
    };
    if !(1..=last).contains(&number(8..10)?)
        || number(11..13)? > 23
        || number(14..16)? > 59
        || number(17..19)? > 59
    {
        return Err(bad());
    }
    let value = t.replace(['-', ':'], "") + "Z";
    fresh(Some(&value))?;
    Ok(value)
}

pub(super) fn fresh(expiry: Option<&str>) -> Result<()> {
    if let Some(expiry) = expiry {
        let now = super::sigv4::timestamp(SystemTime::now() + Duration::from_secs(30))?;
        if now.as_str() >= expiry {
            return Err(provider_error(
                "Your AWS session has expired. Reconnect with /login bedrock.",
            ));
        }
    }
    Ok(())
}

fn parse(data: &[u8]) -> Result<Session> {
    // Borrow directly from a zeroizing buffer. Never send the helper's
    // stdout, stderr or deserialization diagnostics to a terminal or receipt.
    #[derive(serde::Deserialize)]
    #[serde(rename_all = "PascalCase")]
    struct Export<'a> {
        version: u8,
        access_key_id: &'a str,
        secret_access_key: &'a str,
        session_token: Option<&'a str>,
        expiration: Option<&'a str>,
    }
    let bad = || {
        provider_error(
            "AWS CLI v2 returned incomplete credentials. Refresh the selected AWS session.",
        )
    };
    let data: Export = serde_json::from_slice(data).map_err(|_| bad())?;
    if data.version != 1 || data.session_token.is_none() || data.expiration.is_none() {
        return Err(bad());
    }
    let keep = |s: &str| Zeroizing::new(s.to_owned());
    Ok(Session {
        credentials: Credentials::keys(
            Some(keep(data.access_key_id)),
            Some(keep(data.secret_access_key)),
            data.session_token.map(keep),
        )?,
        expires: data.expiration.map(expiration).transpose()?,
    })
}

const MAX: u64 = 32 * 1024;

pub(super) fn sign_in_required() -> Problem {
    provider_error("AWS SSO needs a fresh sign-in. Use /login bedrock or sign in with AWS CLI v2.")
}

/// A missing SSO session can trigger one explicit browser request. Command
/// errors, timeouts, parse failures and revoked rights never initiate login.
pub(super) fn resolve(
    name: &str,
    base: &Path,
    profiles: &Profiles,
    clock: &Clock,
    approve_sso: impl FnOnce(&str) -> Result<()>,
) -> Result<Session> {
    let sso = profiles.allow_helper(name)?;
    if let Some(session) = run(name, base, profiles, false, clock)? {
        return Ok(session);
    }
    let source = sso.ok_or_else(profile_error)?;
    approve_sso(source)?;
    run(source, base, profiles, true, clock)?;
    run(name, base, profiles, false, clock)?.ok_or_else(profile_error)
}

fn profile_error() -> Problem {
    provider_error(
        "AWS CLI v2 could not open this profile. Refresh your AWS login and check permission to assume the role.",
    )
}

fn run(
    name: &str,
    base: &Path,
    profiles: &Profiles,
    login: bool,
    clock: &Clock,
) -> Result<Option<Session>> {
    use crate::policy::Right;
    clock.guard()?;
    clock.limits.permit(Some(base), &[Right::Bedrock])?;
    if clock.limits.bare {
        return Err(Problem::blocked(
            "AWS CLI sign-in is disabled with --bare. Choose a key profile instead.",
        ));
    }
    let sso = profiles.allow_helper(name)?;
    if login && sso != Some(name) {
        return Err(Problem::blocked(
            "Choose an IAM Identity Center profile to sign in with AWS SSO.",
        ));
    }
    let files = Files::current()?;
    let home = env::home_dir().ok_or_else(missing)?;
    for p in [
        &files.config,
        &files.credentials,
        &home,
        &home.join(".aws"),
        &env::temp_dir(),
    ] {
        outside_project(Some(base), p)?;
    }
    let binary = program(base)?;
    let temp = tempfile::Builder::new()
        .prefix("nymcode-aws-")
        .tempdir()
        .map_err(|_| missing())?;
    let mut cmd = crate::provider::command(&binary, temp.path());
    for key in ["CODEX_HOME", "SSL_CERT_FILE", "SSL_CERT_DIR"] {
        cmd.env_remove(key);
    }
    cmd.env("AWS_CONFIG_FILE", &files.config)
        .env("AWS_SHARED_CREDENTIALS_FILE", &files.credentials)
        .env("AWS_EC2_METADATA_DISABLED", "true")
        .env("AWS_IGNORE_CONFIGURED_ENDPOINT_URLS", "true")
        .env("AWS_CLI_AUTO_PROMPT", "off")
        .env("AWS_PAGER", "")
        .env("AWS_MAX_ATTEMPTS", "1")
        .args(["--no-cli-pager", "--profile", name])
        .stdin(Stdio::null())
        .stderr(Stdio::null());
    if login {
        // The AWS browser handles PKCE. Do not expose private URLs to the
        // transcript if the CLI cannot open a local browser.
        cmd.args(["sso", "login"]).stdout(Stdio::null());
        #[cfg(target_os = "linux")]
        for key in [
            "DISPLAY",
            "WAYLAND_DISPLAY",
            "XDG_RUNTIME_DIR",
            "DBUS_SESSION_BUS_ADDRESS",
        ] {
            if let Some(value) = env::var_os(key) {
                cmd.env(key, value);
            }
        }
    } else {
        cmd.args(["configure", "export-credentials", "--format", "process"]);
    }
    // Re-open the shared files before and after the exchange. A changed
    // source can never authorize dispatch under an earlier selection.
    profiles.assert_current(&files, base)?;
    let output = execute(&mut cmd, clock, login)?;
    clock.limits.permit(Some(base), &[Right::Bedrock])?;
    profiles.assert_current(&files, base)?;
    match (login, output) {
        (true, None) => Err(sign_in_required()),
        (true, Some(_)) | (false, None) => Ok(None),
        (false, Some(output)) => parse(&output).map(Some),
    }
}

fn execute(cmd: &mut Command, clock: &Clock, login: bool) -> Result<Option<Zeroizing<Vec<u8>>>> {
    let mut child = cmd.spawn().map_err(|_| missing())?;
    let result = (|| {
        let pipe = child
            .stdout
            .take()
            .map(|s| {
                thread::Builder::new()
                    .name("nymcode-aws".into())
                    .stack_size(128 * 1024)
                    .spawn(move || {
                        let mut bytes = Zeroizing::new(Vec::with_capacity(MAX as usize + 1));
                        s.take(MAX + 1).read_to_end(&mut bytes).map(|_| bytes)
                    })
            })
            .transpose()
            .map_err(|_| profile_error())?;
        let deadline = Deadline::after(Duration::from_secs(if login { 180 } else { 25 }));
        loop {
            clock.guard()?;
            if deadline.expired() {
                return Err(provider_error(
                    "AWS sign-in timed out. Try /login bedrock again.",
                ));
            }
            match child.try_wait().map_err(|_| profile_error())? {
                Some(status) if !status.success() => return Ok(None),
                Some(_) if pipe.as_ref().is_none_or(|p| p.is_finished()) => break,
                _ => thread::sleep(Duration::from_millis(20)),
            }
        }
        let Some(pipe) = pipe else {
            return Ok(Some(Zeroizing::default()));
        };
        let data = pipe
            .join()
            .map_err(|_| profile_error())?
            .map_err(|_| profile_error())?;
        if data.len() > MAX as usize {
            return Err(profile_error());
        }
        Ok(Some(data))
    })();
    if result.is_err() {
        let _ = child.kill();
        let _ = child.wait();
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn aws_cli_expiry_is_checked_and_the_session_is_not_echoed() {
        let data = |time: &str| {
            format!(
                r#"{{"Version":1,"AccessKeyId":"ASIATESTCREDENTIALS1","SecretAccessKey":"this-is-a-local-test-value","SessionToken":"just-a-temporary-test","Expiration":"{time}"}}"#
            )
        };
        assert!(parse(data("2099-04-25T12:15:00Z").as_bytes()).is_ok());
        assert!(parse(data("2099-04-25T12:15:00.250+00:00").as_bytes()).is_ok());
        for bad in [
            "1999-04-25T12:15:00Z",
            "2099-02-29T12:00:00Z",
            "2099-05-05T37:00:00Z",
            "2099-10-01T00:00:00.Z",
            "soon",
            "",
        ] {
            let Err(e) = parse(data(bad).as_bytes()) else {
                panic!()
            };
            assert!(!e.reason.contains("test-value"));
        }
    }
}
