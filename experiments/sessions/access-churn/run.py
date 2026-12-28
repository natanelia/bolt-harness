#!/usr/bin/env python3
"""Measure or replay one synthetic Linux PTY chat on the frozen alpha.11 release."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import secrets
import select
import socket
import stat
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from protocol import (BINARY, CALLS, CHECKER, ENVELOPE, MEASURE, ORIGINAL, PER_CYCLE, PHASES, ROOT,
                      WARM, Witness, answer, case, check, draft, encode, footer, goal,
                      intent, peer, receipt)
from bench_churn import child_snapshot
from compare import distribution

SCHEMA = "bolt.access-churn/1"
PRESSURE = ("cpu", "memory", "io")
AMBIENT = ("load_milli", "cgroup_memory", "cgroup_memory_max", "cgroup_cpu_milli", "throttled_us")
FIELDS = ("Pss", "Pss_Anon", "Pss_File", "Pss_Shmem", "Rss", "SwapPss",
          "fds", "threads", "approx_hwm_kib", "files", "state_bytes", "blocks_bytes")
INTERVAL = ("wall_ns", "cpu_ns", "prompt_bytes")
MAX_LINE = 8192


def identity():
    # Hash imported repository code, including the transport, terminal and
    # observation helpers, without modifying the release capture scripts.
    paths = {HERE/"run.py", HERE/"protocol.py"}
    for module in tuple(sys.modules.values()):
        path = Path(getattr(module, "__file__", None) or "")
        if path.is_relative_to(ROOT/"scripts") or path.is_relative_to(ROOT/"integrations/local"):
            paths.add(path)
    return dict(binary=BINARY, checker=CHECKER, schema=SCHEMA,
                drivers={p.relative_to(ROOT).as_posix(): case.sha(p) for p in sorted(paths)})


def cpu_clock(pid):
    clock_id = ctypes.c_int()
    check(ctypes.CDLL(None).clock_getcpuclockid(pid, ctypes.byref(clock_id)) == 0,
          "no controller CPU clock")
    return lambda: time.clock_gettime_ns(clock_id.value)


def ambient():
    # No hostnames, paths, timestamps, process IDs or per-device inventory.
    values = {}
    for field in PRESSURE:
        path = Path("/proc/pressure", field)
        line = path.read_text().splitlines()[0] if path.exists() else None
        values[field] = round(float(line.split()[1].partition("=")[2])*100) if line else None
    values["load_milli"] = round(os.getloadavg()[0]*1000)
    group = Path("/sys/fs/cgroup")
    values["cgroup_memory"] = int((group/"memory.current").read_text())
    values["cgroup_memory_max"] = int((group/"memory.max").read_text())
    quota, period = (group/"cpu.max").read_text().split()
    values["cgroup_cpu_milli"] = int(quota)*1000//int(period)
    stats = dict(row.split() for row in (group/"cpu.stat").read_text().splitlines())
    values["throttled_us"] = int(stats["throttled_usec"])
    return values


def host():
    name = next(line.split(": ", 1)[1] for line in Path("/proc/cpuinfo").read_text().splitlines()
                if line.startswith("model name"))
    return dict(machine=platform.machine(), linux=platform.release(), python=platform.python_version(),
                processor=name, cpu=next(iter(os.sched_getaffinity(0))), nice=os.getpriority(os.PRIO_PROCESS, 0),
                mem_kib=int(Path("/proc/meminfo").read_text().split()[1]))


def snapshot(child, state):
    value = child_snapshot(child)
    size = blocks = files = 0
    for path in state.rglob("*"):
        row = path.lstat()
        if stat.S_ISDIR(row.st_mode):
            continue
        check(stat.S_ISREG(row.st_mode), "unexpected state file type")
        size += row.st_size
        blocks += row.st_blocks*512
        files += 1
    return dict(value, files=files, state_bytes=size, blocks_bytes=blocks)


def sources(root):
    result = []
    for folder in ("project", "other"):
        path, = (root / folder).iterdir()
        row = path.lstat()
        check(stat.S_ISREG(row.st_mode) and row.st_nlink == 1, "unexpected source file")
        result.append((path.name, row.st_dev, row.st_ino, row.st_mode, row.st_mtime_ns,
                       row.st_ctime_ns, path.read_bytes()))
    return result


def verify_frame(frame, calls):
    check(case.lines(frame)[-1] == footer(calls), "footer accounting drift")


def submit(chat, clock, witness, pool, i, phase):
    query = ("/ask " if intent(phase) == "ask" else "") + goal(i, phase)
    keys = b"\x15" + query.encode() + b"\r"
    pending = pool.submit(witness.serve, i, phase)
    if phase == "stop":
        check(os.write(chat.fd, keys) == len(keys), "incomplete stop control")
        if not witness.dispatched.wait(4):
            pending.result(timeout=2)
            raise ValueError("control was never dispatched")
        keys = b"\x15/stop\r"
    cpu = clock()
    start = time.monotonic_ns()
    raw = chat.step(keys, case.START)
    wall = time.monotonic_ns() - start
    cpu = clock() - cpu
    prompt_bytes = pending.result(timeout=6)
    body, _, frame = raw.rpartition(case.START)
    if phase == "stop":
        check(b"Cancelled" in body and b"Answered" not in body and query.encode() in frame,
              "missing cancelled result or editable draft")
        check(b"z" in chat.step(b"z", b"z"), "no editable composer")
        check(b"Cleared." in chat.step(b"\x03", case.START), "cancelled draft could not clear")
        return dict(stop_to_eof_ns=witness.closed_ns-start, stop_to_editor_ns=wall)
    check(answer(i, phase) in "\n".join(case.lines(body)), "missing rendered result")
    verify_frame(frame, witness.calls)
    return dict(wall_ns=wall, cpu_ns=cpu, prompt_bytes=prompt_bytes)


def verify_page(data, sid, turns, after):
    # Full journal replay is independent of the visible page. Validate the
    # audit *and* collect every reference in order, including the last page.
    through = min(after + 12, len(turns))
    expected = dict(schema="bolt.session/1", session=sid, turns=len(turns),
                    latest=turns[-1], recorded="cancelled", replay="latest" if after else "all",
                    journals_checked=1 if after else len(turns),
                    entries=[dict(turn=n, task=turns[n-1]) for n in range(after+1, through+1)],
                    through=through, more=through < len(turns), current=False,
                    context_restored=False, grants_restored=0, effects_replayed=0)
    check(encode(data) == encode(expected), "checkpoint page or full audit mismatch")


def audit(binary, root, sid, turns):
    for after in range(0, len(turns), 12):
        args = [binary, "--state", root/"state", "--json", "session", sid, "--after", str(after)]
        if not after:
            args.append("--audit")
        child = subprocess.run(args, cwd=root/"project", env=dict(PATH="", HOME=str(root)),
                               capture_output=True, timeout=10)
        check(child.returncode == 0 and 0 < len(child.stdout) < 16384, "session audit failed")
        verify_page(peer.strict_object(child.stdout.splitlines()[-1])["result"], sid, turns, after)
    return len(turns)


def run_chat(binary, root, env, listener, profile, key, cycles):
    state = root/"state"
    before = sources(root)
    turns = []
    sid = None
    samples = []
    with case.terminal(binary, root, env, "--session", "new") as chat, ThreadPoolExecutor(1) as pool:
        clock = cpu_clock(chat.child.pid)
        witness = Witness(root, listener, profile, key, chat.child.pid)
        case.authorize(chat, "s")

        def turn(i, phase, parent=None):
            nonlocal sid
            n = witness.calls
            sample = submit(chat, clock, witness, pool, i, phase)
            check(witness.calls == n+CALLS[phase], "wrong number of requests")
            tasks = {p.stem for p in state.glob("*.bolt")}
            task, = tasks.difference(turns)
            check(len(tasks) == len(turns)+1, "lost journal")
            turns.append(task)
            result = case.receipt(binary, root, task)
            sid = sid or result[1]["session"]["id"]
            check(sid, "session missing")
            link = receipt(result, task, sid, len(turns), i, phase, parent, root, witness)
            check(sources(root) == before, "original source changed")
            return sample, link

        initial = snapshot(chat.child, state)
        for i in range(1, cycles+1):
            times = {}
            link = None
            for phase in PHASES:
                if phase in ("narrow", "return"):
                    label = case.authorize(chat, "r" if phase == "narrow" else "s")
                    check(label == footer(witness.calls), "permission switch reset usage")
                times[phase], link = turn(i, phase, link)
                if phase == "edit":
                    text = "\n".join(case.lines(chat.step(b"\x15/review\r", case.START)))
                    check(all("+"+v.strip() in text for v in draft(i)), "review missing private change")
            check(witness.calls == i*PER_CYCLE, "extra dispatch")
            samples.append(dict(cycle=i, warm=i <= WARM, intervals=times,
                                sample=snapshot(chat.child, state), receipts=len(turns),
                                dispatches=witness.calls))
        control, _ = turn(cycles+1, "stop")
        check(chat.child.poll() is None and witness.closed_ns is not None, "early exit or leaked socket")
        final = snapshot(chat.child, state)
    check(chat.child.returncode == 0 and not select.select([listener], [], [], 0)[0], "teardown failed")
    checked = audit(binary, root, sid, turns)
    check(sources(root) == before, "source changed after exit")
    finish = dict(control=control, checked=checked, dispatches=witness.calls,
                  envelope=witness.prefix, sample=final)
    return initial, samples, finish


def capture(binary, cycles):
    binary = binary.resolve(strict=True)
    check(platform.system() == "Linux" and platform.machine() == "x86_64", "requires Linux x86-64")
    check(os.sched_getaffinity(0) == {4} and os.getpriority(os.PRIO_PROCESS, 0) == 10,
          "use taskset -c 4 nice -n 10")
    check(case.sha(binary) == BINARY, "wrong alpha.11 artifact")
    header = dict(identity(), host=host(), cycles=cycles, start=ambient())
    with tempfile.TemporaryDirectory(prefix="bac-", dir="/tmp") as tmp:
        root = Path(tmp)
        for name in ("project", "other", "model"):
            (root/name).mkdir(mode=0o700)
        (root/"project/total.py").write_text(ORIGINAL[0])
        (root/"other/rate.py").write_text(ORIGINAL[1])
        key = secrets.token_bytes(32)
        profile = dict(schema="bolt.local/1", socket=str(root/"model/peer.sock"),
                       model_sha256=peer.FIXTURE, memory_mib=128, reuse_prefix=True)
        env = dict(HOME=tmp, PATH="", LANG="C.UTF-8", TERM="xterm-256color", BOLT_LOCAL_SECRET=key.hex())
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(profile["socket"])
            listener.settimeout(6)
            listener.listen(1)
            (root/"model/profile.json").write_bytes(encode(profile))
            initial, samples, finish = run_chat(binary, root, env, listener, profile, key, cycles)
    check(not root.exists(), "temporary files left behind")
    finish["end"] = ambient()
    header["initial"] = initial
    check(case.sha(binary) == BINARY and all(header[k] == v for k, v in identity().items()),
          "binary or driver changed")
    return [header, *samples, finish]


def shape(value, names):
    check(type(value) is dict and set(value) == set(names), "unexpected capture fields")


def counters(value, names):
    shape(value, names)
    check(all(type(n) is int and 0 <= n < 2**53 for n in value.values()), "invalid counter")


def validate(data, cycles):
    check(len(data) == cycles + 2, "wrong record count")
    start, *samples, finish = data
    pinned = identity()
    shape(start, (*pinned, "host", "cycles", "start", "initial"))
    check(all(start[k] == v for k, v in pinned.items()) and start["cycles"] == cycles, "changed inputs")
    meta = start["host"]
    shape(meta, ("machine", "linux", "python", "processor", "cpu", "nice", "mem_kib"))
    check(meta["machine"] == "x86_64" and meta["cpu"] == 4 and meta["nice"] == 10
          and type(meta["mem_kib"]) is int and meta["mem_kib"] > 0
          and all(re.fullmatch(r"[A-Za-z0-9 ._()+@:-]{1,160}", meta[k])
                  for k in ("linux", "python", "processor")), "invalid machine profile")
    shape(finish, ("control", "checked", "dispatches", "envelope", "sample", "end"))
    for snapshot_ in (start["start"], finish["end"]):
        shape(snapshot_, (*PRESSURE, *AMBIENT))
        counters({k: snapshot_[k] for k in AMBIENT}, AMBIENT)
        for k in PRESSURE:
            check(snapshot_[k] is None or type(snapshot_[k]) is int and 0 <= snapshot_[k] <= 10000,
                  "invalid pressure")
    for i, row in enumerate(samples, 1):
        shape(row, ("cycle", "warm", "intervals", "sample", "receipts", "dispatches"))
        check(row["cycle"] == i and row["warm"] is (i <= WARM)
              and row["receipts"] == i*4 and row["dispatches"] == i*PER_CYCLE, "cycle mismatch")
        shape(row["intervals"], PHASES)
        for name, span in row["intervals"].items():
            counters(span, INTERVAL)
            check(0 < span["wall_ns"] <= 6_000_000_000 and 0 < span["cpu_ns"] <= 6_000_000_000
                  and 0 < span["prompt_bytes"] <= 128*1024*CALLS[name], "invalid interval")
    for entry in [start["initial"], *(r["sample"] for r in samples), finish["sample"]]:
        counters(entry, FIELDS)
        check(0 < entry["Pss"] <= entry["Rss"] and entry["fds"] and entry["threads"]
              and entry["blocks_bytes"] % 512 == 0, "invalid process sample")
    check(finish["checked"] == 4*cycles + 1 and finish["dispatches"] == PER_CYCLE*cycles + 1
          and finish["envelope"] == ENVELOPE, "incomplete teardown")
    counters(finish["control"], ("stop_to_editor_ns", "stop_to_eof_ns"))
    check(0 < min(finish["control"].values()) <= max(finish["control"].values()) <= 6_000_000_000,
          "invalid stop control")


def stats(values):
    return dict(distribution(values), minimum=min(values), maximum=max(values))


def summarize(data):
    validate(data, WARM + MEASURE)
    rows = data[WARM+1:-1]
    first = data[WARM]["sample"]
    intervals = {}
    for tag in (*PHASES, "four_turn_sum"):
        phases = PHASES if tag == "four_turn_sum" else (tag,)
        intervals[tag] = {k: stats([sum(s["intervals"][p][k] for p in phases) for s in rows])
                          for k in INTERVAL}
    memory = {}
    for k in FIELDS:
        values = [s["sample"][k] for s in rows]
        memory[k] = dict(stats(values), warm=first[k], last=values[-1], growth=values[-1]-first[k])
    return dict(measured=len(rows), warmups=WARM, intervals=intervals, quiescent=memory,
                terminal_control=data[-1]["control"], total_receipts=data[-1]["checked"],
                synthetic_dispatches=data[-1]["dispatches"], real_inference=False,
                sha256=hashlib.sha256(b"".join(encode(row)+b"\n" for row in data)).hexdigest())


def replay(path):
    data = []
    with path.open("rb") as stream:
        for _ in range(WARM + MEASURE + 3):
            line = stream.readline(MAX_LINE + 1)
            check(0 < len(line) <= MAX_LINE, "truncated or oversized capture")
            row = peer.strict_object(line)
            check(line == encode(row)+b"\n", "non-canonical capture")
            data.append(row)
        check(not stream.read(1), "extra capture records")
    expected = data.pop()
    summary = summarize(data)
    check(encode(summary) == encode(expected), "corruption or summary drift")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--replay", type=Path, metavar="CAPTURE")
    actions.add_argument("--smoke", type=Path, metavar="BH")
    actions.add_argument("--capture", type=Path, metavar="BH")
    parser.add_argument("--out", type=Path, metavar="NEW_FILE")
    args = parser.parse_args()
    check(bool(args.out) == bool(args.capture), "use --out only with --capture")
    os.umask(0o077)
    if args.smoke:
        data = capture(args.smoke, 3)
        validate(data, 3)
        print("Three cycles, stop, restore and paged audit passed.", data[-1]["envelope"])
        return
    if args.capture:
        check(not args.out.exists(), "capture destination exists")
        data = capture(args.capture, WARM + MEASURE)
        lines = [encode(row)+b"\n" for row in [*data, summarize(data)]]
        check(all(len(line) <= MAX_LINE for line in lines), "oversize record")
        with args.out.open("xb") as stream:
            stream.writelines(lines)
    print(json.dumps(replay(args.out or args.replay), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
