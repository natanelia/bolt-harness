#!/usr/bin/env python3
"""Drive first launch and reopen, including a pasted second path, with an operator-selected CPU environment."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import select
import stat
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_local_chat as session
from check_chat import terminal, receive
from check_statusline import Chat, require


def watched(proc):
    """Only our own fixture's pidfds. Does not require CONFIG_CHECKPOINT_RESTORE."""
    return {int(line.split()[1]) for info in (proc / "fdinfo").iterdir()
            for line in info.read_text().splitlines() if line.startswith("Pid:")}


def footprint(proc):
    pss, = [line for line in (proc/"smaps_rollup").read_text().splitlines() if line.startswith("Pss:")]
    reads, = [line for line in (proc/"io").read_text().splitlines() if line.startswith("rchar:")]
    return dict(pss_kib=int(pss.split()[1]), read_bytes=int(reads.split()[1]))


def check(install, gguf, infer=False, *, supervised=False):
    exe = (install / "bh-local").resolve(strict=True)
    weights = gguf.resolve(strict=True)
    result = dict(schema="bolt.local.welcome/1", model=session.MODEL, question=infer)
    if supervised:
        result.update(schema="bolt.local.welcome/2", supervised=True, weights_bytes=weights.stat().st_size)
    with tempfile.TemporaryDirectory(prefix="bolt-welcome-") as temp:
        home = Path(temp)
        project = home / "project"
        project.mkdir()
        label = project / "label.ts"
        original = b"export const color = 'Grey';\n"
        label.write_bytes(original)
        # If the listener drains a buffered second line or tries to locate
        # Python on its PATH, this setup cannot succeed.
        (project / "python").write_bytes(b"")
        profile = home / ".config/bolt-local/coder.json"
        before = None
        for first in (True, False):
            worker = child_fd = None
            start = time.monotonic_ns()
            closing = None
            try:
                with terminal(exe, home, []) as (proc, fd, _):
                    if first:
                        require(b"Bolt Local" in receive(fd, b"GGUF file"), "Missing welcome")
                        content = os.fsencode(weights) + b"\n/no-buffered-path\n"
                        require(os.write(fd, content) == len(content), "Short model submission")
                        require(b"0.3.19" in receive(fd, b"Python executable"), "Missing runtime disclosure")
                        time.sleep(.12)
                        require(proc.poll() is None and not profile.exists(), "Unprompted setup")
                        name = os.fsencode(sys.executable) + b"\n"
                        require(os.write(fd, name) == len(name), "Short interpreter submission")
                    # Startup can include the initial digest check, then a
                    # controller prompt in the same terminal read.
                    end = time.monotonic() + (45 if first else 8)
                    output = bytearray()
                    while session.START not in output or not session.AT_INPUT.search(output):
                        left = end - time.monotonic()
                        require(left > 0 and select.select([fd], [], [], left)[0], "Missing local prompt")
                        chunk = os.read(fd, 8192)
                        require(chunk and len(output) + len(chunk) < 32768, "Unexpected terminal output")
                        output.extend(chunk)
                    require((b"Saved for next time" in output) is first and b"Local" in output,
                            "Wrong launch path")
                    require(Path(f"/proc/{proc.pid}/exe").samefile(install / "bh"), "Wrong executable")
                    chat = Chat(fd, proc, False)
                    worker = session.child_process(proc.pid)
                    temporary = (worker / "cwd").resolve(strict=True)
                    require((worker / "exe").samefile(exe), "Unexpected early interpreter")
                    controller = Path(f"/proc/{proc.pid}")
                    if supervised:
                        require(watched(worker) == {proc.pid}, "Unexpected process before first request")
                        if not first:
                            result.update(reopen_us=(time.monotonic_ns()-start)//1000,
                                          idle=[footprint(p) for p in (controller, worker)])
                            require(all(p["read_bytes"] < 8*1024**2 for p in result["idle"]), "Read the model on reopen")
                    contents = profile.read_bytes()
                    opts = json.loads(contents)
                    require(stat.S_IMODE(profile.stat().st_mode) == 0o600
                            and stat.S_IMODE(profile.parent.stat().st_mode) == 0o700
                            and opts["model"] == session.MODEL and opts["python"] == sys.executable
                            and opts["bridge"] == str(install / "integrations/local/chat.py")
                            and opts["gguf"] == str(weights) and opts["bolt"] == str(install / "bh")
                            and not opts["fixture"] and "key" not in opts, "Unexpected saved selection")
                    identity = (contents, profile.stat().st_ino, profile.stat().st_mtime_ns)
                    if first:
                        before = identity
                        result.update(profile_saved=True, discarded_second_line=True)
                    else:
                        require(identity == before, "Rewrote the profile")
                        result.update(immediate_reopen=True, profile_unchanged=True)
                        session.permission(chat, b"s", "Sandboxed")
                        session.permission(chat, b"r", "Read only")
                        require((worker / "exe").samefile(exe), "Permission change started Python")
                        result["inactive_until_request"] = True
                        if infer:
                            start = time.monotonic_ns()
                            content = session.answer(fd, 300, b"What value does color have? Cite the declaration.\r")
                            if supervised:
                                result["answer_us"] = (time.monotonic_ns()-start)//1000
                                child, = watched(worker) - {proc.pid}
                                peer = Path("/proc")/str(child)
                                child_fd = os.pidfd_open(int(peer.name))
                                require((worker/"exe").samefile(exe)
                                        and watched(worker) == {proc.pid, child}
                                        and watched(peer) == {proc.pid, int(worker.name)}
                                        and f"PPid:\t{worker.name}" in (peer/"status").read_text().splitlines(),
                                        "Expected a single supervised worker")
                                result["active"] = [footprint(p) for p in (controller, worker, peer)]
                                size = result["weights_bytes"]
                                require(size <= result["active"][2]["read_bytes"] < 2*size,
                                        "Unexpected read volume on the selected GGUF")
                            else:
                                peer = worker
                            require((peer / "exe").samefile(sys.executable), "No activation")
                            require(str(weights) in (peer / "maps").read_text(), "No mapping")
                            result.update(cited=b"label.ts:1" in content, expected_value=b"Grey" in content)
                    closing = time.monotonic_ns()
                    require(os.write(fd, b"\x15/exit\r") == 7, "Short exit")
            finally:
                try:
                    if worker and supervised:
                        with os.fdopen(os.pidfd_open(int(worker.name)), "rb") as handle:
                            require(select.select([handle], [], [], 8)[0], "Supervisor survived controller exit")
                        _, raw = os.waitpid(int(worker.name), 0)
                        if closing is not None:
                            result["setup_close_us" if first else "close_us"] = (time.monotonic_ns()-closing)//1000
                        if raw:
                            failure = dict(result, status=os.waitstatus_to_exitcode(raw), removed=not temporary.exists(),
                                           setup=first)
                            print(json.dumps(failure, sort_keys=True), file=sys.stderr)
                        require(raw == 0, "Supervisor exited uncleanly")
                    elif worker:
                        session.reap(worker)
                    if worker:
                        require(not temporary.exists(), "Temporary connection retained")
                    if child_fd is not None:
                        require(select.select([child_fd], [], [], 0)[0], "Interpreter survived supervisor exit")
                        result["interpreter_stopped"] = True
                finally:
                    if child_fd is not None:
                        os.close(child_fd)
            require(label.read_bytes() == original, "Modified source")
        require((profile.read_bytes(), profile.stat().st_ino, profile.stat().st_mtime_ns) == before, "Changed profile")
        result.update(source_unchanged=True, clean_exits=2)
    return result


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--install", type=Path, required=True)
    args.add_argument("--gguf", type=Path, required=True)
    args.add_argument("--infer", action="store_true")
    args.add_argument("--supervised", action="store_true", help="Require the 0.3 launcher and account for its child")
    options = args.parse_args()
    require(sys.flags.isolated and ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0, "Use Linux with python3 -IB")
    print(json.dumps(check(options.install.resolve(strict=True), options.gguf, options.infer,
                           supervised=options.supervised), sort_keys=True))
