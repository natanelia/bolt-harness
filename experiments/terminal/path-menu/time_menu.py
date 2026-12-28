#!/usr/bin/env python3
"""Clock actual keypad input until Bolt redraws a usable choice or echoes the next edit."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import re
import select
from statistics import median
import sys
import time

HERE = Path(__file__).resolve()
SEARCH = HERE.parents[2] / "search"
sys.path.insert(0, str(SEARCH / "folder-workers"))
import measure as lab
from measure import authorize, case, counters, encode, fixture, lines, records, require, settled, terminal

CPU = 3
SEED = 120290
METRICS = ("small", "all", "single", "typing")
ARMS = ("first", "candidate")
SCHEMA = "bolt.path-menu/1"


def dependencies():
    return dict(lab.fingerprint(), timing=case.sha(HERE))


def order(rounds, labels):
    require(labels in (ARMS, ARMS[:1]) and type(rounds) is int and 1 <= rounds <= 200, "Unknown trial")
    rng = random.Random(SEED)
    flips = [i % 2 for i in range(rounds)]
    rng.shuffle(flips)
    return [labels, *(labels[::-1] if b else labels for b in flips)]


def send(chat, keys):
    require(os.write(chat.fd, keys) == len(keys), "Lost input")


def wait_for(chat, token):
    deadline = time.monotonic() + 4
    received = bytearray()
    while True:
        left = deadline - time.monotonic()
        require(left > 0 and select.select([chat.fd], [], [], left)[0],
                f"Missing {token!r} at prompt, last bytes {received[-200:]!r}")
        chunk = os.read(chat.fd, 8192)
        require(chunk and len(received) < 32768 and chat.child.poll() is None, "Missing or unbounded editor output")
        received.extend(chunk)
        if token in received and re.search(rb"\r\x1b\[\d+C$", received):
            return bytes(received)


def inputs(folder, i):
    target = f"f{(83*i + 731) % fixture.N:04}.py"
    return (
        (f"Read @{folder.parent}/other/ra", ["rate.py"], False),
        (f"Read @{folder}/f", [f"f{x:04}.py" for x in range(5)], True),
        (f"Read @{folder}/{target[:-1]}", [target], False),
        (f"Read @{folder}/f", [], False),
    )


def timed(chat, folder, i):
    times = {}
    for label, (draft, names, more) in zip(METRICS, inputs(folder, i), strict=True):
        send(chat, b"\x15" + draft.encode())
        wait_for(chat, draft.encode())
        if names:
            token = ("Type more to narrow" if more else "Tab fill").encode()
            start = time.monotonic_ns()
            send(chat, b"\t")
        else:
            token = (draft+"x").encode()
            send(chat, b"\t")
            start = time.monotonic_ns()
            send(chat, b"x")
        raw = wait_for(chat, token)
        times[label] = time.monotonic_ns() - start
        require(case.START not in raw and b"Lookup busy" not in raw, "Unwanted submit or overlapping worker")
        visible = lines(raw)
        if names:
            # A transient loading row can precede the complete menu.
            first = "› " + names[0]
            require(first in visible and visible[visible.index(first):-1] == [first, *names[1:]]
                    and token.decode() in visible[-1], f"Missing or unordered names {visible[-8:]!r}")
        else:
            require(token.decode() in " ".join(visible)
                    and b"f0000.py" not in raw[raw.rindex(token):], "A stale reply followed the edit")
    return times


def trial(chat, folder, i, arm):
    pid = chat.child.pid
    tick = counters(pid)
    times = timed(chat, folder, i)
    # The test samples retained state after a quiet 30 ms dwell. Do not add
    # this to any response time. A late editor update is a failure.
    time.sleep(.03)
    require(not select.select([chat.fd], [], [], 0)[0], "Late display after pending input")
    return dict(arm=arm, trial=i, ns=times, ticks=counters(pid)-tick, **settled(pid))


def capture(path, bins, n):
    require(__debug__ and sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
            and sorted(os.sched_getaffinity(0)) == [CPU], "Use python3 -ISB on CPU 3")
    os.umask(0o077)
    ids = {k: case.sha(v) for k, v in bins.items()}
    head = dict(schema=SCHEMA, source=dependencies(), binaries=ids, rounds=n, time=int(time.time()), seed=SEED,
                host=platform.machine(), kernel=platform.release(), cpu=CPU, hz=os.sysconf("SC_CLK_TCK"),
                processor=next(v.split(": ", 1)[-1] for v in Path("/proc/cpuinfo").read_text().splitlines()
                               if v.startswith("model name")),
                quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(), small=1, large=fixture.N,
                model_calls=0, cache="warm", dwell_ms=30, width=114)
    schedule = order(n, tuple(bins))
    with path.open("xb") as out:
        chain = hashlib.sha256()

        def emit(data):
            raw = encode(data)
            out.write(raw)
            out.flush()
            chain.update(raw)

        def outer(binary, root, env, _):
            folder = root / "suite"
            fixture.make(folder)

            def run(clients):
                for c in clients.values():
                    authorize(c, "s")
                fixture.verify(folder)
                before = lab.current()
                emit(head)
                for i, labels in enumerate(schedule):
                    for label in labels:
                        emit(trial(clients[label], folder, i, label))
                after = lab.current()
                fixture.verify(folder)
                return dict(throttled=after["nr_throttled"] - before["nr_throttled"])

            def inner(other, second, env2, _):
                with terminal(other, second, env2) as b:
                    info = run(dict(first=a, candidate=b))
                require(not records(second), "A menu started a request")
                return info

            with terminal(binary, root, env) as a:
                if "candidate" in bins:
                    info = case.run(bins["candidate"], False, check=inner)
                else:
                    info = run(dict(first=a))
            require(not records(root), "A menu started a request")
            return dict(throttled=info["throttled"])

        final = case.run(bins["first"], False, check=outer)
        require(ids == {k: case.sha(v) for k, v in bins.items()}
                and head["source"] == dependencies(), "Inputs changed")
        emit(dict(sha256=chain.hexdigest(), throttled=final["throttled"],
                  originals_unchanged=True, end=int(time.time())))


def audit(path):
    require(path.stat().st_size < 256 * 1024, "Observations too large")
    raw = path.read_bytes()
    data = list(map(json.loads, raw.splitlines()))
    require(len(data) >= 4 and raw == b"".join(map(encode, data)), "Incomplete or noncanonical recording")
    head, *rows, end = data
    require(end["sha256"] == hashlib.sha256(raw[:-len(encode(end))]).hexdigest()
            and end["originals_unchanged"] is True and lab.integer(end["throttled"])
            and end["end"] >= head["time"], "Invalid result")
    n = head["rounds"]
    arms = ARMS if set(head["binaries"]) == set(ARMS) else ARMS[:1]
    require(head["schema"] == SCHEMA and head["source"] == dependencies()
            and set(head["binaries"]) == set(arms) and len(set(head["binaries"].values())) == len(arms)
            and all(len(bytes.fromhex(h)) == 32 for h in head["binaries"].values())
            and head["host"] == "x86_64" and lab.integer(head["hz"], 1)
            and (head["small"], head["large"], head["seed"], head["cpu"], head["width"],
                 head["cache"], head["model_calls"], head["dwell_ms"]) ==
            (1, fixture.N, SEED, CPU, 114, "warm", 0, 30), "Wrong fixture")
    require([(r["trial"], r["arm"]) for r in rows] ==
            [(i, v) for i, labels in enumerate(order(n, arms)) for v in labels], "Missing or reordered run")
    groups = {k: [] for k in arms}
    for r in rows:
        require(set(r["ns"]) == set(METRICS) and all(lab.integer(v, 1) for v in r["ns"].values())
                and lab.integer(r["ticks"]) and all(lab.integer(r[v], 1)
                    for v in ("threads", "descriptors", "pss_kib", "hwm_kib")), "Invalid measure")
        if r["trial"]:
            groups[r["arm"]].append(r)

    def stats(v, scale=1):
        return [round(x/scale, 3) for x in (median(v), sorted(v)[(95*n-1)//100])]

    result = dict(n=n, throttled=end["throttled"], binaries=head["binaries"])
    for field in METRICS:
        series = [[r["ns"][field] for r in group] for group in groups.values()]
        result[field] = dict(ms=[stats(v, 1e6) for v in series])
        if len(series) == 2:
            ratios = [b/a for a, b in zip(*series, strict=True)]
            result[field].update(ratio=round(median(ratios), 4), wins=sum(x < 1 for x in ratios))
    for k, group in groups.items():
        result[k] = dict(total_cpu_ms=sum(r["ticks"] for r in group)*1000/head["hz"],
                         pss_kib=stats([r["pss_kib"] for r in group]),
                         hwm_kib=max(r["hwm_kib"] for r in group),
                         threads=sorted({r["threads"] for r in group}),
                         descriptors=sorted({r["descriptors"] for r in group}))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    destination = parser.add_mutually_exclusive_group(required=True)
    destination.add_argument("--capture", type=Path)
    destination.add_argument("--audit", type=Path)
    parser.add_argument("--first", type=Path)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--rounds", type=int, default=100)
    args = parser.parse_args()
    if args.capture:
        require(args.first is not None, "Specify the first trusted release executable")
        bins = dict(first=args.first.resolve(strict=True))
        if args.candidate:
            bins["candidate"] = args.candidate.resolve(strict=True)
        capture(args.capture, bins, args.rounds)
    print(json.dumps(audit(args.capture or args.audit), sort_keys=True))
