//! OAuth public-client authorization with a per-attempt loopback listener.
use super::{
    identity::{NEW, SCOPES, form, id, random},
    wire::{AUTHORIZE, RESOURCE},
};
use crate::{
    problem::{Problem, Result},
    provider::provider_error,
    runtime::Clock,
};
use base64::{Engine, engine::general_purpose::URL_SAFE_NO_PAD as B64};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    io::{Read, Write},
    net::{Ipv4Addr, TcpListener, TcpStream},
    thread,
    time::Duration,
};
use zeroize::Zeroizing;

const CALLBACK: &str = "/auth/callback";

pub(super) struct Authorization {
    pub client: String,
    pub nonce: String,
    pub exchange: Zeroizing<String>,
}

struct Attempt {
    redirect: String,
    host: String,
    state: String,
    nonce: String,
    verifier: Zeroizing<String>,
    prior: Option<String>,
}
impl Attempt {
    fn new(port: u16, prior: Option<&str>) -> Result<Self> {
        let host = format!("127.0.0.1:{port}");
        Ok(Self {
            redirect: format!("http://{host}{CALLBACK}"),
            host,
            state: B64.encode(random::<32>()?),
            nonce: B64.encode(random::<32>()?),
            verifier: Zeroizing::new(B64.encode(random::<32>()?)),
            prior: prior.map(str::to_owned),
        })
    }
    fn url(&self, host_id: &str, enable: bool) -> String {
        let challenge = B64.encode(Sha256::digest(self.verifier.as_bytes()));
        let mut pairs = vec![
            ("response_type", "code"),
            ("scope", SCOPES),
            ("client_id", self.prior.as_deref().unwrap_or(NEW)),
            ("ext_agent_host_id", host_id),
            ("redirect_uri", &self.redirect),
            ("resource", RESOURCE),
            ("state", &self.state),
            ("nonce", &self.nonce),
            ("code_challenge_method", "S256"),
            ("code_challenge", &challenge),
        ];
        if self.prior.is_none() {
            pairs.push(("agent_name_hint", "NymCode"))
        }
        if enable {
            pairs.push(("prompt", "consent"))
        }
        format!("{AUTHORIZE}?{}", form(&pairs).as_str())
    }

    fn callback(&self, request: &str) -> Option<Result<Authorization>> {
        let (head, _) = request.split_once("\r\n\r\n")?;
        let mut lines = head.split("\r\n");
        let mut parts = lines.next()?.split(' ');
        if parts.next()? != "GET" {
            return None;
        }
        let (path, query) = parts.next()?.split_once('?')?;
        if path != CALLBACK || parts.next()? != "HTTP/1.1" || parts.next().is_some() {
            return None;
        }
        let mut host = None;
        for line in lines {
            let (name, value) = line.split_once(':')?;
            if name.eq_ignore_ascii_case("host") && host.replace(value.trim()).is_some() {
                return None;
            }
        }
        if host != Some(&self.host) {
            return None;
        }
        let mut values = BTreeMap::new();
        for (key, value) in form_urlencoded::parse(query.as_bytes()) {
            if values.len() >= 24 || values.insert(key, value).is_some() {
                return None;
            }
        }
        if values.get("state")?.as_ref() != self.state {
            return None;
        }
        if values
            .get("iss")
            .is_some_and(|issuer| issuer.as_ref() != super::wire::ISSUER)
        {
            return Some(Err(provider_error(
                "The callback issuer did not match OpenAI.",
            )));
        }
        if values.contains_key("error") {
            return Some(Err(provider_error(
                "ChatGPT sign-in declined or unavailable. No code was exchanged.",
            )));
        }
        let client = values
            .get("client_id")
            .map(|s| s.as_ref())
            .or(self.prior.as_deref())
            .unwrap_or("");
        let code = values.get("code").map(|s| s.as_ref()).unwrap_or("");
        if !id(client)
            || self
                .prior
                .as_ref()
                .is_some_and(|previous| previous != client)
            || !(1..=4096).contains(&code.len())
            || !code.bytes().all(|b| b.is_ascii_graphic())
        {
            return Some(Err(provider_error(
                "The callback did not match the selected registration.",
            )));
        }
        Some(Ok(Authorization {
            client: client.into(),
            nonce: self.nonce.clone(),
            exchange: form(&[
                ("grant_type", "authorization_code"),
                ("client_id", client),
                ("code", code),
                ("code_verifier", &self.verifier),
                ("redirect_uri", &self.redirect),
                ("resource", RESOURCE),
            ]),
        }))
    }
}

