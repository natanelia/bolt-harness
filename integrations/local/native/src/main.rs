//! Start a private local peer without importing a model runtime at the prompt.
#![forbid(unsafe_code)]
#[cfg(not(target_os = "linux"))]
compile_error!("nymcode-local needs native Linux process descriptors");

use rustix::event::{PollFd, PollFlags, poll};
use rustix::fs::{Mode, OFlags, ResolveFlags};
use rustix::io::{FdFlags, fcntl_setfd};
use rustix::process::{PidfdFlags, geteuid, getppid, pidfd_open, umask};
use serde::{Deserialize, Serialize};
use serde_json::json;
use sha2::{Digest, Sha256};
use std::{
    env,
    fs::{self, File},
    io::{self, Read, Write},
    net::Shutdown,
    os::{
        fd::{AsRawFd, OwnedFd},
        unix::{
            fs::MetadataExt,
            net::{UnixListener, UnixStream},
            process::CommandExt,
        },
    },
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    time::Duration,
};
use zeroize::{Zeroize, Zeroizing};

mod supervision;

const MIB: u64 = 1 << 20;
const PROFILE: u64 = 8192;
const BRIDGE: &[u8] = include_bytes!("../../chat.py");
const PEER: &[u8] = include_bytes!("../../peer.py");

fn require(ok: bool) -> io::Result<()> {
    if ok {
        Ok(())
    } else {
        Err(io::ErrorKind::InvalidInput.into())
    }
}

fn trusted(path: &Path) -> bool {
    path.is_absolute()
        && path
            .components()
            .all(|c| !matches!(c, std::path::Component::ParentDir))
}

fn checked(root: impl std::os::fd::AsFd, path: &Path, directory: bool) -> io::Result<File> {
    let flags = OFlags::RDONLY | OFlags::CLOEXEC | OFlags::NOFOLLOW | OFlags::NONBLOCK;
    Ok(rustix::fs::openat2(
        root,
        path,
        if directory {
            flags | OFlags::DIRECTORY
        } else {
            flags
        },
        Mode::empty(),
        ResolveFlags::NO_SYMLINKS | ResolveFlags::NO_MAGICLINKS,
    )?
    .into())
}

