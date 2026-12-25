#!/usr/bin/env python3
"""Check bounded terminal worker lifetimes and cancellation in a Linux PTY."""
import argparse
import json
import os
from pathlib import Path
import signal
import tempfile
import time

from bench_churn import child_snapshot
from bench_more import read_chars
from check_chat import PLAIN, receive, terminal
from compare import require, sha


def workers(proc):
    result = {}
    for path in Path("/proc",str(proc.pid),"task").iterdir():
        name = (path/"comm").read_text().strip()
        if name not in ("bh-cancel", "bh-output"):
            continue
        require(name not in result, "A new worker replaced a live worker")
        status = (path/"status").read_text().splitlines()
        # Include Linux start time as well as ID in case a thread exited.
        started = (path/"stat").read_text().split()[21]
        sleeps = int(next(s for s in status if s.startswith("voluntary_ctxt_switches:")).split()[1])
        result[name] = (path.name, started, sleeps)
    return result


def identity(tasks):
    return {k:v[:2] for k,v in tasks.items()}


def exercise(exe, root):
    project, state = root/"project", root/"state"
    project.mkdir()
    (project/"tiny.py").write_bytes(b"price = 14\n")
    large = project/"large.py"
    with large.open("xb") as f:
        chunk = b"# sample output\n"*65536
        for _ in range(32):
            f.write(chunk)
    length = large.stat().st_size
    signature = sha(large)
    results = []
    with terminal(exe, root, ["chat","-p","--state",state]) as (proc,fd,_):
        receive(fd, PLAIN)
        def send(text):
            data = text.encode()+b"\r"
            require(os.write(fd, data) == len(data), "Short write")

        def run(text, expect):
            send(text)
            block = receive(fd, PLAIN)
            require(expect.encode() in block, (text, expect, block[-220:]))

        run("/read tiny.py", "tiny.py")
        require(not workers(proc), "Eager session workers")
        cold = child_snapshot(proc)
        run("/find price", "tiny.py:1")
        stable = identity(workers(proc))
        require(set(stable) == {"bh-output","bh-cancel"}, "Missing worker")
        warm = child_snapshot(proc)
        # The two receivers must be parked between commands. An idle
        # 20 ms polling loop would sleep at least ten times in this window.
        start = workers(proc)
        time.sleep(0.25)
        end = workers(proc)
        idle = {name:end[name][2]-info[2] for name,info in start.items()}
        require(all(0 <= n < 3 for n in idle.values()), ("Idle wakeups",idle))
        for _ in range(25):
            run("/find absent", "0 matches")
            run("/view nope.py", "approved")
            run('/find-all ["14","price"]', "tiny.py:1")
            run("/view tiny.py", "price = 14")
            require(identity(workers(proc)) == stable, "Replaced writer or watcher")

        for method in ["command", "signal", "command"]:
            run("/clear", "selection cleared")
            run("/read large.py", "large.py")
            before = read_chars(proc)
            send("/find absent")
            deadline = time.monotonic()+8
            while read_chars(proc) - before < 256*1024:
                require(time.monotonic() < deadline and proc.poll() is None, "Scan did not start")
                time.sleep(0.001)
            start_ns = time.monotonic_ns()
            if method == "command":
                send("/stop")
            else:
                proc.send_signal(signal.SIGINT)
            block = receive(fd, PLAIN, 8)
            response_ns = time.monotonic_ns()-start_ns
            used = read_chars(proc)-before
            require(b"Cancelled" in block and b"matches" not in block and used < 2*length,
                    ("Late or ignored cancellation", used, block[-160:]))
            results.append(dict(method=method, bytes_read=used, response_ns=response_ns))
            run("/clear", "selection cleared")
            run("/read tiny.py", "tiny.py")
            run("/find price", "tiny.py:1")
            require(identity(workers(proc)) == stable, "Lost worker after cancellation")
        final = child_snapshot(proc)
        require(all(warm[k] == final[k] for k in ["threads","fds"]), "Lingering resources")
        send("/exit")
    require(not state.exists() and sha(large) == signature, "Unexpected state or source write")
    return dict(binary=sha(exe), bytes=length, turns=100, initial=cold, warm=warm,
                final=final, idle_switches=idle, cancelled=results)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary", type=Path)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    with tempfile.TemporaryDirectory() as d:
        report = exercise(args.binary.resolve(strict=True), Path(d))
    if args.out:
        with args.out.open("x") as stream:
            print(json.dumps(report, indent=2), file=stream)
    print(json.dumps(report["cancelled"]))
