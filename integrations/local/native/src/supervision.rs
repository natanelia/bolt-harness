//! Endpoint ownership and pidfd supervision for the deferred Python peer.
use super::require;
use rustix::{
    event::{PollFd, PollFlags, Timespec, poll},
    fs::{Mode, OFlags, open},
    io::Errno,
    process::{Pid, PidfdFlags, Signal, geteuid, pidfd_open, pidfd_send_signal},
};
use std::{
    fs::{self, File, Metadata, OpenOptions},
    io::{self, Write},
    os::{
        fd::OwnedFd,
        unix::{
            fs::{FileTypeExt, MetadataExt, OpenOptionsExt},
            net::UnixListener,
        },
    },
    path::Path,
    process::Child,
};

// Retaining the inode prevents its number being recycled under the same name.
struct Pin {
    _file: File,
    original: Metadata,
}

impl Pin {
    fn new(file: File, socket: bool) -> io::Result<Self> {
        let m = file.metadata()?;
        require(
            m.uid() == geteuid().as_raw()
                && m.nlink() == 1
                && if socket {
                    m.file_type().is_socket()
                } else {
                    m.is_file()
                },
        )?;
        Ok(Self {
            _file: file,
            original: m,
        })
    }

    fn unlink(self, name: &str) -> io::Result<()> {
        // Resolve this single component relative to the original, private cwd.
        let now = fs::symlink_metadata(name)?;
        let was = self.original;
        require(
            now.dev() == was.dev()
                && now.ino() == was.ino()
                && now.mode() == was.mode()
                && now.nlink() == 1
                && now.uid() == was.uid()
                && now.len() == was.len()
                && now.ctime() == was.ctime()
                && now.ctime_nsec() == was.ctime_nsec()
                && now.mtime() == was.mtime()
                && now.mtime_nsec() == was.mtime_nsec(),
        )?;
        fs::remove_file(name)
    }
}

#[derive(Default)]
pub(super) struct Endpoint {
    socket: Option<Pin>,
    profile: Option<Pin>,
}

impl Endpoint {
    pub(super) fn listen(&mut self, path: &Path) -> io::Result<UnixListener> {
        let listener = UnixListener::bind(path)?;
        // The socket fd itself identifies a kernel object, not the filesystem inode.
        let flags = OFlags::PATH | OFlags::NOFOLLOW | OFlags::CLOEXEC;
        self.socket = Some(Pin::new(
            open("peer.sock", flags, Mode::empty())?.into(),
            true,
        )?);
        Ok(listener)
    }

    pub(super) fn publish(&mut self, bytes: &[u8]) -> io::Result<()> {
        let mut out = OpenOptions::new()
            .create_new(true)
            .write(true)
            .mode(0o600)
            .open("profile.json")?;
        let result = out.write_all(bytes);
        self.profile = Some(Pin::new(out, false)?);
        result
    }

    pub(super) fn cleanup(self, directory: &Path) -> io::Result<()> {
        // Before binding, only the launcher that created and pinned the
        // empty directory owns cleanup. A name alone is never a claim.
        if self.socket.is_none() && self.profile.is_none() {
            return Ok(());
        }
        let profile = self
            .profile
            .map_or(Ok(()), |pin| pin.unlink("profile.json"));
        let socket = self.socket.map_or(Ok(()), |pin| pin.unlink("peer.sock"));
        profile
            .and(socket)
            .and(remove_empty(directory, &File::open(".")?))
    }
}

pub(super) fn remove_empty(directory: &Path, pin: &File) -> io::Result<()> {
    let original = pin.metadata()?;
    let named = fs::symlink_metadata(directory)?;
    require(
        named.is_dir()
            && named.uid() == geteuid().as_raw()
            && named.dev() == original.dev()
            && named.ino() == original.ino(),
    )?;
    // rmdir fails closed if a foreign entry remains. Never recurse.
    fs::remove_dir(directory)
}

fn watch(worker: &OwnedFd, controller: Option<&OwnedFd>, loaded: bool) -> io::Result<()> {
    if let Some(parent) = controller {
        let mut fds = [
            PollFd::new(worker, PollFlags::IN),
            PollFd::new(parent, PollFlags::IN),
        ];
        loop {
            match poll(&mut fds, None) {
                Err(Errno::INTR) => continue,
                Err(error) => return Err(error.into()),
                // A live controller must not lose its peer silently, even
                // when a misconfigured interpreter reports successful exit.
                Ok(_) if fds[0].revents().contains(PollFlags::IN) => {
                    return require(!fds[1].revents().is_empty());
                }
                Ok(_) if !fds[1].revents().is_empty() => break,
                Ok(_) => return Err(io::ErrorKind::BrokenPipe.into()),
            }
        }
    }
    // Controller loss (or failed controller exec). Allow the child a short
    // graceful exit even if a native call or a stopped process prevents it.
    // A native CPU worker may still be releasing its model, dispatcher
    // and mappings when the terminal exits. Never delay the terminal.
    let grace = if loaded {
        Timespec {
            tv_sec: 2,
            tv_nsec: 0,
        }
    } else {
        Timespec {
            tv_sec: 0,
            tv_nsec: 300_000_000,
        }
    };
    let mut fds = [PollFd::new(worker, PollFlags::IN)];
    poll(&mut fds, Some(&grace))?;
    if !fds[0].revents().contains(PollFlags::IN) {
        pidfd_send_signal(worker, Signal::KILL)?;
    }
    Ok(())
}

pub(super) fn reap(mut child: Child, controller: Option<&OwnedFd>, loaded: bool) -> io::Result<()> {
    let watched = pidfd_open(Pid::from_child(&child), PidfdFlags::empty())
        .map_err(io::Error::from)
        .and_then(|fd| watch(&fd, controller, loaded));
    if watched.is_err() && matches!(child.try_wait(), Ok(None)) {
        // Even descriptor exhaustion must not abandon our uncollected child.
        let _ = child.kill();
    }
    let status = child.wait()?;
    watched?;
    require(status.success())
}
