#!/usr/bin/env python3
"""Open NymCode with one local CPU model. The private peer leaves when chat closes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import select
import socket
import stat
import struct
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
MIB = 1024 * 1024


def regular(path):
    if not path.is_absolute() or not path.exists() or not stat.S_ISREG(path.lstat().st_mode):
        raise SystemExit("Give absolute paths to trusted regular files. Links are unsupported.")
    return path


def identity(fd):
    # Positional reads keep the descriptor usable by the model loader.
    before = os.fstat(fd)
    digest = hashlib.sha256()
    offset = 0
    view = memoryview(bytearray(128 * 1024))
    while used := os.preadv(fd, [view], offset):
        digest.update(view[:used])
        offset += used
    now = os.fstat(fd)
    if (not stat.S_ISREG(before.st_mode) or before.st_size != offset or offset < 4
            or (before.st_mtime_ns, before.st_ctime_ns) != (now.st_mtime_ns, now.st_ctime_ns)):
        raise ValueError("The model changed while reading")
    return digest.hexdigest()


# Stable alpha.10 project-chat offers. A new tool or protocol needs review.
# Only a presentation change. Rust still checks every operation independently.
CHAT_GRAMMARS = frozenset((
    "d27b4c79f10ffd51578ce5131f69412e55379fba1258d88c73fad48506eb3c81",
    "3753cc12c43916bf51fbe266c78b462435cfc5c88762161b22bf212ed40ff056",
))


def permitted(peer, request, guided=False):
    """Hide unavailable local commands. Preserve the prompt, goal and wire cache key exactly."""
    try:
        prompt = request["prompt"]
        if not prompt.endswith("\n") or len(prompt.encode()) > 65536:
            return request
        state = peer.strict_object(prompt[:-1].rsplit("\n", 1)[-1])
        rights = state["permissions"]
        if ("addons" in state or type(rights) is not dict or not all(type(v) is bool for v in rights.values())
                or type(state["files"]) is not list or type(state["recent"]) is not list):
            return request
        sandbox = rights.get("sandboxed") is True
        writable = rights.get("private_edits") is True
        expected = dict(live=sandbox, project_edits=False, host_commands=False)
        if sandbox:
            expected.update(sandboxed=True, private_edits=writable)
        if rights != expected or state["mode"] != ("chat" if writable else "ask"):
            return request
        original = request["response_schema"]
        raw = json.dumps(original, ensure_ascii=False, separators=(",", ":"), allow_nan=False, sort_keys=True)
        if hashlib.sha256(raw.encode()).hexdigest() not in CHAT_GRAMMARS:
            return request
        ordered = peer.operation_first(original)
        if not sandbox and not guided:
            # Use only span IDs and field names as constraints. Never
            # interpolate file contents, goals or answers into the grammar.
            ordered = peer.guide_actions(prompt, ordered)
        action = ordered["properties"]["action"]
        keep = []
        for branch in action["anyOf"]:
            fields = branch["properties"]
            op, = fields["op"]["enum"]
            if op in ("finish", "discover"):
                keep.append(branch)
            elif op == "inspect" and (not sandbox or "path" in fields):
                keep.append(branch)
            elif sandbox and writable:
                if (op == "change" and "finish" not in fields and state["remaining_edits"] != 0
                        and any(f.get("opened") is True and f.get("editable") is True for f in state["files"])):
                    keep.append(branch)
                if (op == "run" and fields["name"]["enum"] == ["sandbox"]
                        and any(f.get("opened") is True for f in state["files"])):
                    keep.append(branch)
        if not any("path" in branch["properties"] for branch in keep):
            return request
        action["anyOf"] = keep  # operation_first created a private action object
        return dict(request, response_schema=ordered)
    except (AttributeError, KeyError, IndexError, RecursionError, TypeError, ValueError):
        return request


def at_decoder(peer, decision, reuse_prefix, guided=False):
    """Filter after the prefix session compares the original schema and account."""
    call = decision.decide if reuse_prefix else decision

    def evaluate(request, checkpoint):
        return call(permitted(peer, request, guided), checkpoint)

    if reuse_prefix:
        decision.decide = evaluate
        return decision
    return evaluate


class ActivationStopped(EOFError):
    """An authenticated request ended before the model could serve it."""


class LazyModel:
    """Use the installed reference peer, including its memory, cancellation and prefix checks."""
    def __init__(self, peer, fd, expected, options):
        self.peer = peer
        self.fd = fd
        self.expected = expected
        self.options = options
        self.backend = None
        self.failed = False

    def load(self, checkpoint):
        checkpoint()
        if self.failed:
            raise ValueError
        if self.backend is None:
            self.failed = True
            # The operator selects this trusted GGUF. Keep its original open
            # descriptor through the mmap, even if the name is replaced.
            name = Path(f"/proc/self/fd/{self.fd}")
            options = self.options

            def connected():
                try:
                    checkpoint()
                except EOFError:
                    raise ActivationStopped from None

            try:
                import llama_cpp
                if (llama_cpp.__version__ != "0.3.19"
                        or getattr(llama_cpp, "llama_supports_gpu_offload", lambda: True)()):
                    raise ValueError
                actual, decision = self.peer.llama_backend(
                    name, options.threads, op_first=options.guided, guide=options.guided,
                    interrupt_eval=True, reuse_prefix=options.reuse_prefix,
                    local_pin=(self.fd, self.expected, connected))
                if (actual != self.expected
                        or isinstance(decision, self.peer.PrefixSession) != options.reuse_prefix):
                    raise ValueError
            except ActivationStopped:
                # A disconnected client did not ask us to infer again. A new,
                # authenticated frame can start over from the full digest.
                # Never cache partial state or retry any other load failure.
                self.failed = False
                raise
            except (Exception, SystemExit):
                # No retries, native diagnostics, input text or fallback route.
                raise ValueError from None
            self.backend = at_decoder(self.peer, decision, options.reuse_prefix, options.guided)
            self.failed = False
        checkpoint()
        return self.backend

    def __call__(self, request, checkpoint):
        return self.load(checkpoint)(request, checkpoint)

    def cached(self):
        holder = self

        class Pending(self.peer.PrefixSession):
            # peer.handle uses this type to enforce the cached wire shape.
            # Only a fully initialized PrefixSession sees inference or KV state.
            def __init__(self):
                pass

            @property
            def expiry(self):
                # The first authenticated frame arrives before there is
                # a cache. Later partial frames still obey its true TTL.
                return holder.backend.expiry if holder.backend is not None else None

            def infer(self, request, checkpoint, pid, profile, key):
                return holder.load(checkpoint).infer(request, checkpoint, pid, profile, key)

            def remaining(self):
                return holder.backend.remaining() if holder.backend is not None else None

            def retain(self):
                holder.backend.retain()

            def clear(self):
                if holder.backend is not None:
                    holder.backend.clear()

        return Pending()


def private(folder):
    meta = folder.lstat()
    if (folder.parent != Path("/tmp") or not re.fullmatch("nymcode-chat-[A-Za-z0-9_]{8}", folder.name)
            or not stat.S_ISDIR(meta.st_mode) or stat.S_IMODE(meta.st_mode) != 0o700
            or meta.st_uid != os.geteuid()):
        raise ValueError
    return meta.st_dev, meta.st_ino


def cleanup(folder, original):
    # Never recurse or touch the working directory if startup fails.
    try:
        if private(folder) != original:
            return
        for name in ("peer.sock", "profile.json"):
            (folder / name).unlink(missing_ok=True)
        folder.rmdir()
    except FileNotFoundError:
        pass


def worker(pidfd, fd, listening=None, first=None):
    """This process has no controlling terminal, project cwd or user environment."""
    import resource
    from types import SimpleNamespace

    here = Path.cwd()
    original = private(here)
    supervisor = None
    owned = listening is None
    if owned and any(here.iterdir()):
        raise ValueError
    if not owned:
        if (listening < 3 or pidfd < 3 or first < 3 or len({pidfd, fd, listening, first}) != 4
                or {p.name for p in here.iterdir()} != {"peer.sock", "profile.json"}):
            raise ValueError
        server = socket.socket(fileno=listening)
        if (server.family != socket.AF_UNIX or not server.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
                or server.getsockname() != str(here / "peer.sock")):
            raise ValueError
        # A native worker has already created this exact private endpoint.
        for number in (listening, pidfd, fd, first):
            if number >= 0:
                os.set_inheritable(number, False)
    try:
        # One bounded launcher frame on a private pipe, never a command argument.
        raw = sys.stdin.buffer.read(4097)
        if len(raw) > 4096:
            return 1
        cfg = SimpleNamespace(**json.loads(raw))
        key = bytes.fromhex(cfg.key)
        del raw, cfg.key
        if len(key) != 32:
            return 1
        if owned:
            if os.getppid() != cfg.pid:
                return 1
        else:
            # The listener now supervises us. Only the original controller
            # may connect. Check its inherited pidfd, parent and every socket.
            if cfg.supervisor == cfg.pid or os.getppid() != cfg.supervisor:
                return 1
            supervisor = os.pidfd_open(cfg.supervisor)
            info = Path(f"/proc/self/fdinfo/{pidfd}").read_text(encoding="ascii")
            if os.getppid() != cfg.supervisor or not any(
                    row.split() == ["Pid:", str(cfg.pid)] for row in info.splitlines()):
                return 1
        sys.path.insert(0, str(HERE))
        import peer
        cap = cfg.memory_mib * MIB
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
        os.environ.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS=str(cfg.threads))
        if fd < 0:
            model, decide = peer.FIXTURE, peer.decide_fixture
        else:
            model = cfg.model
            pending = LazyModel(peer, fd, model, cfg)
            decide = pending.cached() if cfg.reuse_prefix else pending
        path = here / "peer.sock"
        profile = dict(schema="bolt.local/1", socket=str(path),
                       memory_mib=cfg.memory_mib, model_sha256=model)
        if cfg.reuse_prefix:
            profile["reuse_prefix"] = True
        os.umask(0o077)
        if listening is None:
            server = socket.socket(socket.AF_UNIX)
        with server:
            if listening is None:
                server.bind(str(path))
                server.listen(1)
                with (here / "profile.json").open("x", encoding="ascii") as target:
                    json.dump(profile, target)
            elif peer.strict_object((here / "profile.json").read_text(encoding="ascii")) != profile:
                raise ValueError
            events = select.poll()
            events.register(server, select.POLLIN)
            events.register(pidfd, select.POLLIN)
            if supervisor is not None:
                events.register(supervisor, select.POLLIN)
            if listening is None:
                os.write(1, b"R")
            # Never route model diagnostics to the user's terminal.
            os.dup2(2, 1)
            while True:
                wait = decide.remaining() if cfg.reuse_prefix else None
                timeout = None if wait is None else int(wait * 1000) + 1
                if first is not None:
                    connection, first = socket.socket(fileno=first), None
                else:
                    ready = dict(events.poll(timeout))
                    if pidfd in ready or supervisor in ready:
                        return 0
                    if server.fileno() not in ready:
                        continue
                    connection = server.accept()[0]
                with connection as conn:
                    if supervisor is not None and any(
                            number in (pidfd, supervisor) for number, _ in events.poll(0)):
                        return 0
                    pid, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                    if pid != cfg.pid or uid != os.geteuid():
                        continue
                    try:
                        peer.handle(conn, profile, key, decide)
                    except (EOFError, OSError, ValueError, TypeError, KeyError, IndexError, RuntimeError):
                        # The controller reports failure. Never echo request bodies.
                        pass
    finally:
        if supervisor is not None:
            os.close(supervisor)
        if owned:
            cleanup(here, original)


def save_profile(args, binary, fd, model):
    """Export explicit trusted paths and a full model identity. No grants or keys."""
    path = args.save_profile
    parent = path.parent
    if (not path.is_absolute() or parent.resolve(strict=True) != parent or parent.is_relative_to(Path.cwd())
            or not path.name.endswith(".json")):
        raise SystemExit("Select a new absolute .json file in a private folder outside the project.")
    directory = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        meta = os.fstat(directory)
        if stat.S_IMODE(meta.st_mode) != 0o700 or meta.st_uid != os.geteuid():
            raise SystemExit("Use a private folder you own with permissions 0700.")
        stamp = None
        if fd >= 0:
            info = os.fstat(fd)
            stamp = [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]
        config = dict(schema="bolt.local.launch/1", fixture=args.fixture, python=sys.executable, bridge=str(HERE / "chat.py"),
                      nymcode=str(binary), gguf=str(args.gguf) if fd >= 0 else None, metadata=stamp, model=model,
                      memory_mib=args.memory_mib, threads=args.threads, guided=args.guided,
                      reuse_prefix=args.reuse_prefix)
        body = (json.dumps(config, sort_keys=True, separators=(",", ":")) + "\n").encode()
        if len(body) > 8192:
            raise SystemExit("The profile exceeds the path limit.")
        flags = os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_WRONLY
        try:
            destination = os.open(path.name, flags, 0o600, dir_fd=directory)
        except FileExistsError:
            raise SystemExit("That profile already exists. Choose a new file.") from None
        with os.fdopen(destination, "wb") as out:
            if out.write(body) != len(body):
                raise OSError("Short profile write")
            out.flush()
            os.fsync(out.fileno())
        os.fsync(directory)
        print("Saved the local launcher profile. No project permission or key was stored.")
    finally:
        os.close(directory)


def launch(args):
    binary = regular(args.nymcode).resolve(strict=True)
    if not os.access(binary, os.X_OK):
        raise SystemExit("The selected NymCode application is not executable.")
    model = None
    fd = -1
    if not args.fixture:
        fd = os.open(regular(args.gguf), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or os.pread(fd, 4, 0) != b"GGUF":
            raise SystemExit("Choose a trusted local GGUF model file.")
        if info.st_size > args.memory_mib * MIB:
            raise SystemExit("Increase --memory-mib to cover the model and its runtime.")
        model = identity(fd)
        # Check an explicitly supplied pin before giving the controller a
        # profile. A bad pin must not receive a task or an approval.
        if args.sha256 and model != args.sha256:
            raise SystemExit("The model does not match --sha256. Nothing was started.")
        from importlib.metadata import PackageNotFoundError, version
        try:
            available = version("llama-cpp-python") == "0.3.19"
        except PackageNotFoundError:
            available = False
        if not available:
            raise SystemExit("Use a Python environment with the CPU build of llama-cpp-python 0.3.19.")
    if args.save_profile:
        save_profile(args, binary, fd, model)
        return
    # The PID, terminal and exit status will pass unchanged to NymCode. The worker
    # watches this exact process, including SIGKILL, with no polling interval.
    lifetime = os.pidfd_open(os.getpid())
    folder = Path(tempfile.mkdtemp(prefix="nymcode-chat-", dir="/tmp"))
    original = private(folder)
    proc = None
    try:
        here = Path.cwd()
        if folder.is_relative_to(here):
            raise SystemExit("Start NymCode inside a project outside the private peer folder.")
        secret = secrets.token_hex(32)
        config = dict(pid=os.getpid(), model=model, key=secret, threads=args.threads,
                      memory_mib=args.memory_mib, guided=args.guided, reuse_prefix=args.reuse_prefix)
        proc = subprocess.Popen(
            [sys.executable, "-IB", str(HERE / "chat.py"), "_peer", str(lifetime), str(fd)],
            pass_fds=(lifetime,) if fd < 0 else (lifetime, fd),
            cwd=folder, env=dict(PATH=os.defpath, HOME=str(folder), LANG="C.UTF-8"),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            start_new_session=True)
        with proc.stdin as pipe:
            pipe.write(json.dumps(config).encode("ascii"))
        with proc.stdout as pipe:
            if not select.select([pipe], [], [], 10)[0] or pipe.read(1) != b"R":
                raise ValueError
        command = [str(binary), "chat", "--provider", "local", "--local-profile",
                   str(folder / "profile.json"), "--memory-mib", str(args.memory_mib + 1024)]
        if args.guided:
            command.extend(["--help-level", "guided"])
        os.execve(binary, command, dict(os.environ, NYMCODE_LOCAL_SECRET=secret))
    finally:
        # exec succeeded => only the worker handles cleanup. This path is for
        # an interrupt, failed handshake or failed exec during setup.
        if proc is not None:
            proc.kill()
            proc.wait()
        cleanup(folder, original)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("nymcode", type=Path, help="Absolute path to a trusted nymcode executable")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--gguf", type=Path, help="Absolute path to a trusted, installed CPU GGUF")
    source.add_argument("--fixture", action="store_true", help="Scripted label exercise, no inference")
    parser.add_argument("--save-profile", type=Path, help="Prepare one new private JSON file for nymcode-local and exit")
    parser.add_argument("--sha256", help="Require this trusted model digest")
    parser.add_argument("--threads", type=int, default=2, help="CPU threads (1–16)")
    parser.add_argument("--memory-mib", type=int, default=None, help="Peer address space (default 4096 MiB)")
    parser.add_argument("--reuse-prefix", action="store_true", help="Retain one short-lived local KV prefix")
    parser.add_argument("--guided", action="store_true", help="Try guided chat and grammar for a small model")
    args = parser.parse_args()
    if not sys.platform.startswith("linux") or not hasattr(os, "pidfd_open"):
        parser.error("Use Linux with pidfd support.")
    if args.fixture and (args.sha256 or args.guided or args.reuse_prefix):
        parser.error("The fixture cannot use model options.")
    if args.sha256 is not None and not re.fullmatch("[a-f0-9]{64}", args.sha256):
        parser.error("Expected a lowercase SHA-256 digest.")
    if args.memory_mib is None:
        args.memory_mib = 128 if args.fixture else 4096
    if not 64 <= args.memory_mib <= 1047552 or not 1 <= args.threads <= 16:
        parser.error("Check the peer memory and thread limits.")
    launch(args)


if __name__ == "__main__":
    if not sys.flags.isolated or sys.version_info < (3, 11):
        raise SystemExit("Use python3 -IB with Python 3.11 or later.")
    try:
        if len(sys.argv) == 6 and sys.argv[1] == "_activated":
            raise SystemExit(worker(*map(int, sys.argv[2:])))
        if len(sys.argv) == 4 and sys.argv[1] == "_peer":
            raise SystemExit(worker(int(sys.argv[2]), int(sys.argv[3])))
        main()
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    except Exception:
        raise SystemExit("Cannot start local chat. Check the trusted paths, digest, memory and CPU "
                         "llama-cpp-python 0.3.19. No request sent.") from None
