//! A launcher must exec NymCode directly with one end of a fresh, same-user
//! AF_UNIX/SOCK_STREAM socketpair at NYMCODE_MCP_FD (inheritable, >= 3). It
//! authenticates the selected service, gives only that service the other end
//! and retains no aliases. Peer credentials identify the creator of a pair,
//! not the current holder. Claim before starting workers or children. Do not
//! reassign that descriptor, and exit on claim failure.
//!
//! We own only a CLOEXEC duplicate. The inherited number is never adopted
//! or closed as an owned Rust handle. Seal it against exec during claim,
//! then shut down both directions on drop, including denied or failed opens.
use super::mcp::Transport;
use crate::{
    problem::{Problem, Result},
    runtime::Clock,
};
use serde_json::Value;

pub(super) use platform::{Channel, Endpoint};

pub(super) fn claim() -> Result<Endpoint> {
    platform::claim()
}

pub(super) fn open<'a>(
    endpoint: Endpoint,
    clock: &'a Clock,
    authorize: impl Fn() -> Result<()> + 'a,
) -> Result<Channel<'a>> {
    platform::open(endpoint, clock, authorize)
}

#[cfg(not(any(target_os = "linux", target_os = "macos")))]
mod platform {
    use super::*;

    pub struct Endpoint(());
    pub struct Channel<'a>(std::marker::PhantomData<&'a ()>);

    impl Channel<'_> {
        pub fn call_started(&self) -> bool {
            false
        }
    }
    fn unsupported() -> Problem {
        Problem::blocked("The MCP socketpair channel is unavailable on this platform.")
    }
    pub(super) fn claim() -> Result<Endpoint> {
        Err(unsupported())
    }
    pub(super) fn open<'a>(
        _: Endpoint,
        _: &'a Clock,
        _: impl Fn() -> Result<()> + 'a,
    ) -> Result<Channel<'a>> {
        Err(unsupported())
    }
    impl Transport for Channel<'_> {
        fn send(&mut self, _: &Value) -> Result<()> {
            Err(unsupported())
        }
        fn receive(&mut self) -> Result<Value> {
            Err(unsupported())
        }
    }
}

#[cfg(any(target_os = "linux", target_os = "macos"))]
mod platform {
    use super::*;
    use crate::runtime::Deadline;
    use std::{
        io::{self, Read, Write},
        mem::{MaybeUninit, size_of},
        net::Shutdown,
        os::{
            fd::{AsRawFd, FromRawFd, OwnedFd, RawFd},
            unix::net::UnixStream,
        },
        sync::atomic::{AtomicBool, Ordering},
        time::Duration,
    };
    use zeroize::Zeroizing;

    const FRAME: usize = 64 * 1024;
    const SLICE: Duration = Duration::from_millis(20);
    static CLAIMED: AtomicBool = AtomicBool::new(false);

    pub struct Endpoint(UnixStream);

    impl Drop for Endpoint {
        fn drop(&mut self) {
            let _ = self.0.shutdown(Shutdown::Both);
        }
    }

