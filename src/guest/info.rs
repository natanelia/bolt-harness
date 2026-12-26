//! One fixed, read-only request to the pinned local socket. No forwarding,
//! negotiation, redirects, ambient credentials, retries or connection pool.
//! The engine can include machine details in /info. Extract only the profile
//! and wipe the bounded reply without exposing diagnostics from the daemon.
use super::{Clock, Engine, Problem, Result, SETUP_S, socket};
use crate::runtime::Deadline;
use rustix::{
    event::{PollFd, PollFlags, Timespec, poll},
    net::{self, AddressFamily, SocketAddrUnix, SocketFlags, SocketType},
};
use serde::{Deserialize, Deserializer, de};
use std::{
    fmt,
    io::{self, Read, Write},
    os::unix::net::UnixStream,
    time::Duration,
};
use zeroize::Zeroizing;

const REQUEST: &[u8] = b"GET /v1.47/info HTTP/1.1\r\nHost: docker\r\nConnection: close\r\n\r\n";
const MAX_WIRE: usize = 64 * 1024;
const WAIT: Timespec = Timespec {
    tv_sec: 0,
    tv_nsec: 20_000_000,
};

fn unavailable() -> Problem {
    Problem::blocked("Could not verify the local rootless Docker engine using API v1.47.")
}

fn connect() -> Result<UnixStream> {
    let endpoint = socket().ok_or_else(unavailable)?;
    let addr = SocketAddrUnix::new(endpoint.path.as_str()).map_err(|_| unavailable())?;
    let fd = net::socket_with(
        AddressFamily::UNIX,
        SocketType::STREAM,
        SocketFlags::CLOEXEC | SocketFlags::NONBLOCK,
        None,
    )
    .map_err(|_| unavailable())?;
    // A full Unix listen queue can block a normal connect indefinitely.
    net::connect(&fd, &addr).map_err(|_| unavailable())?;
    let peer = net::sockopt::socket_peercred(&fd).map_err(|_| unavailable())?;
    if peer.uid.as_raw() != endpoint.owner || socket().is_none() {
        return Err(unavailable());
    }
    Ok(UnixStream::from(fd))
}

pub(super) fn read(clock: &Clock, cleanup: bool) -> Result<Engine> {
    let deadline = Deadline::after(Duration::from_secs(SETUP_S));
    let guard = || {
        if !cleanup {
            clock.guard()?;
        }
        if deadline.expired() {
            return Err(Problem::exhausted("The guest engine check timed out."));
        }
        Ok(())
    };
    guard()?;
    let mut stream = connect()?;
    let mut bytes = Zeroizing::new(vec![0u8; MAX_WIRE + 1]);
    let n = exchange(&mut stream, &mut bytes, guard)?;
    if socket().is_none() {
        return Err(unavailable());
    }
    decode(&mut bytes[..n]).ok_or_else(unavailable)
}

fn exchange(
    stream: &mut UnixStream,
    wire: &mut [u8],
    guard: impl Fn() -> Result<()>,
) -> Result<usize> {
    // Leave a byte for detecting overflow even at the exact limit.
    if wire.len() != MAX_WIRE + 1 {
        return Err(unavailable());
    }
    let mut request = REQUEST;
    let mut n = 0;
    loop {
        guard()?;
        let reading = request.is_empty();
        let event = if reading {
            PollFlags::IN
        } else {
            PollFlags::OUT
        };
        let progress = if reading {
            stream.read(&mut wire[n..])
        } else {
            stream.write(request)
        };
        match progress {
            Ok(0) if reading => {
                guard()?;
                return Ok(n);
            }
            Ok(0) => return Err(unavailable()),
            Ok(k) if reading => {
                n += k;
                if n > MAX_WIRE {
                    return Err(unavailable());
                }
            }
            Ok(k) => request = &request[k..],
            Err(e) if e.kind() == io::ErrorKind::Interrupted => (),
            Err(e) if e.kind() == io::ErrorKind::WouldBlock => {
                let mut fds = [PollFd::new(stream, event)];
                match poll(&mut fds, Some(&WAIT)) {
                    Ok(_) | Err(rustix::io::Errno::INTR) => (),
                    Err(_) => return Err(unavailable()),
                }
            }
            Err(_) => return Err(unavailable()),
        }
    }
}

