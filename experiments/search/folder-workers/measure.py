#!/usr/bin/env python3
"""Time real local folder queries and reject any drift in evidence or resource accounting."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
from statistics import median
import sys
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1] / "folder"))
import paired as fixture
from paired import N, SIZE, START, authorize, case, current, encode, lines, records, require, terminal

ARMS = ("standard", "workers")
SEED = 612711
CORES = [0, 1, 2, 3]
SCHEMA = "bolt.folder-workers/1"


def schedule(n):
    require(type(n) is int and 1 <= n <= 200, "Invalid round count")
    choices = [i % 2 for i in range(n)]
    random.Random(SEED).shuffle(choices)
    return [ARMS, *(ARMS[::-1] if i else ARMS for i in choices)]


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def fingerprint():
    return dict(fixture.source(), experiment=case.sha(HERE))


def counters(pid):
    # The thread group's /proc stat includes user and kernel work from
    # threads that have already exited. Main-thread schedstat misses it.
    proc = Path("/proc") / str(pid)
    stats = (proc / "stat").read_text().rsplit(")", 1)[1].split()
    return int(stats[11]) + int(stats[12])


def settled(pid):
    proc = Path("/proc") / str(pid)
    return dict(**fixture.memory(pid), threads=len(list((proc / "task").iterdir())),
                descriptors=len(list((proc / "fd").iterdir())))


def plan(arm, i, step, folder):
    cmd, expected = fixture.question(i, step, folder)
    if arm == "workers":
        cmd = cmd.replace("/find-all ", "/find-all --parallel ", 1)
        checked = N if step == 0 else 0
        expected.insert(1, f"Parallel · {N} files searched · {checked} rechecked")
    return cmd, expected


def submit(chat, folder, i, step, arm):
    cmd, expected = plan(arm, i, step, folder)
    keys = (cmd + "\r").encode()
    pid = chat.child.pid
    before = counters(pid)
    start = time.monotonic_ns()
    raw = chat.step(keys, START)
    elapsed = time.monotonic_ns() - start
    ticks = counters(pid) - before
    visible = lines(raw.partition(START)[0])
    require(visible == [cmd, *expected], f"Unexpected {arm} response {visible[-10:]!r}")
    return dict(wall_ns=elapsed, cpu_ticks=ticks,
                response=digest(plan(arm, i, step, "FOLDER")))


def trial(chat, folder, i, arm):
    chat.prompt("/status", None)
    rows = [submit(chat, folder, i, j, arm) for j in (0, 1)]
    return dict(arm=arm, trial=i, queries=rows, **settled(chat.child.pid))


def capture(binary, path, n):
    require(sys.flags.isolated and sys.dont_write_bytecode and sys.flags.no_site and __debug__,
            "Use python3 -ISB")
    require(sorted(os.sched_getaffinity(0)) == CORES, "Assign CPUs 0–3")
    os.umask(0o077)
    order = schedule(n)
    head = dict(schema=SCHEMA, inputs=fingerprint(), binary=case.sha(binary), n=n, seed=SEED,
                files=N, file_bytes=SIZE, host=platform.machine(), kernel=platform.release(),
                processor=next(r.split(": ", 1)[1] for r in Path("/proc/cpuinfo").read_text().splitlines()
                               if r.startswith("model name")),
                cpus=CORES, hz=os.sysconf("SC_CLK_TCK"), quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                inference=False, start=int(time.time()))
    with path.open("xb") as store:
        chain = hashlib.sha256()

        def emit(row):
            raw = encode(row)
            store.write(raw)
            store.flush()
            chain.update(raw)

        def outer(exe, root, env, _):
            folder = root / "suite"
            fixture.make(folder)

            def inner(other, second, env2, _):
                with terminal(exe, root, env) as first, terminal(other, second, env2) as last:
                    clients = dict(zip(ARMS, (first, last), strict=True))
                    for chat in clients.values():
                        authorize(chat, "s")
                    fixture.verify(folder)
                    initial = current()
                    emit(head)
                    for i, pair in enumerate(order):
                        for arm in pair:
                            emit(trial(clients[arm], folder, i, arm))
                        if i % 10 == 0:
                            print(i, "of", n, "paired", flush=True)
                    final = current()
                fixture.verify(folder)
                require(not records(root) and not records(second), "Unwanted model request")
                return dict(throttled=final["nr_throttled"] - initial["nr_throttled"])

            result = case.run(exe, False, check=inner)
            return dict(throttled=result["throttled"])

        checked = case.run(binary, False, check=outer)
        require(head["inputs"] == fingerprint() and head["binary"] == case.sha(binary), "Changed inputs")
        emit(dict(sha256=chain.hexdigest(), throttled=checked["throttled"], finish=int(time.time()),
                  model_calls=0, originals_unchanged=True))


def integer(value, low=0):
    return type(value) is int and value >= low


def audit(path):
    require(path.stat().st_size < 512 * 1024, "Oversized observations")
    raw = path.read_bytes()
    rows = list(map(json.loads, raw.splitlines()))
    require(len(rows) >= 6 and raw == b"".join(map(encode, rows)), "Incomplete or noncanonical observations")
    head, *trials, end = rows
    require(end["sha256"] == hashlib.sha256(raw[:-len(encode(end))]).hexdigest(), "Changed observations")
    require(head["schema"] == SCHEMA and head["inputs"] == fingerprint()
            and (head["files"], head["file_bytes"], head["seed"]) == (N, SIZE, SEED)
            and head["cpus"] == CORES and head["host"] == "x86_64" and head["inference"] is False
            and integer(head["hz"], 1) and len(bytes.fromhex(head["binary"])) == 32
            and integer(end["throttled"]) and end["model_calls"] == 0
            and end["originals_unchanged"] is True and end["finish"] >= head["start"], "Wrong experiment")
    n = head["n"]
    require([(r["trial"], r["arm"]) for r in trials] ==
            [(i, a) for i, pair in enumerate(schedule(n)) for a in pair], "Missing or reordered trials")
    for row in trials:
        require(len(row["queries"]) == 2 and integer(row["pss_kib"], 1) and integer(row["hwm_kib"], 1)
                and integer(row["threads"], 1) and integer(row["descriptors"], 1)
                and all(integer(q["wall_ns"], 1) and integer(q["cpu_ticks"])
                        and q["response"] == digest(plan(row["arm"], row["trial"], j, "FOLDER"))
                        for j, q in enumerate(row["queries"])), "Invalid measurement")
    groups = {arm: [r for r in trials[2:] if r["arm"] == arm] for arm in ARMS}
    output = dict(binary=head["binary"], n=n, hz=head["hz"], throttled=end["throttled"])

    def stats(values, scale=1):
        return [round(x / scale, 3) for x in (median(values), sorted(values)[(95 * n - 1) // 100])]

    for label, steps in (("first", [0]), ("second", [1]), ("both", [0, 1])):
        times = [[sum(row["queries"][j]["wall_ns"] for j in steps) for row in group]
                 for group in groups.values()]
        pairs = [b/a for a, b in zip(*times, strict=True)]
        output[label] = dict(ms=list(map(lambda x: stats(x, 1e6), times)),
                             ratio=round(median(pairs), 5), wins=sum(x < 1 for x in pairs))
    for arm, group in groups.items():
        output[arm] = dict(cpu_ms=stats([sum(q["cpu_ticks"] for q in r["queries"]) for r in group],
                                       head["hz"] / 1000),
                           pss_kib=stats([r["pss_kib"] for r in group]),
                           peak_kib=max(r["hwm_kib"] for r in group),
                           threads=sorted({r["threads"] for r in group}),
                           descriptors=sorted({r["descriptors"] for r in group}))
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--capture", type=Path)
    where.add_argument("--audit", type=Path)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--rounds", type=int, default=100)
    args = parser.parse_args()
    if args.capture:
        require(args.binary is not None, "Supply a trusted executable")
        capture(args.binary.resolve(strict=True), args.capture, args.rounds)
    print(json.dumps(audit(args.capture or args.audit), indent=2))
