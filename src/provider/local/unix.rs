//! The client discloses no prompt until the peer has authenticated both
//! fresh nonces, the model digest and the declared memory profile.
use super::Config;
use crate::{
    problem::{Problem, Result, digest, valid_hex},
    provider::provider_error,
    runtime::{Clock, Deadline, Metrics},
    source,
};
use ring::hmac::{self, Key};
use std::{
    io::{ErrorKind, Read, Write},
    os::unix::{
        fs::{FileTypeExt, MetadataExt},
        net::UnixStream,
    },
    path::Path,
    sync::{Arc, mpsc},
    time::Duration,
};
use zeroize::Zeroizing;

const TIMEOUT: Duration = Duration::from_millis(40);
pub(super) struct Peer {
    pub identity: String,
    key: Arc<Key>,
}

fn refused() -> Problem {
    provider_error("Local model peer unavailable, changed or unauthenticated. No fallback.")
}
pub(super) fn withhold_key(data: &[u8]) -> Result<()> {
    let raw = Zeroizing::new(std::env::var("NYMCODE_LOCAL_SECRET").unwrap_or_default());
    if !valid_hex(&raw, 64) || memchr::memmem::find(data, raw.as_bytes()).is_some() {
        return Err(Problem::blocked("Withheld local credential material."));
    }
    Ok(())
}

fn auth_key() -> Result<Key> {
    let raw = Zeroizing::new(std::env::var("NYMCODE_LOCAL_SECRET").unwrap_or_default());
    if !valid_hex(&raw, 64) {
        return Err(Problem::blocked(
            "Use the same private, random NYMCODE_LOCAL_SECRET on the local model peer and NymCode.",
        ));
    }
    let bytes = Zeroizing::new(hex::decode(raw.as_bytes()).map_err(|_| refused())?);
    Ok(Key::new(hmac::HMAC_SHA256, &bytes))
}

impl Peer {
    pub fn new(config: &Config, project: &Path) -> Result<Self> {
        let path = &config.socket;
        let parent = path.parent().ok_or_else(refused)?;
        let (location, dir) = source::root(parent)?;
        source::excludes(Some(project), &location, &dir)?;
        let name = path
            .file_name()
            .and_then(|p| p.to_str())
            .filter(|s| source::component_ok(s))
            .ok_or_else(refused)?;
        let meta = std::fs::symlink_metadata(path).map_err(|_| refused())?;
        let owner = std::fs::symlink_metadata(parent).map_err(|_| refused())?;
        // SAFETY: geteuid has no preconditions.
        let uid = unsafe { libc::geteuid() };
        if !meta.file_type().is_socket()
            || meta.nlink() != 1
            || !owner.is_dir()
            || owner.uid() != uid
            || meta.uid() != uid
            || owner.mode() & 0o077 != 0
            || meta.mode() & 0o077 != 0
        {
            return Err(Problem::blocked(
                "Select an owner-only socket inside a private directory.",
            ));
        }
        let key = Arc::new(auth_key()?);
        let scope = hmac::sign(&key, b"bolt.local/1 identity");
        let identity = digest(
            "bolt.local.endpoint/1",
            &[
                location.as_os_str().as_encoded_bytes(),
                name.as_bytes(),
                &meta.dev().to_le_bytes(),
                &meta.ino().to_le_bytes(),
                &uid.to_le_bytes(),
                scope.as_ref(),
            ],
        );
        Ok(Self { identity, key })
    }

    pub fn authenticate(&self, config: &Config, clock: &Clock) -> Result<Channel> {
        clock.guard()?;
        // Unix connect can wait on a full listen queue. The connector has
        // neither credentials nor a prompt. Only this controller can send.
        let path = config.socket.clone();
        let connect = Deadline::after(Duration::from_secs(3));
        let deadline = Deadline::after(Duration::from_secs(4));
        let (tx, rx) = mpsc::sync_channel(1);
        std::thread::Builder::new()
            .stack_size(96 * 1024)
            .name("nymcode-local-connect".into())
            .spawn(move || {
                let _ = tx.send(UnixStream::connect(path));
            })
            .map_err(|_| refused())?;
        let mut socket = loop {
            clock.guard()?;
            if connect.expired() {
                return Err(refused());
            }
            match rx.recv_timeout(TIMEOUT) {
                Ok(Ok(socket)) => break socket,
                Err(mpsc::RecvTimeoutError::Timeout) => continue,
                _ => return Err(refused()),
            }
        };
        same_user(&socket)?;
        socket
            .set_read_timeout(Some(TIMEOUT))
            .map_err(|_| refused())?;
        socket
            .set_write_timeout(Some(TIMEOUT))
            .map_err(|_| refused())?;
        let mut nonces = [0u8; 64];
        getrandom::fill(&mut nonces[..32]).map_err(|_| refused())?;
        send(&mut socket, &nonces[..32], clock, deadline)?;
        receive(&mut socket, &mut nonces[32..], clock, deadline)?;
        let mut tag = [0; 32];
        receive(&mut socket, &mut tag, clock, deadline)?;
        let proof = [
            b"bolt.local/1 hello\0".as_slice(),
            &nonces,
            config.model_sha256.as_bytes(),
            &config.memory_mib.to_be_bytes(),
        ]
        .concat();
        hmac::verify(&self.key, &proof, &tag).map_err(|_| refused())?;
        check(clock, deadline)?;
        Ok(Channel {
            socket,
            key: self.key.clone(),
            nonces,
        })
    }
}

