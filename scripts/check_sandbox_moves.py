#!/usr/bin/env python3
"""Linux witness for a value moving between two files during a repeated search."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import select
import signal
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
from check_sandbox_walks import CLOSE, EVENT, OPEN
import check_sandbox as case
from check_sandbox import START, authorize, lines, records, require, terminal

WORD = "NEEDLE_43"
BEFORE = b"VALUE = 'INITIAL41'\n"
AFTER = b"VALUE = 'INITIAL07'\n"
HIT = f"VALUE = '{WORD}'\n".encode()


def write(path, value, clock):
    path.write_bytes(value)
    os.utime(path, ns=(clock.st_atime_ns, clock.st_mtime_ns))
    stat = path.stat()
    require(stat.st_ino == clock.st_ino and stat.st_size == clock.st_size
            and stat.st_mtime_ns == clock.st_mtime_ns, "Changed inode, length or mtime")


def observe(chat, folder, scope, nested, control):
    def send(keys):
        return "\n".join(lines(chat.step(keys, START)))

    name = folder / "a_first" if nested else folder
    if nested:
        name.mkdir()
    a, b = name / "a.py", folder / "z.py"
    a.write_bytes(BEFORE)
    b.write_bytes(AFTER)
    clock = a.stat(), b.stat()
    cmd = f"/find {scope}{WORD}\r".encode()
    require("0 matches" in send(b"\x15" + cmd), "Wrong first walk")
    # State of both source files throughout the repeat.
    states = []
    write(b, HIT, clock[1])
    states.append([False, True])
    libc = ctypes.CDLL(None, use_errno=True)
    notify = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    require(notify >= 0, "Cannot observe the terminal")
    try:
        first = libc.inotify_add_watch(notify, os.fsencode(a), CLOSE)
        last = libc.inotify_add_watch(notify, os.fsencode(b), OPEN)
        require(first > 0 and last > 0 and first != last, "Missing fixture watch")
        require(os.write(chat.fd, cmd) == len(cmd) and select.select([notify], [], [], 7)[0],
                "No read of the first file")
        # Pause only our own fixture terminal. A miss of the observation
        # window invalidates this trial. Never infer timing from a sleep.
        child = chat.child
        child.send_signal(signal.SIGSTOP)
        try:
            pid, status = os.waitpid(child.pid, os.WUNTRACED)
            require(pid == child.pid and os.WIFSTOPPED(status), "Terminal did not pause")
            require(list(EVENT.iter_unpack(os.read(notify, 8192))) == [(first, CLOSE, 0, 0)],
                    "The read window was missed")
            write(a, HIT, clock[0])
            states.append([True, True])
            write(b, AFTER, clock[1])
            states.append([True, False])
        finally:
            child.send_signal(signal.SIGCONT)
        output = send(b"")
        require(select.select([notify], [], [], 2)[0], "No final source read")
        later = list(EVENT.iter_unpack(os.read(notify, 8192)))
        require(all(e in ((first, CLOSE, 0, 0), (last, OPEN, 0, 0)) for e in later)
                and later[0][0] == last, "Unexpected watched object")
    finally:
        os.close(notify)
    tag = "0 matches" in output
    refused = "changed" in output.lower() and "matches" not in output and "1 match" not in output
    require((tag and not refused) if control else (not tag and refused),
            f"Wrong moving-match outcome {output[:350]!r}")
    current = send(b"\x15" + cmd)
    require("1 match" in current and "a.py:1" in current and a.read_bytes() == HIT
            and b.read_bytes() == AFTER, f"Settled hit or host data missing {current[:310]!r}")
    a.unlink()
    b.unlink()
    if nested:
        name.rmdir()
    return dict(selection="cross-folder" if scope else "project", nested=nested, current_hit=True,
                disk_hits=states, false_absence=tag, refused=refused, subsequent_opens=len(later))


def run(binary, root, env, _guest, *, control, project_only):
    rows = []
    for label, folder, scope in (("s", root/"other", "@../other "), ("r", root/"project", "")):
        if project_only and scope:
            continue
        # Widen the deterministic event window without adding a product hook.
        for n in range(1536):
            (folder / f"m{n:04}.py").write_bytes(b"# "+b"x"*510)
        with terminal(binary, root, env) as chat:
            authorize(chat, label)
            for nested in [False, True]:
                rows.append(observe(chat, folder, scope, nested, control))
    require(not records(root) and not list((root/"state").glob("*.bolt")), "Unexpected inference or task")
    return dict(rows=rows, decisions=0, control=control, project_only=project_only,
                peer=case.sha(HERE.parent/"check_sandbox.py"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--control", action="store_true", help="The historical build should reproduce the miss")
    parser.add_argument("--project-only", action="store_true", help="For builds without cross-folder lookup")
    args = parser.parse_args()
    def verify(*params):
        return run(*params, control=args.control, project_only=args.project_only)

    report = case.run(args.binary.resolve(strict=True), False, check=verify)
    report.update(driver=case.sha(HERE), observer=case.sha(HERE.parent/"check_sandbox_walks.py"))
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
