"""Bounded Linux PTY and process lifecycle checks. Only use synthetic fixture profiles."""
from contextlib import ExitStack
import ctypes
import json
import os
from pathlib import Path
import select
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time

from materialize import DRIVERS, LOCAL, ROOT, original

if not sys.flags.isolated or not __debug__:
    raise RuntimeError("Run with python3 -ISB and assertions enabled")
for driver in DRIVERS:
    if (ROOT / driver).read_bytes() != original(driver):
        raise RuntimeError(f"Review changed terminal driver {driver}")
sys.path.insert(0, str(ROOT / "scripts"))
import check_local_chat as live

GOAL = b"Where is the label defined?\r"
ANSWER = b"The label is defined in the cited file."
LABEL = b"export const color = 'Grey';\n"
START_FAILURES = {"missing", "bridge-changed", "exit-zero", "exit-error"}
MUTATIONS = {"changed", "replaced", "redirected", "extra", "renamed"}
FRAMES = ("no-socket", "short", "oversize", "wrong-owner", "wrong-directory", "exec-failed")
CASES = (
    "idle", "idle-kill", "clean", "terminal-kill", "worker-kill", "worker-stopped",
    *sorted(START_FAILURES), *sorted(MUTATIONS), "supervisor-kill",
)


def init():
    # Be the nearest reaper when the terminal exits first. No unrelated
    # processes in this standalone test driver, no process table scans.
    assert ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0


def no_children():
    try:
        os.waitpid(-1, os.WNOHANG)
    except ChildProcessError:
        return
    raise AssertionError("A live or unreaped child remains")


def pidref(proc, stack):
    fd = os.pidfd_open(int(proc.name))
    stack.callback(os.close, fd)
    return fd


def exited(fd):
    assert select.select([fd], [], [], 3)[0], "Process survived its deadline"


def pids(proc):
    """Read only this fixture process's own open pidfds."""
    return {int(line.split()[1]) for info in (proc / "fdinfo").iterdir()
            for line in info.read_text().splitlines() if line.startswith("Pid:")}


def number(proc, name, key):
    line, = (s for s in (proc / name).read_text().splitlines() if s.startswith(key + ":"))
    return int(line.split()[1])


def pss(proc):
    return number(proc, "smaps_rollup", "Pss")


def runtime(proc):
    return int((proc / "schedstat").read_text().split()[0])


def elapsed(start):
    return (time.monotonic_ns() - start) // 1000


def identity(path):
    info = path.lstat()
    return info.st_dev, info.st_ino, info.st_mode, info.st_ctime_ns, info.st_size


def disturb(folder, case, home):
    profile, endpoint = folder / "profile.json", folder / "peer.sock"
    foreign = {}
    if case == "changed":
        profile.write_bytes(b"other data")
        foreign[profile] = identity(profile)
    elif case == "replaced":
        saved = profile.read_bytes()
        profile.unlink()
        profile.write_bytes(saved)
        profile.chmod(0o600)
        foreign[profile] = identity(profile)
    elif case == "redirected":
        target = home / "innocent"
        target.write_bytes(b"preserve this")
        endpoint.unlink()
        endpoint.symlink_to(target)
        foreign = {path: identity(path) for path in (target, endpoint)}
    elif case == "extra":
        extra = folder / "user-file"
        extra.write_bytes(b"preserve this")
        foreign[extra] = identity(extra)
    elif case == "renamed":
        folder.rename(home / "moved")
        folder.mkdir(mode=0o700)
        # The new directory is deliberately empty. Its *name* is insufficient.
        foreign[folder] = identity(folder)
    return foreign


def check_cleanup(folder, case, home, foreign, before, original, control):
    # Only these two intentional negative controls can leave the original files.
    if (case == "exit-error" and control) or case == "supervisor-kill":
        foreign = before
    if case == "renamed":
        moved = home / "moved"
        assert identity(moved)[:2] == original
        moved.rmdir()  # the two owned nodes must have been removed there
    elif not foreign:
        assert not folder.exists(), "Leftover private endpoint"
        return
    else:
        assert identity(folder)[:2] == original
    for path, expected in foreign.items():
        assert identity(path) == expected, "Altered a replacement"
        if path != folder:
            path.unlink()  # only known fixture-owned objects with matching identity
    folder.rmdir()