// The connection always closes, but EOF alone is insufficient evidence.
// Accept exactly one complete, uncompressed JSON message with unambiguous
// framing. Docker emits chunked responses for larger information replies.
fn decode(wire: &mut [u8]) -> Option<Engine> {
    if wire.len() > MAX_WIRE || !wire.starts_with(b"HTTP/1.1 ") {
        return None;
    }
    let mut headers = [httparse::EMPTY_HEADER; 48];
    let mut message = httparse::Response::new(&mut headers);
    let httparse::Status::Complete(at) = message.parse(wire).ok()? else {
        return None;
    };
    if at > 8192
        || message.version != Some(1)
        || message.code != Some(200)
        || !wire[..at]
            .split_inclusive(|b| *b == b'\n')
            .all(|line| line.ends_with(b"\r\n"))
    {
        return None;
    }
    let mut length = None;
    let mut chunked = false;
    let mut json = false;
    for h in message.headers.iter() {
        if h.name.eq_ignore_ascii_case("content-type") {
            if json || !h.value.eq_ignore_ascii_case(b"application/json") {
                return None;
            }
            json = true;
        } else if h.name.eq_ignore_ascii_case("content-length") {
            if length.is_some() || !h.value.iter().all(u8::is_ascii_digit) {
                return None;
            }
            length = Some(std::str::from_utf8(h.value).ok()?.parse::<usize>().ok()?);
        } else if h.name.eq_ignore_ascii_case("transfer-encoding") {
            if chunked || !h.value.eq_ignore_ascii_case(b"chunked") {
                return None;
            }
            chunked = true;
        } else if h.name.eq_ignore_ascii_case("content-encoding")
            || h.name.eq_ignore_ascii_case("trailer")
        {
            return None;
        }
    }
    if !json || chunked == length.is_some() {
        return None;
    }
    let body = &mut wire[at..];
    let n = if chunked {
        unpack(body)?
    } else if length == Some(body.len()) {
        body.len()
    } else {
        return None;
    };
    profile(&body[..n])
}

fn unpack(body: &mut [u8]) -> Option<usize> {
    let (mut read, mut write) = (0, 0);
    for _ in 0..=1024 {
        let httparse::Status::Complete((header, size)) =
            httparse::parse_chunk_size(&body[read..]).ok()?
        else {
            return None;
        };
        let digits = body[read..read + header].strip_suffix(b"\r\n")?;
        if digits.is_empty() || !digits.iter().all(u8::is_ascii_hexdigit) {
            return None;
        }
        read += header;
        let end = read.checked_add(usize::try_from(size).ok()?)?;
        let tail = body.get(end..)?.strip_prefix(b"\r\n")?;
        if size == 0 {
            return tail.is_empty().then_some(write);
        }
        body.copy_within(read..end, write);
        write += end - read;
        read = end + 2;
    }
    None
}

#[derive(Deserialize)]
struct Profile<'a> {
    #[serde(rename = "ID")]
    id: &'a str,
    #[serde(rename = "OSType")]
    os: &'a str,
    #[serde(rename = "Architecture")]
    arch: &'a str,
    #[serde(rename = "SecurityOptions", deserialize_with = "security")]
    protected: bool,
}

fn security<'de, D: Deserializer<'de>>(d: D) -> std::result::Result<bool, D::Error> {
    struct Flags;
    impl<'de> de::Visitor<'de> for Flags {
        type Value = bool;
        fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
            f.write_str("local engine security options")
        }
        fn visit_seq<A: de::SeqAccess<'de>>(
            self,
            mut options: A,
        ) -> std::result::Result<bool, A::Error> {
            let (mut rootless, mut seccomp) = (false, false);
            while let Some(flag) = options.next_element::<&str>()? {
                match flag {
                    "name=rootless" if !rootless => rootless = true,
                    "name=seccomp"
                    | "name=seccomp,profile=builtin"
                    | "name=seccomp,profile=default"
                        if !seccomp =>
                    {
                        seccomp = true
                    }
                    _ if matches!(
                        flag.split(',').next(),
                        Some("name=seccomp" | "name=rootless")
                    ) =>
                    {
                        return Err(de::Error::custom("ambiguous engine profile"));
                    }
                    _ => (),
                }
            }
            Ok(rootless && seccomp)
        }
    }
    d.deserialize_seq(Flags)
}