#[cfg(unix)]
fn launch(url: &str) -> bool {
    use std::process::{Command, Stdio};
    #[cfg(target_os = "linux")]
    if std::env::var_os("DISPLAY").is_none() && std::env::var_os("WAYLAND_DISPLAY").is_none() {
        return false;
    }
    let path = if cfg!(target_os = "macos") {
        "/usr/bin/open"
    } else {
        "/usr/bin/xdg-open"
    };
    let mut cmd = Command::new(path);
    cmd.env_clear()
        .current_dir("/")
        .env("PATH", "/usr/bin:/bin")
        .arg(url)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    for k in [
        "HOME",
        "DISPLAY",
        "WAYLAND_DISPLAY",
        "XDG_RUNTIME_DIR",
        "DBUS_SESSION_BUS_ADDRESS",
        "XAUTHORITY",
    ] {
        if let Some(value) = std::env::var_os(k) {
            cmd.env(k, value);
        }
    }
    #[cfg(target_os = "linux")]
    crate::guest::restrict_handles(&mut cmd);
    if let Ok(mut child) = cmd.spawn() {
        let _ = thread::Builder::new().spawn(move || {
            let _ = child.wait();
        });
        true
    } else {
        false
    }
}

#[cfg(windows)]
fn launch(url: &str) -> bool {
    use std::ptr::null;
    let wide: Vec<u16> = url.encode_utf16().chain([0]).collect();
    // SAFETY: the only non-null string is the NUL-terminated, fixed-origin
    // HTTPS URL. ShellExecute uses the native registered browser.
    (unsafe {
        windows_sys::Win32::UI::Shell::ShellExecuteW(
            std::ptr::null_mut(),
            null(),
            wide.as_ptr(),
            null(),
            null(),
            1,
        )
    } as isize)
        > 32
}

fn handle(mut stream: TcpStream, attempt: &Attempt) -> Option<Result<Authorization>> {
    stream
        .set_read_timeout(Some(Duration::from_millis(200)))
        .ok()?;
    stream
        .set_write_timeout(Some(Duration::from_millis(200)))
        .ok()?;
    let expiry = crate::runtime::Deadline::after(Duration::from_millis(500));
    let mut buf = Zeroizing::new([0; 16384]);
    let mut used = 0;
    while used < buf.len() && !expiry.expired() {
        let len = stream.read(&mut buf[used..]).ok()?;
        if len == 0 {
            break;
        }
        let scan = used.saturating_sub(3);
        used += len;
        if buf[scan..used].windows(4).any(|w| w == b"\r\n\r\n") {
            break;
        }
    }
    if expiry.expired() {
        return None;
    }
    let result = attempt.callback(std::str::from_utf8(&buf[..used]).ok()?);
    let (status, message) = match &result {
        Some(Ok(_)) => (
            "200 OK",
            "NymCode received the callback. Return to the terminal to check sign-in.",
        ),
        Some(Err(_)) => (
            "400 Bad Request",
            "Sign-in was not completed. Return to NymCode.",
        ),
        None => ("400 Bad Request", "Invalid callback."),
    };
    let _ = write!(
        stream,
        "HTTP/1.1 {status}\r\nConnection: close\r\nReferrer-Policy: no-referrer\r\nContent-Security-Policy: default-src 'none'\r\nCache-Control: no-store\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: {}\r\n\r\n{message}",
        message.len()
    );
    result
}

pub(super) enum Launch {
    Auto,
    Link,
    Chat,
}

pub(super) fn authorize(
    clock: &Clock,
    host: &str,
    prior: Option<&str>,
    port: Option<u16>,
    launch_mode: Launch,
    enable: bool,
) -> Result<Authorization> {
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, port.unwrap_or(0))).map_err(|_| {
        provider_error("Cannot bind the local ChatGPT callback. Choose a free --port.")
    })?;
    let unavailable = || provider_error("The ChatGPT loopback listener stopped.");
    listener.set_nonblocking(true).map_err(|_| unavailable())?;
    let attempt = Attempt::new(
        listener.local_addr().map_err(|_| unavailable())?.port(),
        prior,
    )?;
    let url = attempt.url(host, enable);
    clock.guard()?;
    eprintln!("Continue with ChatGPT · NymCode will request permission to use your ChatGPT plan.");
    if matches!(launch_mode, Launch::Chat) {
        // A private URL must never end up in chat scrollback.
        if !launch(&url) {
            return Err(provider_error(
                "Cannot open a browser. Sign in from a desktop terminal.",
            ));
        }
        eprintln!("Return to NymCode after signing in. Ctrl+C cancels.");
    } else if matches!(launch_mode, Launch::Link) || !launch(&url) {
        eprintln!("Open this private sign-in link in your browser. Do not share it.\n{url}");
    } else {
        eprintln!(
            "Waiting for your browser. If it didn't open, press Ctrl-C and use nymcode login --no-browser."
        );
    }
    let expires = crate::runtime::Deadline::after(Duration::from_secs(600));
    while !expires.expired() {
        clock.guard()?;
        match listener.accept() {
            Ok((stream, remote)) => {
                if remote.ip().is_loopback()
                    && let Some(outcome) = handle(stream, &attempt)
                {
                    clock.guard()?;
                    if expires.expired() {
                        break;
                    }
                    return outcome;
                }
            }
            Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                thread::sleep(Duration::from_millis(30))
            }
            Err(e) if e.kind() == std::io::ErrorKind::Interrupted => continue,
            Err(_) => return Err(unavailable()),
        }
    }
    Err(Problem::exhausted("The ChatGPT sign-in attempt expired."))
}