def read_answer(fd, failed):
    start = time.monotonic_ns()
    response = live.answer(fd, 7, GOAL)
    duration = elapsed(start)
    if failed:
        assert b"No fallback" in response and ANSWER not in response
    else:
        assert ANSWER in response and b"label.ts:1" in response
    return duration


def profile_for(home, bundle, controller, case, direct):
    project = home / "project"
    project.mkdir()
    label = project / "label.ts"
    label.write_bytes(LABEL)
    command = ["-IB", str(bundle / LOCAL / "chat.py"), str(controller), "--fixture"]
    if direct:
        return Path(sys.executable), command
    exe, args = live.prepare(bundle / "bh-local", command, home, project)
    path = Path(args[0])
    data = json.loads(path.read_bytes())
    if case in START_FAILURES:
        if case == "bridge-changed":
            bridge = home / "bridge.py"
            bridge.write_text("raise SystemExit(92)\n")
            data["bridge"] = str(bridge)
        else:
            data["python"] = {"exit-zero": "/usr/bin/true", "exit-error": "/usr/bin/false",
                              "missing": str(home / "absent")}[case]
        path.write_text(json.dumps(data))
    return exe, args


def run(bundle, controller, case, *, control=False, direct=False):
    """Measure one fresh process. Keep PTY framing and inspector I/O outside answer timers."""
    assert case in CASES
    supervised = not (control or direct)
    with tempfile.TemporaryDirectory(prefix="bh-watch-", dir="/tmp") as temp, ExitStack() as stack:
        home = Path(temp)
        exe, args = profile_for(home, bundle, controller, case, direct)
        stats, foreign = {}, {}
        worker = child_fd = None
        try:
            with live.terminal(exe, home, args) as (proc, fd, start):
                chat = live.Chat(fd, proc, False)
                assert "Local" in chat.prompt(b"", None)[-1]
                stats["prompt_us"] = elapsed(start)
                owner = Path("/proc") / str(proc.pid)
                assert (owner / "exe").samefile(controller)
                # An unexpected same-user client must receive EOF before auth.
                broker = live.child_process(proc.pid)
                broker_fd = pidref(broker, stack)
                assert (broker / "exe").samefile(exe)
                assert number(broker, "status", "PPid") == proc.pid
                assert pids(broker) == {proc.pid}
                folder = (broker / "cwd").resolve(strict=True)
                assert folder.parent == Path("/tmp") and folder.name.startswith("bolt-chat-")
                assert folder.stat().st_mode & 0o777 == 0o700
                original = identity(folder)[:2]
                before = {path: identity(path) for path in (folder / "profile.json", folder / "peer.sock")}
                stats["idle_pss_kib"] = pss(owner) + pss(broker)
                if case.startswith("idle"):
                    live.permission(chat, b"s", "Sandboxed")
                live.permission(chat, b"r", "Read only")
                assert (broker / "exe").samefile(exe) and pids(broker) == {proc.pid}
                assert b"libllama" not in (broker / "maps").read_bytes()
                if not case.startswith("idle"):
                    stats["first_us"] = read_answer(fd, case in START_FAILURES)
                if case in START_FAILURES:
                    exited(broker_fd)
                    assert proc.poll() is None
                elif not case.startswith("idle"):
                    if supervised:
                        assert (broker / "exe").samefile(exe)
                        child, = pids(broker) - {proc.pid}
                        worker = Path("/proc") / str(child)
                        child_fd = pidref(worker, stack)
                        assert number(worker, "status", "PPid") == int(broker.name)
                        assert pids(worker) == {proc.pid, int(broker.name)}
                        # No endpoint pins in Python, no active connections left in Rust.
                        assert not ({str(p) for p in before} & {os.readlink(p) for p in (worker / "fd").iterdir()})
                        assert not any(os.readlink(p).startswith("socket:") for p in (broker / "fd").iterdir()
                                       if int(p.name) > 2)
                    else:
                        worker = broker
                    assert (worker / "exe").samefile(sys.executable)
                    assert b"libllama" not in (worker / "maps").read_bytes()
                    assert b"BOLT_LOCAL_SECRET" not in (worker / "environ").read_bytes()
                    # Probe the new accept loop after activation as well as the listener.
                    assert live.child_process(proc.pid) == broker
                    stats["parent_pss_kib"] = pss(broker) if supervised else 0
                    stats["parent_fds"] = len(list((broker / "fd").iterdir())) if supervised else 0
                    stats["active_pss_kib"] = pss(owner) + pss(worker) + stats["parent_pss_kib"]
                    if case == "clean":
                        cpu = runtime(broker)
                        stats["repeat_us"] = read_answer(fd, False)
                        stats["parent_cpu_ns"] = runtime(broker) - cpu if supervised else 0
                        if supervised:
                            assert pids(broker) == {proc.pid, int(worker.name)}
                    elif case == "worker-stopped":
                        signal.pidfd_send_signal(child_fd, signal.SIGSTOP)
                        until = time.monotonic() + 1
                        while "State:\tT" not in (worker / "status").read_text():
                            assert time.monotonic() < until
                            time.sleep(.001)
                    elif case in ("worker-kill", "supervisor-kill"):
                        victim = child_fd if case == "worker-kill" else broker_fd
                        signal.pidfd_send_signal(victim, signal.SIGKILL)
                        exited(child_fd)
                        exited(broker_fd)
                        assert proc.poll() is None
                        if case == "worker-kill":
                            assert not folder.exists(), "Cleanup waited for terminal exit"
                    elif case in MUTATIONS:
                        foreign = disturb(folder, case, home)
                closing = time.monotonic_ns()
                if case in ("idle-kill", "terminal-kill", "worker-stopped"):
                    proc.kill()
                    assert proc.wait(timeout=3) == -signal.SIGKILL
                    raise live.AbruptExit
                assert os.write(fd, b"\x15/exit\r") == 7
        except live.AbruptExit:
            pass
        exited(broker_fd)
        pid, status = os.waitpid(int(broker.name), 0)
        if child_fd is not None:
            exited(child_fd)
            if case == "supervisor-kill":
                assert os.waitpid(int(worker.name), 0)[1] == 0
        stats["close_us"] = elapsed(closing)
        no_children()
        problem = case in START_FAILURES | MUTATIONS | {"worker-kill", "worker-stopped"}
        expected = -signal.SIGKILL if case == "supervisor-kill" else 2 if problem and supervised else 0
        check_cleanup(folder, case, home, foreign, before, original, control)
        assert pid == int(broker.name) and os.waitstatus_to_exitcode(status) == (
            1 if control and case == "exit-error" else expected), (case, status)
        assert (home / "project/label.ts").read_bytes() == LABEL
        return stats