#[cfg(target_os = "linux")]
fn same_user(stream: &UnixStream) -> Result<()> {
    use std::os::fd::AsRawFd;
    let mut cred = std::mem::MaybeUninit::<libc::ucred>::uninit();
    let mut len = std::mem::size_of::<libc::ucred>() as libc::socklen_t;
    // SAFETY: SO_PEERCRED writes ucred, checked for success and exact size.
    unsafe {
        if libc::getsockopt(
            stream.as_raw_fd(),
            libc::SOL_SOCKET,
            libc::SO_PEERCRED,
            cred.as_mut_ptr().cast(),
            &mut len,
        ) != 0
            || len as usize != std::mem::size_of::<libc::ucred>()
            || cred.assume_init().uid != libc::geteuid()
        {
            return Err(refused());
        }
    }
    Ok(())
}
#[cfg(target_os = "macos")]
fn same_user(stream: &UnixStream) -> Result<()> {
    use std::os::fd::AsRawFd;
    let (mut uid, mut gid) = (0, 0);
    // SAFETY: both output pointers are valid for the entire call.
    if unsafe {
        libc::getpeereid(stream.as_raw_fd(), &mut uid, &mut gid) != 0 || uid != libc::geteuid()
    } {
        return Err(refused());
    }
    Ok(())
}
#[cfg(not(any(target_os = "linux", target_os = "macos")))]
fn same_user(_: &UnixStream) -> Result<()> {
    Err(refused())
}

fn check(clock: &Clock, deadline: Deadline) -> Result<()> {
    clock.guard()?;
    if deadline.expired() {
        return Err(provider_error("Local model timeout. No retry."));
    }
    Ok(())
}
fn amount(result: std::io::Result<usize>) -> Result<usize> {
    match result {
        Ok(0) => Err(refused()),
        Ok(n) => Ok(n),
        Err(e)
            if matches!(
                e.kind(),
                ErrorKind::Interrupted | ErrorKind::WouldBlock | ErrorKind::TimedOut
            ) =>
        {
            Ok(0)
        }
        Err(_) => Err(refused()),
    }
}
fn send(
    stream: &mut UnixStream,
    mut bytes: &[u8],
    clock: &Clock,
    deadline: Deadline,
) -> Result<()> {
    while !bytes.is_empty() {
        check(clock, deadline)?;
        let n = amount(stream.write(bytes))?;
        bytes = &bytes[n..];
    }
    Ok(())
}
fn receive(
    stream: &mut UnixStream,
    mut bytes: &mut [u8],
    clock: &Clock,
    deadline: Deadline,
) -> Result<()> {
    while !bytes.is_empty() {
        check(clock, deadline)?;
        let n = amount(stream.read(bytes))?;
        bytes = &mut bytes[n..];
    }
    Ok(())
}

pub(super) struct Channel {
    socket: UnixStream,
    key: Arc<Key>,
    nonces: [u8; 64],
}
impl Channel {
    pub fn exchange(mut self, body: &[u8], clock: &Clock, m: &mut Metrics) -> Result<Vec<u8>> {
        let deadline = Deadline::after(Duration::from_secs(150));
        let start = clock.elapsed();
        let mut mac = hmac::Context::with_key(&self.key);
        mac.update(b"bolt.local/1 request\0");
        mac.update(&self.nonces);
        mac.update(body);
        let tag = mac.sign();
        send(
            &mut self.socket,
            &(body.len() as u32).to_be_bytes(),
            clock,
            deadline,
        )?;
        send(&mut self.socket, tag.as_ref(), clock, deadline)?;
        send(&mut self.socket, body, clock, deadline)?;
        m.bytes_in = body.len() as u64;
        let mut size = [0; 4];
        receive(&mut self.socket, &mut size[..1], clock, deadline)?;
        m.response_clock = Some(crate::runtime::ResponseClock::LocalFrame);
        m.first_byte_us = Some(clock.elapsed().saturating_sub(start));
        receive(&mut self.socket, &mut size[1..], clock, deadline)?;
        let len = u32::from_be_bytes(size) as usize;
        if !(1..=64 * 1024).contains(&len) {
            return Err(refused());
        }
        let mut tag = [0; 32];
        receive(&mut self.socket, &mut tag, clock, deadline)?;
        let mut signed = Vec::with_capacity(len + 96);
        signed.extend_from_slice(b"bolt.local/1 response\0");
        signed.extend_from_slice(&self.nonces);
        let head = signed.len();
        signed.resize(head + len, 0);
        receive(&mut self.socket, &mut signed[head..], clock, deadline)?;
        hmac::verify(&self.key, &signed, &tag).map_err(|_| refused())?;
        signed.drain(..head);
        m.bytes_out = len as u64;
        check(clock, deadline)?;
        Ok(signed)
    }
}