fn profile(body: &[u8]) -> Option<Engine> {
    if !body.trim_ascii_start().starts_with(b"{") {
        return None;
    }
    let p: Profile<'_> = serde_json::from_slice(body).ok()?;
    if p.os != "linux"
        || p.arch != "x86_64"
        || !p.protected
        || !(32..=128).contains(&p.id.len())
        || !p
            .id
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b':' | b'-'))
    {
        return None;
    }
    Some(Engine(crate::problem::hash_json("bolt.engine/1", &p.id)))
}

#[cfg(test)]
mod tests {
    use super::*;

    const ID: &str = "11111111-2222-3333-4444-555555555555";
    const JSON: &str = r#"{"ID":"11111111-2222-3333-4444-555555555555","OSType":"linux","Architecture":"x86_64","SecurityOptions":["name=seccomp,profile=builtin","name=rootless","name=cgroupns"],"Extra":{"ignore":"private"}}"#;
    const HEADER: &str = "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n";
    const CHUNK: &str = "Transfer-Encoding: chunked\r\n";

    fn chunked(n: usize) -> Vec<u8> {
        let mut bytes = format!("{HEADER}{CHUNK}\r\n").into_bytes();
        for part in JSON.as_bytes().chunks(n) {
            write!(&mut bytes, "{:x}\r\n", part.len()).unwrap();
            bytes.extend_from_slice(part);
            bytes.extend_from_slice(b"\r\n");
        }
        bytes.extend_from_slice(b"0\r\n\r\n");
        bytes
    }

    #[test]
    fn equivalent_framing_binds_only_the_original_engine() {
        let binding = crate::problem::hash_json("bolt.engine/1", &ID);
        let mut fixed =
            format!("{HEADER}content-length: {}\r\n\r\n{JSON}", JSON.len()).into_bytes();
        assert_eq!(decode(&mut fixed).unwrap().binding(), binding);
        for n in 1..=JSON.len() {
            assert_eq!(decode(&mut chunked(n)).unwrap().binding(), binding);
        }
        let framed = chunked(20);
        for n in 0..framed.len() {
            assert!(decode(&mut framed[..n].to_vec()).is_none());
        }
        for profile_name in [
            "name=seccomp,profile=builtin",
            "name=seccomp,profile=default",
            "name=seccomp",
        ] {
            let body = JSON.replace("name=seccomp,profile=builtin", profile_name);
            assert_eq!(profile(body.as_bytes()).unwrap().binding(), binding);
        }
        assert_ne!(
            profile(JSON.replace(ID, &"b".repeat(36)).as_bytes())
                .unwrap()
                .binding(),
            binding
        );
    }