    pub struct Channel<'a> {
        endpoint: Endpoint,
        clock: &'a Clock,
        deadline: Deadline,
        authorize: Box<dyn Fn() -> Result<()> + 'a>,
        bytes: Zeroizing<Vec<u8>>,
        phase: Phase,
        sends: u8,
        call_started: bool,
    }

    #[derive(PartialEq)]
    enum Phase {
        Ready,
        Waiting,
        Failed,
    }

    fn unavailable() -> Problem {
        Problem::blocked("Select one fresh same-user MCP socketpair via NYMCODE_MCP_FD.")
    }

    fn invalid() -> Problem {
        Problem::blocked("MCP channel closed, incomplete or out of sequence.")
    }

    fn stat(fd: RawFd) -> io::Result<libc::stat> {
        let mut out = MaybeUninit::uninit();
        // SAFETY: fstat accepts any descriptor number and initializes the
        // supplied stat on success. No ownership is inferred from the number.
        unsafe {
            if libc::fstat(fd, out.as_mut_ptr()) != 0 {
                return Err(io::Error::last_os_error());
            }
            Ok(out.assume_init())
        }
    }

    fn same(a: &libc::stat, b: &libc::stat) -> bool {
        a.st_dev == b.st_dev
            && a.st_ino == b.st_ino
            && a.st_uid == b.st_uid
            && a.st_mode == b.st_mode
    }

    #[cfg(target_os = "linux")]
    fn same_peer(fd: RawFd, uid: libc::uid_t) -> bool {
        let mut peer = MaybeUninit::<libc::ucred>::uninit();
        let mut len = size_of::<libc::ucred>() as libc::socklen_t;
        // SAFETY: getsockopt writes at most len bytes into peer, which is
        // read only after successful initialization of the full structure.
        unsafe {
            libc::getsockopt(
                fd,
                libc::SOL_SOCKET,
                libc::SO_PEERCRED,
                peer.as_mut_ptr().cast(),
                &mut len,
            ) == 0
                && len as usize == size_of::<libc::ucred>()
                && peer.assume_init().uid == uid
        }
    }

    #[cfg(target_os = "macos")]
    fn same_peer(fd: RawFd, uid: libc::uid_t) -> bool {
        let (mut peer, mut group) = (0, 0);
        // SAFETY: both output pointers remain valid throughout this call.
        unsafe { libc::getpeereid(fd, &mut peer, &mut group) == 0 && peer == uid }
    }

    fn stream_socket(fd: RawFd) -> bool {
        let mut kind: libc::c_int = 0;
        let mut len = size_of::<libc::c_int>() as libc::socklen_t;
        // SAFETY: the output size matches kind and both pointers are valid.
        unsafe {
            libc::getsockopt(
                fd,
                libc::SOL_SOCKET,
                libc::SO_TYPE,
                (&raw mut kind).cast(),
                &mut len,
            ) == 0
                && len as usize == size_of::<libc::c_int>()
                && kind == libc::SOCK_STREAM
        }
    }

    fn selected(input: &str) -> Result<RawFd> {
        let fd: RawFd = input.parse().map_err(|_| unavailable())?;
        if fd < 3 || input != fd.to_string() {
            return Err(unavailable());
        }
        Ok(fd)
    }

    pub(super) fn claim() -> Result<Endpoint> {
        if CLAIMED.swap(true, Ordering::AcqRel) {
            return Err(unavailable());
        }
        let id = std::env::var("NYMCODE_MCP_FD").map_err(|_| unavailable())?;
        pin(selected(&id)?)
    }

    fn pin(raw: RawFd) -> Result<Endpoint> {
        // SAFETY: an inherited descriptor is merely a number. F_GETFD and
        // F_DUPFD_CLOEXEC take that number without assuming Rust ownership.
        let copy = unsafe {
            if raw < 3 || libc::fcntl(raw, libc::F_GETFD) != 0 {
                return Err(unavailable());
            }
            let fd = libc::fcntl(raw, libc::F_DUPFD_CLOEXEC, 3);
            if fd < 0 {
                return Err(unavailable());
            }
            // The kernel allocated a previously unused number for this copy.
            OwnedFd::from_raw_fd(fd)
        };
        let fd = copy.as_raw_fd();
        let info = stat(fd).map_err(|_| unavailable())?;
        // SAFETY: geteuid has no preconditions.
        let uid = unsafe { libc::geteuid() };
        if info.st_mode & libc::S_IFMT != libc::S_IFSOCK
            || info.st_uid != uid
            || !stream_socket(fd)
            || !same_peer(fd, uid)
        {
            return Err(unavailable());
        }
        let stream = UnixStream::from(copy);
        // Both addresses must be unnamed. A connected listener has at least
        // one named address, including Linux abstract names.
        if !stream.local_addr().is_ok_and(|a| a.is_unnamed())
            || !stream.peer_addr().is_ok_and(|a| a.is_unnamed())
        {
            return Err(unavailable());
        }
        for stdio in 0..3 {
            match stat(stdio) {
                Ok(other) if !same(&info, &other) => {}
                Err(e) if e.raw_os_error() == Some(libc::EBADF) => {}
                _ => return Err(unavailable()),
            }
        }
        let original = stat(raw).map_err(|_| unavailable())?;
        // SAFETY: claim runs before any workers. Recheck identity and flags
        // before setting CLOEXEC on the original, never close it by number.
        if !same(&info, &original)
            || unsafe {
                libc::fcntl(raw, libc::F_GETFD) != 0
                    || libc::fcntl(raw, libc::F_SETFD, libc::FD_CLOEXEC) != 0
            }
        {
            return Err(unavailable());
        }
        Ok(Endpoint(stream))
    }

    pub(super) fn open<'a>(
        endpoint: Endpoint,
        clock: &'a Clock,
        authorize: impl Fn() -> Result<()> + 'a,
    ) -> Result<Channel<'a>> {
        let deadline = Deadline::after(Duration::from_secs(5));
        clock.guard()?;
        authorize()?;
        let stream = &endpoint.0;
        stream.set_nonblocking(false).map_err(|_| unavailable())?;
        stream
            .set_read_timeout(Some(SLICE))
            .map_err(|_| unavailable())?;
        stream
            .set_write_timeout(Some(SLICE))
            .map_err(|_| unavailable())?;
        let channel = Channel {
            endpoint,
            clock,
            deadline,
            authorize: Box::new(authorize),
            bytes: Zeroizing::new(vec![0; FRAME]),
            phase: Phase::Ready,
            sends: 0,
            call_started: false,
        };
        channel.check()?;
        channel.no_extra(false)?;
        Ok(channel)
    }

    fn amount(result: io::Result<usize>) -> Result<usize> {
        match result {
            Ok(0) => Err(invalid()),
            Ok(n) => Ok(n),
            Err(e)
                if matches!(
                    e.kind(),
                    io::ErrorKind::Interrupted
                        | io::ErrorKind::TimedOut
                        | io::ErrorKind::WouldBlock
                ) =>
            {
                Ok(0)
            }
            Err(_) => Err(invalid()),
        }
    }

    impl Channel<'_> {
        pub fn call_started(&self) -> bool {
            self.call_started
        }
        fn check(&self) -> Result<()> {
            self.clock.guard()?;
            if self.deadline.expired() {
                return Err(Problem::exhausted(
                    "MCP channel reached its five-second deadline.",
                ));
            }
            Ok(())
        }

        // No buffered second frame, unsolicited reply or partial next frame.
        // EOF is acceptable only after a complete newline-terminated response.
        fn no_extra(&self, allow_eof: bool) -> Result<()> {
            let mut one = 0u8;
            // SAFETY: peek at most one byte into a live local variable. The
            // stream remains owned by this channel throughout recv.
            let n = unsafe {
                libc::recv(
                    self.endpoint.0.as_raw_fd(),
                    (&raw mut one).cast(),
                    1,
                    libc::MSG_PEEK | libc::MSG_DONTWAIT,
                )
            };
            if n == 0 && allow_eof
                || n < 0 && io::Error::last_os_error().kind() == io::ErrorKind::WouldBlock
            {
                Ok(())
            } else {
                Err(invalid())
            }
        }

        fn begin(&mut self, expected: Phase) -> Result<()> {
            // Every early return after this point seals the channel.
            if std::mem::replace(&mut self.phase, Phase::Failed) != expected {
                return Err(invalid());
            }
            self.check()
        }
    }

    impl Transport for Channel<'_> {
        fn send(&mut self, message: &Value) -> Result<()> {
            self.begin(Phase::Ready)?;
            if self.sends >= 4 {
                return Err(invalid());
            }
            let mut space = &mut self.bytes[..FRAME - 1];
            serde_json::to_writer(&mut space, message).map_err(|_| invalid())?;
            let end = FRAME - space.len();
            self.bytes[end - 1] = b'\n';
            let mut sent = 0;
            while sent < end {
                self.check()?;
                (self.authorize)()?;
                self.check()?;
                self.no_extra(false)?;
                sent += amount(self.endpoint.0.write(&self.bytes[sent..end]))?;
                self.call_started |= sent > 0 && message["method"] == "tools/call";
            }
            self.check()?;
            self.sends += 1;
            self.phase = if message.get("id").is_some() {
                Phase::Waiting
            } else {
                Phase::Ready
            };
            Ok(())
        }

        fn receive(&mut self) -> Result<Value> {
            self.begin(Phase::Waiting)?;
            let mut used = 0;
            loop {
                self.check()?;
                let n = amount(self.endpoint.0.read(&mut self.bytes[used..]))?;
                let end = used + n;
                if let Some(idx) = self.bytes[used..end].iter().position(|b| *b == b'\n') {
                    if idx + 1 != n {
                        return Err(invalid());
                    }
                    let frame = &self.bytes[..end - 1];
                    let frame = frame.strip_suffix(b"\r").unwrap_or(frame);
                    if frame.contains(&b'\r') {
                        return Err(invalid());
                    }
                    self.check()?;
                    let value: Value = crate::wire::parse(frame).map_err(|_| invalid())?;
                    self.check()?;
                    self.no_extra(true)?;
                    self.phase = if value.get("method").is_some() && value.get("id").is_none() {
                        Phase::Waiting
                    } else {
                        Phase::Ready
                    };
                    return Ok(value);
                }
                if end == FRAME {
                    return Err(invalid());
                }
                used = end;
            }
        }
    }

    #[cfg(test)]
    mod tests {
        use super::*;
        use crate::{problem::Status, runtime::Limits};
        use serde_json::json;
        use std::{
            cell::Cell,
            io::{BufRead, BufReader},
            os::unix::net::UnixDatagram,
            sync::Arc,
            thread,
        };

        fn clock() -> Clock {
            Clock::new(Limits::new(10, 256), Arc::new(AtomicBool::new(false)))
        }

        fn pair() -> (Endpoint, UnixStream) {
            let (client, peer) = UnixStream::pair().unwrap();
            peer.set_read_timeout(Some(Duration::from_secs(2))).unwrap();
            peer.set_write_timeout(Some(Duration::from_secs(2)))
                .unwrap();
            (Endpoint(client), peer)
        }

        fn inherit(fd: RawFd) {
            // SAFETY: only the test-owned socket will be marked inheritable.
            assert_eq!(unsafe { libc::fcntl(fd, libc::F_SETFD, 0) }, 0);
        }

        fn flags(fd: RawFd) -> i32 {
            // SAFETY: F_GETFD takes a number, no ownership transfer.
            unsafe { libc::fcntl(fd, libc::F_GETFD) }
        }

        #[test]
        fn pin_only_one_inherited_stream_keep_other_handles_untouched() {
            fn sendable<T: Send>() {}
            sendable::<Endpoint>();
            for n in [
                "",
                "0",
                "1",
                "2",
                "-4",
                "03",
                "+3",
                "4 ",
                "/tmp/service",
                "2147483648",
            ] {
                assert!(selected(n).is_err());
            }
            assert_eq!(selected("43").unwrap(), 43);
            let (mut source, mut peer) = UnixStream::pair().unwrap();
            let raw = source.as_raw_fd();
            assert!(pin(raw).is_err());
            source.write_all(b"x").unwrap();
            let mut byte = [0; 1];
            peer.read_exact(&mut byte).unwrap();
            assert_eq!(&byte, b"x");
            inherit(raw);
            let endpoint = pin(raw).unwrap();
            assert_ne!(raw, endpoint.0.as_raw_fd());
            for fd in [raw, endpoint.0.as_raw_fd()] {
                assert_eq!(flags(fd), libc::FD_CLOEXEC);
            }
            assert!(pin(raw).is_err());
            drop(endpoint);
            assert_eq!(flags(raw), libc::FD_CLOEXEC);
            peer.set_nonblocking(true).unwrap();
            assert_eq!(peer.read(&mut byte).unwrap(), 0);
            let (dgram, other) = UnixDatagram::pair().unwrap();
            inherit(dgram.as_raw_fd());
            assert!(pin(dgram.as_raw_fd()).is_err());
            assert_eq!(flags(dgram.as_raw_fd()), 0);
            assert_eq!(dgram.send(b"z").unwrap(), 1);
            assert_eq!(other.recv(&mut byte).unwrap(), 1);
            assert_eq!(&byte, b"z");
        }

        #[test]
        fn exact_protocol_over_one_pair_reauthorizes_every_send() {
            let (endpoint, peer) = pair();
            let clock = clock();
            let calls = Cell::new(0);
            let mut client = super::super::open(endpoint, &clock, || {
                calls.set(calls.get() + 1);
                Ok(())
            })
            .unwrap();
            let server = thread::spawn(move || {
                let mut input = BufReader::new(peer);
                for (index, method) in [
                    "initialize",
                    "notifications/initialized",
                    "tools/list",
                    "tools/call",
                ]
                .iter()
                .enumerate()
                {
                    let mut line = String::new();
                    input.read_line(&mut line).unwrap();
                    assert!(line.ends_with('\n'));
                    let req: Value = serde_json::from_str(&line).unwrap();
                    assert_eq!(req["method"], *method);
                    let result = match index {
                        0 => json!({"protocolVersion":"2025-06-18","capabilities":{"tools":{}},
                                "serverInfo":{"name":"docs","version":"1"}}),
                        1 => {
                            assert!(req.get("id").is_none());
                            continue;
                        }
                        2 => json!({"tools":[{"name":"find","inputSchema":{"type":"object"}}]}),
                        _ => json!({"content":[{"type":"text","text":"answer"}]}),
                    };
                    let reply = json!({"jsonrpc":"2.0","id":req["id"],"result":result});
                    let out = input.get_mut();
                    out.write_all(reply.to_string().as_bytes()).unwrap();
                    out.write_all(b"\r\n").unwrap();
                }
            });
            let inv = super::super::super::mcp::inventory(&mut client).unwrap();
            let result =
                super::super::super::mcp::call(&mut client, &inv, "find", &json!({})).unwrap();
            server.join().unwrap();
            assert_eq!(result, "answer");
            assert_eq!(calls.get(), 5);
            assert!(client.send(&json!({"id":4})).is_err());
        }

        fn request(client: &mut Channel<'_>) {
            client.send(&json!({"id":1})).unwrap();
        }

        #[test]
        fn reject_unsolicited_frames_malformed_replies_and_extra_bytes() {
            let clock = clock();
            let (endpoint, mut server) = pair();
            server.write_all(b"{}\n").unwrap();
            assert!(open(endpoint, &clock, || Ok(())).is_err());
            for bad in [
                b"{}".as_slice(),
                b"{}\n{}\n",
                b"{}\n{",
                b"{\r}\n",
                b"{}\xff\n",
                b"{\"id\":1,\"id\":2}\n",
                b"\n",
                b"{}{}\n",
            ] {
                let (endpoint, mut peer) = pair();
                let mut client = open(endpoint, &clock, || Ok(())).unwrap();
                request(&mut client);
                peer.write_all(bad).unwrap();
                peer.shutdown(Shutdown::Write).unwrap();
                assert!(client.receive().is_err());
                assert!(client.send(&json!({"id":2})).is_err());
            }
            let (endpoint, mut peer) = pair();
            let mut client = open(endpoint, &clock, || Ok(())).unwrap();
            peer.write_all(b"{}\n").unwrap();
            assert!(client.send(&json!({"id":1})).is_err());
            let (endpoint, _peer) = pair();
            let mut client = open(endpoint, &clock, || Ok(())).unwrap();
            request(&mut client);
            assert!(client.send(&json!({"id":2})).is_err());
        }

        #[test]
        fn once_revoked_no_bytes_or_retries() {
            let clock = clock();
            let (endpoint, mut peer) = pair();
            assert!(open(endpoint, &clock, || Err(unavailable())).is_err());
            assert_eq!(peer.read(&mut [0]).unwrap(), 0);
            let (endpoint, mut peer) = pair();
            let allowed = Cell::new(true);
            let mut client = open(endpoint, &clock, || {
                if allowed.get() {
                    Ok(())
                } else {
                    Err(unavailable())
                }
            })
            .unwrap();
            allowed.set(false);
            assert!(client.send(&json!({"id":1})).is_err());
            allowed.set(true);
            assert!(client.send(&json!({"id":1})).is_err());
            drop(client);
            assert_eq!(peer.read(&mut [0]).unwrap(), 0);
        }

        #[test]
        fn frames_are_bounded_including_the_newline() {
            let clock = clock();
            let (endpoint, mut peer) = pair();
            let mut client = open(endpoint, &clock, || Ok(())).unwrap();
            assert!(
                client
                    .send(&json!({"id":1,"data":"x".repeat(FRAME)}))
                    .is_err()
            );
            drop(client);
            assert_eq!(peer.read(&mut [0]).unwrap(), 0);
            for n in [FRAME, FRAME + 1] {
                let (endpoint, mut peer) = pair();
                let mut client = open(endpoint, &clock, || Ok(())).unwrap();
                request(&mut client);
                let writer = thread::spawn(move || {
                    // Drain the request before closing so the peer observes
                    // an orderly EOF rather than a reset with unread input.
                    let mut request = [0; 9];
                    peer.read_exact(&mut request).unwrap();
                    assert_eq!(&request, b"{\"id\":1}\n");
                    let mut bytes = vec![b' '; n];
                    bytes[..2].copy_from_slice(b"{}");
                    bytes[n - 1] = b'\n';
                    peer.write_all(&bytes).unwrap();
                });
                let got = client.receive();
                writer.join().unwrap();
                assert_eq!(got.is_ok(), n == FRAME);
            }
        }

        #[test]
        fn cancellation_and_overall_timeout_close_pending_reads() {
            let stop = Arc::new(AtomicBool::new(false));
            let task = Clock::new(Limits::new(10, 256), stop.clone());
            let (endpoint, _peer) = pair();
            let mut client = open(endpoint, &task, || Ok(())).unwrap();
            request(&mut client);
            client.deadline = Deadline::after(Duration::ZERO);
            assert_eq!(client.receive().unwrap_err().status, Status::Exhausted);
            let (endpoint, _peer) = pair();
            let mut client = open(endpoint, &task, || Ok(())).unwrap();
            request(&mut client);
            let signal = thread::spawn(move || {
                thread::sleep(SLICE);
                stop.store(true, Ordering::SeqCst);
            });
            assert_eq!(client.receive().unwrap_err().status, Status::Cancelled);
            signal.join().unwrap();
        }
    }
}