def aborted(bundle, controller):
    # Exercise the abort byte sent after a failed controller exec. Create and
    # track the directory ourselves so a failed launch requires no /tmp scan.
    with tempfile.TemporaryDirectory(prefix="bh-abort-", dir="/tmp") as temp:
        exe, args = profile_for(Path(temp), bundle, controller, "idle", False)
        profile = json.loads(Path(args[0]).read_bytes())
        for case in FRAMES:
            folder = Path(tempfile.mkdtemp(prefix="bolt-chat-", dir="/tmp"))
            before = identity(folder)
            if case == "no-socket":
                result = subprocess.run([exe, "--listen"], cwd=folder, stdin=subprocess.DEVNULL,
                                        env={}, capture_output=True, timeout=3)
                assert result.returncode == 2 and identity(folder) == before
                folder.rmdir()
                continue
            with ExitStack() as stack:
                link, worker = socket.socketpair()
                stack.enter_context(link)
                stack.enter_context(worker)
                link.settimeout(3)
                with subprocess.Popen([exe, "--listen"], cwd=folder, stdin=worker, env={},
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as child:
                    try:
                        worker.close()
                        owner = os.getppid() if case == "wrong-owner" else os.getpid()
                        directory = [before[0], before[1] + int(case == "wrong-directory")]
                        body = json.dumps(dict(profile=profile, pid=owner, directory=directory,
                                               key=os.urandom(32).hex())).encode()
                        frame = struct.pack(">I", len(body)) + body
                        if case == "oversize":
                            frame = struct.pack(">I", 16385)
                        elif case == "short":
                            frame = frame[:-1]
                        link.sendall(frame)
                        if case == "exec-failed":
                            assert link.recv(1) == b"R"
                            assert (folder / "profile.json").is_file() and (folder / "peer.sock").is_socket()
                            link.sendall(b"X")
                        link.shutdown(socket.SHUT_WR)
                        assert child.wait(timeout=3) == 2
                    finally:
                        if child.poll() is None:
                            child.kill()
            if case == "exec-failed":
                assert not folder.exists()
            else:
                # These directories were never claimed by a valid listener.
                assert identity(folder) == before
                folder.rmdir()
    no_children()
