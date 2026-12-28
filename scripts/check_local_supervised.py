#!/usr/bin/env python3
"""Exercise the supervised Linux launcher without sending any code off the machine."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import select
import sys
import tempfile
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
from check_local_welcome import Chat, footprint, require, session, terminal, watched

CLOCK = time.monotonic_ns
LABEL = b"export const color = 'Grey';\n"
GOAL = b"What value does color have? Cite the declaration.\r"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def position(process, model):
    """Only inspect file positions in the synthetic worker that our broker owns."""
    result = 0
    for entry in (process / "fd").iterdir():
        try:
            if entry.samefile(model):
                info = (process / "fdinfo" / entry.name).read_text()
                result = max(result, int(next(line.split()[1] for line in info.splitlines()
                                              if line.startswith("pos:"))))
        except FileNotFoundError:
            # The sole digest stream closes when the checkpoint observes Ctrl+C.
            if not (process / "fd").is_dir():
                raise
    return result


def interrupt(fd, worker, gguf, percent):
    size = gguf.stat().st_size
    end = CLOCK() + 45 * 10**9
    while True:
        offset = position(worker, gguf)
        if 100 * offset >= percent * size:
            break
        require(CLOCK() < end, "No live digest at the requested offset")
        time.sleep(.006)
    require(offset < size and str(gguf) not in (worker / "maps").read_text(), "Missed the digest")
    start = CLOCK()
    require(os.write(fd, b"\x03") == 1, "Missing interrupt")
    seen = bytearray()
    while not (b"Cancelled" in seen and session.AT_INPUT.search(seen)):
        left = 4 - (CLOCK() - start) / 1e9
        require(left > 0 and select.select([fd], [], [], left)[0], "Missing cancellation")
        data = os.read(fd, 8192)
        require(data and len(seen) + len(data) < 65536, "Unexpected interrupted output")
        seen.extend(data)
    editor = CLOCK()
    while position(worker, gguf):
        require(CLOCK() - start < 4 * 10**9, "Digest stream was left open")
        time.sleep(.01)
    stopped = CLOCK()
    before = footprint(worker)["read_bytes"]
    require(offset <= before < size and str(gguf) not in (worker / "maps").read_text(),
            "Expected one partial load and no mapping")
    return dict(percent=percent, offset=offset, interrupt_us=(editor - start) // 1000,
                stopped_us=(stopped - start) // 1000, partial_rchar=before)


def snapshot(process):
    # A pipe or file can close between directory enumeration and reading
    # fdinfo. Take another complete observation only for that precise race.
    for attempt in range(5):
        try:
            return watched(process)
        except FileNotFoundError as error:
            lost = Path(error.filename) if error.filename else None
            if (attempt == 4 or not lost or not lost.name.isdecimal()
                    or lost.parent != process / "fdinfo" or not lost.parent.is_dir()):
                raise


def child(broker, app):
    end = CLOCK() + 15 * 10**9
    while True:
        children = snapshot(broker) - {app.pid}
        if children:
            pid, = children
            return Path(f"/proc/{pid}")
        require(app.poll() is None and CLOCK() < end, "Missing supervised worker")
        time.sleep(.01)


def exercise(exe, profile, root, gguf, infer, cut, crash):
    supervisor = worker_handle = None
    report = dict(crash=crash, answered=False)
    try:
        with terminal(exe, root, [profile]) as (app, fd, began):
            chat = Chat(fd, app, False)
            require("Local" in chat.prompt(b"", None)[-1], "Missing local route")
            report["prompt_us"] = (CLOCK() - began) // 1000
            controller = Path(f"/proc/{app.pid}")
            require((controller / "exe").samefile(exe.with_name("bh")), "Missing Bolt controller")
            supervisor = session.child_process(app.pid)
            folder = (supervisor / "cwd").resolve(strict=True)
            require(folder.parent == Path("/tmp") and folder.name.startswith("bolt-chat-")
                    and folder.stat().st_mode & 0o777 == 0o700 and snapshot(supervisor) == {app.pid}
                    and (supervisor / "exe").samefile(exe), "Unexpected supervisor")
            session.permission(chat, b"s", "Sandboxed")
            report["idle"] = [footprint(p) for p in (controller, supervisor)]
            require(snapshot(supervisor) == {app.pid}
                    and all(r["read_bytes"] < 8 * 1024**2 for r in report["idle"]), "Premature activation")
            if crash:
                app.kill()
                raise session.AbruptExit
            if cut:
                first = b"Read @./label.ts and tell me its color.\r"
                require(os.write(fd, first) == len(first), "Short first message")
                worker = child(supervisor, app)
                worker_handle = os.pidfd_open(int(worker.name))
                report["cancel"] = interrupt(fd, worker, gguf, cut)
            session.permission(chat, b"r", "Read only")
            if gguf is None or infer:
                goal = GOAL if gguf else b"Where is the label defined?\r"
                began = CLOCK()
                body = session.answer(fd, 300 if gguf else 12, goal)
                report["answer_us"] = (CLOCK() - began) // 1000
                if not cut:
                    worker = child(supervisor, app)
                    worker_handle = os.pidfd_open(int(worker.name))
                require(snapshot(supervisor) == {app.pid, int(worker.name)}
                        and snapshot(worker) == {app.pid, int(supervisor.name)}
                        and (worker / "exe").samefile(sys.executable)
                        and not select.select([worker_handle], [], [], 0)[0], "Worker changed")
                label = b"Grey" if gguf else b"The label is defined in the cited file."
                if label not in body or b"label.ts:1" not in body:
                    # This is a bounded synthetic project, with a verified local model.
                    # Only emit the visible last rows, never terminal control sequences.
                    print(json.dumps(dict(editor=[row[:120] for row in session.lines(body) if row[:1].isascii()][:7],
                                          worker=footprint(worker),
                                          controller=footprint(controller), first=report.get("cancel")),
                                     ensure_ascii=True)[:1500], file=sys.stderr)
                    raise AssertionError("Missing expected value or citation")
                report.update(answered=True, cited=True,
                              active=[footprint(p) for p in (controller, supervisor, worker)])
                if gguf:
                    size = gguf.stat().st_size
                    prior = report.get("cancel", {}).get("partial_rchar", 0)
                    reads = report["active"][-1]["read_bytes"] - prior
                    require(size <= reads < 2 * size and str(gguf) in (worker / "maps").read_text(),
                            "Expected one complete fresh read")
                    report["fresh_rchar"] = reads
            require(os.write(fd, b"\x15/exit\r") == 7, "Short exit")
    except session.AbruptExit:
        require(crash, "Unexpected abort")
    finally:
        try:
            if supervisor:
                session.reap(supervisor)
                require(not folder.exists(), "Retained endpoint")
            if worker_handle is not None:
                require(select.select([worker_handle], [], [], 0)[0], "Interpreter survived")
        finally:
            if worker_handle is not None:
                os.close(worker_handle)
    return report


def check(install, gguf=None, infer=False, cut=None, *, guided=False, reuse_prefix=False):
    require(sys.flags.isolated and ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0, "Use Linux with isolated Python")
    require((gguf or not infer) and (cut is None or (infer and type(cut) is int and 5 <= cut <= 70)),
            "Use --gguf --infer for digest interruptions between 5 and 70 percent")
    require(gguf or not (guided or reuse_prefix), "CPU options require an explicit model")
    exe, controller = install / "bh-local", install / "bh"
    chat = install / "integrations/local/chat.py"
    inputs = [HERE, exe, controller, chat, chat.with_name("peer.py"), *(HERE.with_name(name) for name in
              ("check_local_welcome.py", "check_local_chat.py", "check_chat.py", "check_statusline.py"))]
    pins = {p.name: digest(p) for p in inputs}
    require(all(p.read_bytes() in exe.read_bytes() for p in (chat, chat.with_name("peer.py"))),
            "Stale compiled peer")
    with tempfile.TemporaryDirectory(prefix="bolt-restart-") as tmp:
        root = Path(tmp)
        project = root / "project"
        project.mkdir()
        label = project / "label.ts"
        label.write_bytes(LABEL)
        sibling = root / "other" / "label.ts"
        sibling.parent.mkdir()
        sibling.write_bytes(b"export const color = 'Blue';\n")
        state = {p: p.read_bytes() for p in (label, sibling)}
        args = ["-IB", str(chat), str(controller)]
        if gguf:
            gguf = gguf.resolve(strict=True)
            args.extend(["--gguf", str(gguf), "--sha256", session.MODEL])
            if guided:
                args.append("--guided")
            if reuse_prefix:
                args.append("--reuse-prefix")
        else:
            args.append("--fixture")
        launcher, (profile,) = session.prepare(exe, args, root, project)
        state[Path(profile)] = Path(profile).read_bytes()
        runs = []
        for crash in (True, False):
            runs.append(exercise(launcher, profile, root, gguf, infer, cut, crash))
            require(all(p.read_bytes() == data for p, data in state.items()), "Source or saved profile changed")
    require(pins == {p.name: digest(p) for p in inputs}, "Driver or build changed")
    return dict(schema="bolt.local-restart/1", pins=pins, model=session.MODEL if gguf else None,
                bytes=gguf.stat().st_size if gguf else None, inference=infer, guided=guided,
                reuse_prefix=reuse_prefix, runs=runs, unchanged=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", type=Path, required=True)
    parser.add_argument("--gguf", type=Path)
    parser.add_argument("--infer", action="store_true")
    parser.add_argument("--guided", action="store_true")
    parser.add_argument("--reuse-prefix", action="store_true")
    parser.add_argument("--interrupt-at", type=int, help="Percentage of the model read before Ctrl+C")
    opts = parser.parse_args()
    print(json.dumps(check(opts.install.resolve(strict=True), opts.gguf, opts.infer, opts.interrupt_at,
                           guided=opts.guided, reuse_prefix=opts.reuse_prefix), sort_keys=True))