fn owner(file: &File, directory: bool) -> io::Result<()> {
    let meta = file.metadata()?;
    require(
        meta.uid() == geteuid().as_raw()
            && meta.mode() & 0o7777 == if directory { 0o700 } else { 0o600 }
            && (directory || (meta.is_file() && meta.nlink() == 1 && meta.size() <= PROFILE)),
    )
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Profile {
    schema: String,
    fixture: bool,
    nymcode: PathBuf,
    python: PathBuf,
    bridge: PathBuf,
    gguf: Option<PathBuf>,
    metadata: Option<[u64; 5]>,
    model: Option<String>,
    memory_mib: u64,
    threads: u8,
    guided: bool,
    reuse_prefix: bool,
}

impl Profile {
    fn load(path: &Path) -> io::Result<Self> {
        let Some((parent, name)) = path.parent().zip(path.file_name()) else {
            return Err(io::ErrorKind::InvalidInput.into());
        };
        require(
            trusted(path)
                && !path.starts_with(env::current_dir()?)
                && path.extension().is_some_and(|s| s == "json"),
        )?;
        let dir = checked(rustix::fs::CWD, parent, true)?;
        owner(&dir, true)?;
        let file = checked(&dir, Path::new(name), false)?;
        owner(&file, false)?;
        let mut data = vec![];
        file.take(PROFILE + 1).read_to_end(&mut data)?;
        require(data.len() as u64 <= PROFILE)?;
        let result: Self = serde_json::from_slice(&data)?;
        result.valid()?;
        Ok(result)
    }

    fn valid(&self) -> io::Result<()> {
        require(
            self.schema == "bolt.local.launch/1"
                && trusted(&self.nymcode)
                && trusted(&self.bridge)
                && trusted(&self.python)
                && (64..=1_047_552).contains(&self.memory_mib)
                && (1..=16).contains(&self.threads),
        )?;
        match (&self.gguf, &self.model, self.metadata) {
            (Some(path), Some(hash), Some(_)) => require(
                !self.fixture
                    && trusted(path)
                    && hash.len() == 64
                    && hash
                        .bytes()
                        .all(|v| v.is_ascii_digit() || (b'a'..=b'f').contains(&v)),
            ),
            (None, None, None) => require(self.fixture && !self.reuse_prefix && !self.guided),
            _ => Err(io::ErrorKind::InvalidInput.into()),
        }
    }

    fn open_model(&self) -> io::Result<Option<File>> {
        let Some(path) = self.gguf.as_ref() else {
            return Ok(None);
        };
        // This rejects common stale configurations early. The activated peer
        // checks the complete digest on this very descriptor before loading.
        let model = checked(rustix::fs::CWD, path, false)?;
        let meta = model.metadata()?;
        fn ns(seconds: i64, fraction: i64) -> Option<u64> {
            let nanos = i128::from(seconds) * 1_000_000_000 + i128::from(fraction);
            u64::try_from(nanos).ok()
        }
        let changed = ns(meta.ctime(), meta.ctime_nsec());
        let modified = ns(meta.mtime(), meta.mtime_nsec());
        require(
            meta.is_file()
                && (4..=MIB * self.memory_mib).contains(&meta.len())
                && changed.is_some()
                && modified.is_some()
                && self.metadata
                    == Some([
                        meta.dev(),
                        meta.ino(),
                        meta.len(),
                        modified.unwrap_or(0),
                        changed.unwrap_or(0),
                    ]),
        )?;
        Ok(Some(model))
    }
}

fn matches_file(path: &Path, expected: &[u8]) -> io::Result<()> {
    let input = checked(rustix::fs::CWD, path, false)?;
    let m = input.metadata()?;
    require(m.is_file() && m.len() == expected.len() as u64)?;
    let mut bytes = vec![];
    input.take(m.len() + 1).read_to_end(&mut bytes)?;
    require(bytes == expected)
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Job {
    profile: Profile,
    directory: [u64; 2],
    pid: i32,
    key: String,
}

impl Drop for Job {
    fn drop(&mut self) {
        self.key.zeroize();
    }
}

// Never use a command string, an inherited environment or a path from the
// checkout to start the runtime. Pass the key down one private socket.
fn payload(bytes: &[u8]) -> io::Result<Stdio> {
    let (mut send, receive) = UnixStream::pair()?;
    require(bytes.len() <= 4096)?;
    send.write_all(bytes)?;
    send.shutdown(Shutdown::Write)?;
    Ok(Stdio::from(OwnedFd::from(receive)))
}

fn activate(
    job: &Job,
    listener: &UnixListener,
    parent: &OwnedFd,
    model: Option<&File>,
    initial: &UnixStream,
) -> io::Result<Child> {
    let p = &job.profile;
    matches_file(&p.bridge, BRIDGE)?;
    matches_file(&p.bridge.with_file_name("peer.py"), PEER)?;
    #[derive(Serialize)]
    struct Activation<'a> {
        supervisor: u32,
        pid: i32,
        key: &'a str,
        threads: u8,
        memory_mib: u64,
        model: Option<&'a str>,
        guided: bool,
        reuse_prefix: bool,
    }
    let config = Zeroizing::new(serde_json::to_vec(&Activation {
        supervisor: std::process::id(),
        pid: job.pid,
        key: &job.key,
        threads: p.threads,
        memory_mib: p.memory_mib,
        model: p.model.as_deref(),
        guided: p.guided,
        reuse_prefix: p.reuse_prefix,
    })?);
    let mut runtime = Command::new(&p.python);
    runtime
        .env_clear()
        .env("HOME", env::current_dir()?)
        .env("LANG", "C.UTF-8")
        .env("PATH", "/usr/bin:/bin")
        .arg("-IB")
        .arg(&p.bridge)
        .arg("_activated")
        .arg(parent.as_raw_fd().to_string())
        .arg(model.map_or(-1, AsRawFd::as_raw_fd).to_string())
        .arg(listener.as_raw_fd().to_string())
        .arg(initial.as_raw_fd().to_string())
        .stdin(payload(&config)?)
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    fcntl_setfd(listener, FdFlags::empty())?;
    fcntl_setfd(initial, FdFlags::empty())?;
    fcntl_setfd(parent, FdFlags::empty())?;
    if let Some(file) = model {
        fcntl_setfd(file, FdFlags::empty())?;
    }
    runtime.spawn()
}

fn serve(job: Job, directory: &Path, owned: &mut supervision::Endpoint) -> io::Result<()> {
    let p = &job.profile;
    p.valid()?;
    let controller = getppid().ok_or(io::ErrorKind::BrokenPipe)?;
    require(controller.as_raw_nonzero().get() == job.pid)?;
    let parent = pidfd_open(controller, PidfdFlags::empty())?;
    require(getppid() == Some(controller))?;
    let model = p.open_model()?;
    let path = directory.join("peer.sock");
    let listener = owned.listen(&path)?;
    let mut profile = json!({
        "schema":"bolt.local/1","socket":path, "memory_mib": p.memory_mib,
        "model_sha256": p.model.clone().unwrap_or_else(||
            hex::encode(Sha256::digest(b"bolt.local/1 deterministic fixture")))
    });
    if p.reuse_prefix {
        profile["reuse_prefix"] = json!(true);
    }
    owned.publish(&serde_json::to_vec(&profile)?)?;
    require(rustix::io::write(io::stdin(), b"R")? == 1)?;
    // The launcher closes its end on successful exec. If exec fails, the
    // launcher sends an abort before waiting for cleanup.
    require(io::stdin().read(&mut [0; 1])? == 0)?;
    let mut fds = [
        PollFd::new(&parent, PollFlags::IN),
        PollFd::new(&listener, PollFlags::IN),
    ];
    loop {
        match poll(&mut fds, None) {
            Err(rustix::io::Errno::INTR) => continue,
            Err(e) => return Err(e.into()),
            Ok(_) if !fds[0].revents().is_empty() => return Ok(()),
            Ok(_) if fds[1].revents().contains(PollFlags::IN) => {
                let (first, _) = listener.accept()?;
                let who = rustix::net::sockopt::socket_peercred(&first)?;
                if who.pid == controller && who.uid == geteuid() {
                    let child = activate(&job, &listener, &parent, model.as_ref(), &first)?;
                    // Do not retain a connected socket, model or controller key.
                    let loaded = model.is_some();
                    drop((first, listener, model, job));
                    return supervision::reap(child, Some(&parent), loaded);
                }
            }
            Ok(_) => return Err(io::ErrorKind::BrokenPipe.into()),
        }
    }
}

fn hold() -> io::Result<()> {
    umask(Mode::from_bits_retain(0o077));
    let dir = env::current_dir()?;
    require(
        dir.parent() == Some(Path::new("/tmp"))
            && dir
                .file_name()
                .and_then(|s| s.to_str())
                .is_some_and(|name| {
                    name.starts_with("nymcode-chat-") && name.len() == "nymcode-chat-".len() + 8
                })
            && fs::read_dir(&dir)?.next().is_none(),
    )?;
    let cwd = File::open(".")?;
    owner(&cwd, true)?;
    let job = read_job(&cwd)?;
    let mut owned = supervision::Endpoint::default();
    let result = serve(job, &dir, &mut owned);
    result.and(owned.cleanup(&dir))
}

fn read_job(cwd: &File) -> io::Result<Job> {
    // Bypass the process-wide buffered stdin for the private job body.
    let mut input = UnixStream::from(rustix::io::dup(io::stdin())?);
    let sender = rustix::net::sockopt::socket_peercred(&input)?;
    require(sender.uid == geteuid() && getppid() == Some(sender.pid))?;
    let mut header = [0; 4];
    input.read_exact(&mut header)?;
    let length = u32::from_be_bytes(header);
    require(u64::from(length) <= 2 * PROFILE)?;
    let mut bytes = Zeroizing::new(vec![0; length as usize]);
    input.read_exact(&mut bytes)?;
    let job: Job = serde_json::from_slice(&bytes)?;
    let identity = cwd.metadata()?;
    require(
        job.pid == sender.pid.as_raw_nonzero().get()
            && job.directory == [identity.dev(), identity.ino()],
    )?;
    Ok(job)
}

fn start(profile: Profile) -> io::Result<()> {
    let mut secret = Zeroizing::new([0u8; 32]);
    getrandom::fill(secret.as_mut()).map_err(|_| io::ErrorKind::Other)?;
    let directory = tempfile::Builder::new()
        .prefix("nymcode-chat-")
        .rand_bytes(8)
        .permissions(std::os::unix::fs::PermissionsExt::from_mode(0o700))
        .tempdir_in("/tmp")?
        .keep(); // A TempDir drop recursively deletes unknown entries.
    let pin = checked(rustix::fs::CWD, &directory, true)?;
    let identity = pin.metadata()?;
    let job = Job {
        profile,
        directory: [identity.dev(), identity.ino()],
        pid: std::process::id() as i32,
        key: hex::encode(*secret),
    };
    let result = launch(&job, &directory);
    // An error before the broker starts may leave an empty directory.
    // After a successful exec only the broker remains responsible.
    result.and(supervision::remove_empty(&directory, &pin))
}

fn launch(job: &Job, directory: &Path) -> io::Result<()> {
    require(!directory.starts_with(env::current_dir()?))?;
    let (mut link, worker) = UnixStream::pair()?;
    link.set_read_timeout(Some(Duration::from_secs(8)))?;
    let broker = Command::new(env::current_exe()?)
        .arg("--listen")
        .env_clear()
        .process_group(0)
        .stdin(Stdio::from(OwnedFd::from(worker)))
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .current_dir(directory)
        .spawn()?;
    let mut launch = || -> io::Result<()> {
        let message = Zeroizing::new(serde_json::to_vec(job)?);
        require(message.len() as u64 <= 2 * PROFILE)?;
        link.write_all(&(message.len() as u32).to_be_bytes())?;
        link.write_all(&message)?;
        let mut ready = [0];
        link.read_exact(&mut ready)?;
        require(ready == *b"R")?;
        let p = &job.profile;
        let mut app = Command::new(&p.nymcode);
        app.arg("chat")
            .args(["--provider", "local", "--local-profile"])
            .arg(directory.join("profile.json"))
            .arg("--memory-mib")
            .arg((p.memory_mib + 1024).to_string())
            .env("NYMCODE_LOCAL_SECRET", &job.key);
        if p.guided {
            app.args(["--help-level", "guided"]);
        }
        Err(app.exec())
    };
    let result = launch();
    let _ = link.write_all(b"X");
    drop(link);
    let _ = supervision::reap(broker, None, false);
    result
}

mod setup;

fn main() {
    let args: Vec<_> = env::args_os().skip(1).collect();
    let result = match args.as_slice() {
        [] => match setup::default_profile() {
            Ok(profile) => start(profile),
            Err(reason) => {
                eprintln!("{reason}");
                std::process::exit(2);
            }
        },
        [v] if v == "--listen" => hold(),
        [path] if Path::new(path).is_absolute() => Profile::load(Path::new(path)).and_then(start),
        _ => {
            println!(
                "Usage: nymcode-local [ABSOLUTE_PROFILE.json]\n\nStart a local chat. The first launch asks for your GGUF and Python paths.\nUse a specific private profile to skip setup. See LOCAL.md for requirements."
            );
            if !matches!(args.as_slice(), [v] if v == "--help" || v == "-h") {
                std::process::exit(2);
            }
            return;
        }
    };
    if result.is_err() {
        eprintln!(
            "Cannot start local chat. Check your private profile, trusted paths and model identity."
        );
        std::process::exit(2);
    }
}

#[cfg(test)]
mod checks;