    #[test]
    fn wrong_daemon_or_unclear_flags_cannot_grant_execution() {
        for (a, b) in [
            ("linux", "other"),
            ("x86_64", "aarch64"),
            (ID, "short"),
            (ID, &" ".repeat(36)),
            ("name=rootless", "name=rootless_backup"),
            ("name=rootless", "note=name=rootless"),
            ("name=seccomp", "name=seccomp-old"),
            ("name=seccomp", "note=name=seccomp"),
            ("builtin", "unconfined"),
            ("name=cgroupns", "name=seccomp,profile=unconfined"),
            ("name=cgroupns", "name=rootless"),
            ("SecurityOptions", "Options"),
            (r#""ID""#, r#""ID":"different","ID""#),
            ("}", "} {}"),
        ] {
            assert!(
                profile(JSON.replace(a, b).as_bytes()).is_none(),
                "{a} → {b}"
            );
        }
        let array = format!(r#"["{ID}","linux","x86_64",["name=rootless","name=seccomp"]]"#);
        assert!(profile(array.as_bytes()).is_none());
    }

    #[test]
    fn ambiguity_overflow_trailers_and_truncation_are_unavailable() {
        let n = JSON.len();
        let length = format!("Content-Length: {n}\r\n");
        let raw = format!("{n:x}\r\n{JSON}\r\n0\r\n\r\n");
        let normal = format!("{HEADER}{length}\r\n{JSON}");
        let valid = format!("{HEADER}{CHUNK}\r\n{raw}");
        for bad in [
            normal.replace("200 OK", "302 Found"),
            format!("\r\n{normal}"),
            normal.replace("\r\n", "\n"),
            normal.replace("1.1", "1.0"),
            normal.replace("application/json", "text/plain"),
            normal.replace(&length, ""),
            normal.replace(&length, &format!("{length}{length}")),
            normal.replace(&length, &format!("Content-Length: {}\r\n", n + 1)),
            normal.replace(&length, &format!("Content-Length: +{n}\r\n")),
            format!("{normal}extra"),
            format!("{valid}extra"),
            format!("{HEADER}{length}{CHUNK}\r\n{raw}"),
            format!("{HEADER}{CHUNK}{CHUNK}\r\n{raw}"),
            format!("{HEADER}Content-Encoding: gzip\r\n{length}\r\n{JSON}"),
            format!("{HEADER}Content-Type: application/json\r\n{length}\r\n{JSON}"),
            format!("{HEADER}{CHUNK}\r\nffffffffffffffff\r\n{JSON}\r\n0\r\n\r\n"),
            valid.replace(&format!("{n:x}\r\n"), &format!("{n:x};ignored\r\n")),
            valid.replace("0\r\n\r\n", "0\r\nTrailer: unsupported\r\n\r\n"),
            format!("{HEADER}Extra: {}\r\n{length}\r\n{JSON}", "x".repeat(8300)),
            format!(
                "{HEADER}Content-Length: {}\r\n\r\n{JSON}{}",
                n + MAX_WIRE,
                " ".repeat(MAX_WIRE)
            ),
        ] {
            assert!(decode(&mut bad.into_bytes()).is_none());
        }
    }

    #[test]
    fn the_only_request_is_a_bounded_local_read() {
        let (mut client, mut peer) = UnixStream::pair().unwrap();
        client.set_nonblocking(true).unwrap();
        peer.set_read_timeout(Some(Duration::from_secs(2))).unwrap();
        let other = std::thread::spawn(move || {
            let mut input = [0; REQUEST.len()];
            peer.read_exact(&mut input).unwrap();
            assert_eq!(
                &input,
                b"GET /v1.47/info HTTP/1.1\r\nHost: docker\r\nConnection: close\r\n\r\n"
            );
            for b in chunked(17).chunks(23) {
                peer.write_all(b).unwrap();
            }
        });
        let mut bytes = vec![0; MAX_WIRE + 1];
        let n = exchange(&mut client, &mut bytes, || Ok(())).unwrap();
        other.join().unwrap();
        assert!(decode(&mut bytes[..n]).is_some());
    }

    #[test]
    fn stalled_and_oversized_replies_stop_within_the_local_allowance() {
        let (mut client, mut peer) = UnixStream::pair().unwrap();
        client.set_nonblocking(true).unwrap();
        let mut bytes = vec![0; MAX_WIRE + 1];
        let checks = std::cell::Cell::new(0);
        let stopped = exchange(&mut client, &mut bytes, || {
            checks.set(checks.get() + 1);
            if checks.get() >= 3 {
                return Err(Problem::exhausted("stalled"));
            }
            Ok(())
        });
        assert_eq!(stopped.unwrap_err().reason, "stalled");
        peer.set_read_timeout(Some(Duration::from_secs(2))).unwrap();
        peer.set_write_timeout(Some(Duration::from_secs(2)))
            .unwrap();
        let writer = std::thread::spawn(move || {
            peer.write_all(&vec![0; MAX_WIRE + 1]).unwrap();
            let mut requests = [0; 2 * REQUEST.len()];
            peer.read_exact(&mut requests).unwrap();
        });
        assert!(exchange(&mut client, &mut bytes, || Ok(())).is_err());
        writer.join().unwrap();
    }
}
