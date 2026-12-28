#!/usr/bin/env python3
"""Measure Linux session navigation and checkpoint recovery, or replay a report offline."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import platform
import pty
import random
import re
import resource
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import termios
from time import monotonic_ns as now

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import audit_sessions8 as prior
import bench_session_window as nav
import bench_welcome10 as ui
import check_chat
from bench_session_window import PAGE, digest, distribution, encode, named, require, sha

SCHEMA = "bolt.recovery/10"
BUILD = dict(revision="d893691cdd8aa414b46f7cd577969747e1479185",
             sha256="486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10",
             version="bh 5.0.0-alpha.10")
SEED = 1005000
ARMS = ("page", "prompt", "query", "audit")
METRICS = ("wall_ns", "cpu_us", "user_us", "system_us")
TARGET_NS = dict(page=50_000_000, prompt=150_000_000)
LIMIT = 30
EMPTY = f"{ui.DIM}Ask Bolt to build, fix, or explain…{ui.END}"
ECHO = f"\r{ui.LEFT}z\x1b[K{ui.RIGHT}\r\x1b[4C".encode()
CLEAR = f"\r{ui.LEFT}{EMPTY}\x1b[K{ui.RIGHT}\r\x1b[3C".encode()
DAMAGED = ("Session checkpoint is incomplete or inconsistent. Inspect individual tasks "
           "with bh tasks and bh recover. No retry.")
FOREIGN = "Session belongs to a different project identity or policy."
NO_HISTORY = ("--no-history supports files, read, search, witness, code, skills (addons or extensions) "
              "and ask --provider session without a checkpoint or MCP call. Other operations require durable state.")


def protocol(smoke):
    return dict(schema=SCHEMA, build=BUILD.copy(), smoke=smoke, seed=SEED, tty=list(ui.PROTOCOL["tty"]),
                warmups=1, cycles=4 if smoke else 100, sessions=12 if smoke else 10_000,
                turns=13 if smoke else 5_000, page=PAGE, first_ns=nav.STAMP, step_ns=nav.STEP,
                timeout_s=LIMIT, tools={**nav.drivers(), **{p.name: sha(p) for p in (
                    HERE, ui.DRIVER, Path(ui.__file__), Path(check_chat.__file__),
                    Path(prior.__file__), Path(prior.resume.__file__), HERE.with_name("check_evidence.py"))}})


def schedule(cycles):
    # Randomize each block, then balance position exactly once per arm.
    rng = random.Random(SEED)
    yield 0, rng.sample(ARMS, len(ARMS))
    for i in range(cycles):
        j = i % len(ARMS)
        if j == 0:
            block = rng.sample(ARMS, len(ARMS))
        yield i + 1, block[j:] + block[:j]


def session(key, tasks, audit=False):
    n = len(tasks)
    return dict(schema="bolt.session/1", session=key, turns=n, latest=tasks[-1] if n else None,
                recorded="answered" if n else None, replay="all" if audit else "latest",
                journals_checked=n if audit else min(n, 1), through=n, more=False,
                entries=[dict(turn=i, task=tasks[i-1]) for i in range(max(1, n-11), n+1)],
                **nav.SAFETY)


def terminal(result, code=0):
    value = dict(result=result) if not code else dict(reason=result)
    return encode(dict(schema="bolt.event/1", event="terminal", seq=1, exit=code,
                       status={0: "answered", 2: "blocked", 6: "unresolved"}[code], **value)) + b"\n"


def frame(key, tasks):
    gap = ui.WIDTH - 16 - len("Session") - len(ui.VERSION)
    return (f"  Reopened turn {len(tasks)} · {tasks[-1]} · /review for the receipt. "
            f"No grants or conversation restored.\r\n\r\n"
            f"  {ui.BLUE}◈{ui.END} {ui.BOLD}Bolt{ui.END}  {ui.DIM}/  Session{ui.END}"
            f"{ui.DIM}{' ' * gap}v{ui.VERSION}{ui.END}\r\n"
            "  Root       .\r\n"
            "  Provider   chatgpt  ·  default  ·  no account selected\r\n"
            "  Limits     No task limit · 1024 MiB\r\n"
            f"  Session    {key} · task references only\r\n"
            "  Help       auto\r\n"
            "  No files selected. Describe a task to use this project.\r\n").encode() + ui.READY


def page(ordered, skip=0):
    rows = [dict(session=sid, turns=1, latest=task, recorded="answered")
            for task, sid in list(reversed(ordered[-PAGE-skip:]))[skip:]]
    return terminal(nav.sessions(rows, bool(skip)))


def outputs(ordered, key, tasks):
    return dict(page=page(ordered), prompt=frame(key, tasks),
                query=terminal(session(key, tasks)), audit=terminal(session(key, tasks, True)))


def proof(data):
    return dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())


def check_index(raw, key, tasks):
    magic, count, ctx, checksum = struct.unpack_from("<4sI32s32s", raw)
    entries = raw[72:]
    require(magic == b"BHS1" and count == len(tasks) and len(entries) == count * 48 and
            [task.hex() for task, _ in struct.iter_unpack("<16s32s", entries)] == tasks and
            hashlib.sha256(b"bolt.session-list/1" + magic + key.encode() + ctx + entries +
                           raw[4:8]).digest() == checksum, "Wrong checkpoint or task order")
    return proof(raw)


class Store:
    """A new home, project, foreign directory and private state for one workload."""

    def __init__(self, binary, root):
        self.binary, self.root = binary, root
        self.project, self.other, self.state = root/"project", root/"other", root/"tasks"
        for directory in (root, self.project, self.other, self.state):
            directory.mkdir(mode=0o700)
        self.source = self.project/"entry.py"
        self.source.write_bytes(named.SOURCE)
        self.prefix = [binary, "--bare", "--state", self.state, "--json"]
        self.env = named.clean_env(root)

    def cli(self, *args, body=b"", code=0):
        cmd = [*self.prefix, *args]
        start = now()
        p = subprocess.run(cmd, cwd=self.project, env=self.env, input=body,
                           capture_output=True, timeout=LIMIT)
        wall = now() - start
        require(p.returncode == code and not p.stderr, f"{args[0]} exited {p.returncode}, expected {code}")
        return p.stdout, wall

    def new(self):
        wire, _ = self.cli("session", "new")
        key = json.loads(wire)["result"]["session"]
        require(re.fullmatch("[a-f0-9]{32}", key) and wire == terminal(session(key, [])),
                "Invalid empty checkpoint")
        return key

    def append(self, key, n):
        wire, elapsed = self.cli("ask", f"Find entry at turn {n}", "--provider", "session",
                                 "--session", key, "--read", "entry.py", body=named.BODY)
        events = [json.loads(line) for line in wire.splitlines()]
        require(events and all(e["schema"] == "bolt.event/1" and e["seq"] == i and
                (e["event"] == "terminal") == (i == len(events)) for i, e in enumerate(events, 1))
                and events[-1]["exit"] == 0 and events[-1]["status"] == "answered",
                "Incomplete synthetic turn")
        receipt = events[-1]["receipt"]
        task = receipt["task"]
        require(re.fullmatch("[a-f0-9]{32}", task) and receipt["status"] == "answered" and
                receipt["session"] == dict(id=key, turn=n) and receipt["provider"] == "session" and
                receipt["usage"]["decisions"] == 2 and len(receipt["references"]) == 1 and
                receipt["host_changes"] is False and receipt["unresolved_effects"] == [],
                "Unexpected receipt")
        return task, elapsed

    def index(self, key):
        return self.state / f"session-{key}.bin"

    def one_turn(self, _):
        key = self.new()
        task, _ = self.append(key, 1)
        named.check_index(self.index(key), key, task)
        return [task, key]

    def populate(self, count, workers):
        ordered = []
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for i in range(0, count, 128):
                ordered.extend(pool.map(self.one_turn, range(min(128, count-i))))
                if len(ordered) % 2048 == 0:
                    print("Created", len(ordered), "sessions", flush=True)
        for i, (task, sid) in enumerate(ordered):
            # Assign rank in submission order regardless of scheduling during generation.
            for path in (self.state / (task+".bolt"), self.index(sid)):
                os.utime(path, ns=(nav.STAMP + i*nav.STEP,) * 2, follow_symlinks=False)
        self.source.rename(self.root/"removed.py")
        return ordered

    def history(self, turns):
        key = self.new()
        tasks, appends = [], []
        for i in range(1, turns+1):
            task, elapsed = self.append(key, i)
            tasks.append(task)
            appends.append(elapsed)
            if i % 500 == 0:
                print("Durable turns", i, flush=True)
        self.source.rename(self.root/"removed.py")
        return key, tasks, appends

    def unchanged(self):
        dirs = (self.project, self.other, self.state)
        removed = self.root/"removed.py"
        require(set(self.root.iterdir()) == {*dirs, removed} and
                all(stat.S_ISDIR(path.lstat().st_mode) for path in dirs) and
                not any(self.project.iterdir()) and not any(self.other.iterdir()) and
                stat.S_ISREG(removed.lstat().st_mode) and removed.read_bytes() == named.SOURCE,
                "Unexpected files in isolated home")

    def snapshot(self, key, tasks):
        index = self.index(key)
        files = [index, *(self.state/(t+".bolt") for t in tasks)]
        require(len(files) == sum(1 for _ in self.state.iterdir()), "Changed journal count")
        content = hashlib.sha256()
        total = 0
        for path in files:
            info = path.lstat()
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size > 0,
                    "Unexpected journal metadata")
            content.update(encode([path.name, info.st_mode, info.st_size, info.st_mtime_ns, sha(path)]))
            total += info.st_size
        return dict(files=len(files), bytes=total, sha256=content.hexdigest(),
                    checkpoint=check_index(index.read_bytes(), key, tasks))

    def chat_args(self, key):
        return ["chat", "--bare", "--state", self.state, "--session", key]

    def prompt(self, key, expected):
        with check_chat.terminal(self.binary, self.root, self.chat_args(key)) as (_, fd, start):
            ready = check_chat.receive(fd, ui.READY, LIMIT)
            wall = now() - start
            require(ready == expected, "Wrong reopened session, permissions or composer")
            # Verify the editor is live after stopping the clock. Never submit a prompt.
            os.write(fd, b"z")
            echo = check_chat.receive(fd, b"\r\x1b[4C")
            require(echo == ECHO, "Missing key echo")
            os.write(fd, b"\x15")
            clear = check_chat.receive(fd, b"\r\x1b[3C")
            require(clear == CLEAR, "Could not clear synthetic input")
            os.write(fd, b"/exit\r")
        return ready, wall, proof(echo + clear)

    def rejected_chat(self, key):
        # The normal PTY helper requires success. Here exit 6 before the prompt is mandatory.
        master, slave = pty.openpty()
        try:
            termios.tcsetwinsize(slave, tuple(ui.PROTOCOL["tty"]))
            original = termios.tcgetattr(slave)
            env = dict(HOME=str(self.root), TERM="xterm-256color", PATH="", LANG="C.UTF-8")
            p = subprocess.run([self.binary, *self.chat_args(key)], cwd=self.project, env=env,
                               stdin=slave, stdout=slave, stderr=slave, timeout=5)
            require(p.returncode == 6 and termios.tcgetattr(slave) == original,
                    "Damaged session opened or terminal settings changed")
            os.set_blocking(master, False)
            data = bytearray()
            while len(data) < 8192:
                try:
                    chunk = os.read(master, 8192)
                    require(chunk, "Unexpected terminal EOF")
                    data.extend(chunk)
                except BlockingIOError:
                    break
            return bytes(data)
        finally:
            os.close(master)
            os.close(slave)


def measure(arm, small, long, key, want):
    extra = {}
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    if arm == "prompt":
        raw, elapsed, extra["edit"] = long.prompt(key, want)
    elif arm == "page":
        raw, elapsed = small.cli("sessions", "--base", small.project, "--limit", str(PAGE))
    else:
        suffix = ["--audit"] if arm == "audit" else []
        raw, elapsed = long.cli("session", key, *suffix)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    require(raw == want, f"Incorrect {arm} output")
    user = round((after.ru_utime - before.ru_utime) * 1e6)
    system = round((after.ru_stime - before.ru_stime) * 1e6)
    return dict(wall_ns=elapsed, user_us=user, system_us=system, cpu_us=user+system,
                output=proof(raw), **extra)


def summary(samples):
    return {a: {m: distribution(s["arms"][a][m] for s in samples) for m in METRICS} for a in ARMS}


def unavailable(task):
    return f"Cannot confirm session task {task}. Inspect bh recover {task}. No action started."


def controls(ordered, key, tasks):
    """Derive every expected result without consulting reported outcomes."""
    def json_status(value, code=0):
        return dict(exit=code, output=proof(terminal(value, code)))

    def tty_failure(reason):
        return dict(exit=6, output=proof(f"\x1b[1;33mRecovery required\x1b[0m   {reason}\r\n".encode()))

    return dict(foreign_page=json_status(nav.sessions([], True)),
                foreign_session=json_status(FOREIGN, 2),
                no_history=json_status(NO_HISTORY, 2),
                incomplete_page=dict(exit=0, output=proof(page(ordered, skip=1))),
                earliest_entry=json_status(DAMAGED, 6),
                earliest_entry_chat=tty_failure(DAMAGED),
                short_tail=json_status(DAMAGED, 6),
                complete_entry_missing=json_status(DAMAGED, 6),
                task_torn=json_status(unavailable(tasks[-1]), 6),
                task_torn_chat=tty_failure(unavailable(tasks[-1])),
                task_substituted=json_status(unavailable(tasks[-1]), 6),
                earliest_task_torn_latest=json_status(session(key, tasks)),
                earliest_task_torn_audit=json_status(unavailable(tasks[0]), 6))


@contextmanager
def changed(path, transform):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "Expected private regular file")
    original = path.read_bytes()
    altered = transform(original)
    require(original != altered, "Fault injection did nothing")
    try:
        path.write_bytes(altered)
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
        yield
        require(path.read_bytes() == altered, "Recovery modified the damaged input")
    finally:
        path.write_bytes(original)
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))


def challenge(small, long, ordered, key, tasks):
    actual = {}

    def test(name, store, *args, code=0):
        data, _ = store.cli(*args, code=code)
        actual[name] = dict(exit=code, output=proof(data))

    def rejected(name):
        actual[name] = dict(exit=6, output=proof(long.rejected_chat(key)))

    test("foreign_page", small, "sessions", "--base", small.other, "--limit", str(PAGE))
    test("foreign_session", long, "session", key, "--base", long.other, code=2)
    test("no_history", small, "sessions", "--base", small.project, "--no-history", code=2)
    with changed(small.index(ordered[-1][1]), lambda b: b[:-1]):
        test("incomplete_page", small, "sessions", "--base", small.project, "--limit", str(PAGE))

    def flip(raw):
        data = bytearray(raw)
        data[72] ^= 1
        return bytes(data)

    for fault, transform in (("earliest_entry", flip), ("short_tail", lambda b: b[:-1]),
                             ("complete_entry_missing", lambda b: b[:-48])):
        with changed(long.index(key), transform):
            test(fault, long, "session", key, code=6)
            if fault == "earliest_entry":
                rejected("earliest_entry_chat")
    latest = long.state/(tasks[-1]+".bolt")
    first = long.state/(tasks[0]+".bolt")
    with changed(latest, lambda b: b[:-1]):
        test("task_torn", long, "session", key, code=6)
        rejected("task_torn_chat")
    with changed(latest, lambda _: first.read_bytes()):
        test("task_substituted", long, "session", key, code=6)
    with changed(first, lambda b: b[:-1]):
        # The latest control state remains readable, but a full audit must reject.
        test("earliest_task_torn_latest", long, "session", key)
        test("earliest_task_torn_audit", long, "session", key, "--audit", code=6)
    for case, expected in controls(ordered, key, tasks).items():
        require(actual.get(case) == expected, f"Wrong failure diagnostics or disclosure in {case}")
    return actual


def host():
    return dict(kernel=platform.release(), machine=platform.machine(), python=platform.python_version(),
                cpus=sorted(os.sched_getaffinity(0)), quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                model=next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text()
                           .splitlines() if line.startswith("model name")))


def capture(binary, scratch, workers, smoke):
    require(__debug__ and platform.system() == "Linux" and platform.machine() == "x86_64",
            "Use Linux x86-64 and Python without -O")
    require("BOLT_MANAGED_POLICY" not in os.environ, "Requires an unmanaged disposable test environment")
    require(1 <= workers <= 8, "Use one to eight setup workers")
    config = protocol(smoke)
    exe = scratch/"controller"
    shutil.copyfile(binary, exe)
    require(sha(exe) == BUILD["sha256"], "Expected frozen d893691 Linux release")
    exe.chmod(0o500)
    version = subprocess.run([exe, "--version"], cwd=scratch, env=named.clean_env(scratch),
                             input=b"", capture_output=True, timeout=5, check=True)
    require(version.stdout == (BUILD["version"] + "\n").encode() and not version.stderr, "Wrong release")
    machine = host()
    prior.machine(machine, True)
    start = now()
    small = Store(exe, scratch/"page")
    ordered = small.populate(config["sessions"], workers)
    long = Store(exe, scratch/"history")
    key, tasks, appends = long.history(config["turns"])

    def inventory():
        small.unchanged()
        long.unchanged()
        return dict(page=nav.inventory(small.state, ordered), history=long.snapshot(key, tasks),
                    ids=digest([ordered, key, tasks]))

    initial = inventory()
    setup_ns = now() - start
    want = outputs(ordered, key, tasks)

    def trial(n, order):
        return dict(trial=n, order=order, arms={a: measure(a, small, long, key, want[a]) for a in order})

    plan = schedule(config["cycles"])
    warmup = trial(*next(plan))
    before = nav.environment()
    start = now()
    samples = [trial(*step) for step in plan]
    measured_ns = now() - start
    after = nav.environment()
    require(inventory() == initial, "History changed during trials")
    results = challenge(small, long, ordered, key, tasks)
    final = inventory()
    require(sha(exe) == BUILD["sha256"] and set(scratch.iterdir()) == {exe, small.root, long.root},
            "Unexpected change in scratch directory")
    return dict(protocol=config, host=machine, before=before, after=after, workers=workers, setup_ns=setup_ns,
                ordered=ordered, session=key, tasks=tasks, append_ns=appends, initial=initial, final=final,
                warmup=warmup, measured_ns=measured_ns, samples=samples, controls=results, summary=summary(samples))


def positive(x):
    return type(x) is int and x > 0


def audit_store(r, config):
    ordered, key, tasks = r["ordered"], r["session"], r["tasks"]
    require(type(ordered) is list and len(ordered) == config["sessions"] and
            all(type(pair) is list and len(pair) == 2 for pair in ordered) and
            type(tasks) is list and len(tasks) == config["turns"], "Wrong synthetic cohort")
    ids = [key, *tasks, *(item for pair in ordered for item in pair)]
    require(all(type(x) is str and re.fullmatch("[a-f0-9]{32}", x) for x in ids)
            and len(set(ids)) == len(ids), "Invalid or repeated ID")
    require(positive(r["workers"]) and r["workers"] <= 8 and positive(r["setup_ns"]) and
            type(r["append_ns"]) is list and len(r["append_ns"]) == len(tasks) and
            all(positive(t) for t in r["append_ns"]) and sum(r["append_ns"]) < r["setup_ns"],
            "Bad fixture timings")

    initial = r["initial"]
    prior.fields(initial, "page history ids")
    prior.fields(initial["page"], "files bytes sha256 source_sha256 project_empty")
    prior.fields(initial["history"], "files bytes sha256 checkpoint")
    checkpoint = initial["history"]["checkpoint"]
    prior.fields(checkpoint, "bytes sha256")
    require(encode(initial) == encode(r["final"]) and initial["ids"] == digest([ordered, key, tasks]) and
            initial["page"]["project_empty"] is True and initial["page"]["source_sha256"] ==
            hashlib.sha256(named.SOURCE).hexdigest() and positive(checkpoint["bytes"]) and
            checkpoint["bytes"] == 72 + 48*len(tasks) and re.fullmatch("[a-f0-9]{64}", checkpoint["sha256"]),
            "Incorrect checkpoint or changed store")
    for name, count, minimum in (("page", 2*len(ordered), 120*len(ordered)),
                                 ("history", len(tasks)+1, checkpoint["bytes"])):
        state = initial[name]
        require(positive(state["files"]) and state["files"] == count and positive(state["bytes"]) and
                state["bytes"] > minimum and re.fullmatch("[a-f0-9]{64}", state["sha256"]),
                "Bad store inventory")
    require(encode(r["controls"]) == encode(controls(ordered, key, tasks)), "Missing or invalid control")
    return outputs(ordered, key, tasks)


def audit(r, smoke=False):
    prior.fields(r, "protocol host before after workers setup_ns ordered session tasks append_ns initial "
                 "final warmup measured_ns samples controls summary")
    config = protocol(smoke)
    require(encode(r["protocol"]) == encode(config), "Wrong scope, binary or benchmark drivers")
    prior.machine(r["host"], True)
    prior.observations(r, "before", "after")
    require(r["after"]["time_ns"] > r["before"]["time_ns"], "Invalid observation interval")
    want = audit_store(r, config)
    require(type(r["samples"]) is list and len(r["samples"]) == config["cycles"], "Wrong trial count")
    for (n, order), row in zip(schedule(config["cycles"]), [r["warmup"], *r["samples"]], strict=True):
        prior.fields(row, "trial order arms")
        require(type(row["trial"]) is int and row["trial"] == n and row["order"] == order,
                "Incorrect trial order")
        prior.fields(row["arms"], " ".join(ARMS))
        for a, sample in row["arms"].items():
            prior.fields(sample, "wall_ns user_us system_us cpu_us output" + (" edit" if a == "prompt" else ""))
            require(positive(sample["wall_ns"]) and sample["wall_ns"] <= LIMIT * 10**9 and
                    positive(sample["cpu_us"]) and all(type(sample[k]) is int and sample[k] >= 0
                                                        for k in ("user_us", "system_us")) and
                    sample["cpu_us"] == sample["user_us"] + sample["system_us"], "Invalid counters")
            require(encode(sample["output"]) == encode(proof(want[a])) and
                    (a != "prompt" or encode(sample["edit"]) == encode(proof(ECHO + CLEAR))),
                    f"Invalid {a} evidence")
    total = sum(a["wall_ns"] for s in r["samples"] for a in s["arms"].values())
    require(positive(r["measured_ns"]) and total <= r["measured_ns"], "Impossible measurement interval")
    stats = summary(r["samples"])
    require(encode(r["summary"]) == encode(stats), "Wrong summary")
    return dict(smoke=smoke, summary=stats, p95_below_target=None if smoke else
                {a: stats[a]["wall_ns"]["p95"] < limit for a, limit in TARGET_NS.items()})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary", type=Path, help="Frozen d893691 Linux executable for capture only")
    p.add_argument("--workers", type=int, help="Concurrent setup workers (default 3)")
    p.add_argument("--smoke", action="store_true", help="Separate tiny fixture, excluded from performance gates")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path, help="Write a new report after capture and validation")
    group.add_argument("--audit", type=Path, help="Replay a report without running Bolt")
    opts = p.parse_args()
    try:
        if opts.audit:
            require(opts.binary is None and opts.workers is None, "Offline replay takes no executable or workers")
            require(stat.S_ISREG(opts.audit.lstat().st_mode), "Expected regular report")
            result = audit(nav.read_report(opts.audit), opts.smoke)
        else:
            require(opts.binary and opts.binary.is_file(), "Supply --binary for capture")
            require(not os.path.lexists(opts.out) and opts.out.parent.is_dir(), "Choose a new report path")
            with tempfile.TemporaryDirectory(prefix="bolt-recovery10-", dir="/tmp") as temp:
                report = capture(opts.binary, Path(temp), 3 if opts.workers is None else opts.workers, opts.smoke)
            result = audit(report, opts.smoke)
            wire = encode(dict(report, sha256=digest(report))) + b"\n"
            require(len(wire) <= 2*1024*1024, "Oversized report")
            with os.fdopen(os.open(opts.out, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600), "wb") as f:
                f.write(wire)
        print(json.dumps(result, sort_keys=True))
    except (OSError, ValueError, TypeError, KeyError, IndexError, RecursionError, OverflowError,
            AssertionError, struct.error, subprocess.SubprocessError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
