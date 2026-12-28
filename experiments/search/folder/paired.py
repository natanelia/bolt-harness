#!/usr/bin/env python3
"""Measure two adjacent searches through live PTYs, once per arm in balanced order."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import statistics
import sys
import time

HERE = Path(__file__).resolve()
SCRIPTS = HERE.parents[3] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import check_sandbox as case
from check_sandbox import START, authorize, lines, records, require, terminal

N = 8192
SIZE = 512
SEED = 359812
TAGS = ("twice", "reuse")


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def schedule(rounds):
    result = [i % 2 for i in range(rounds)]
    random.Random(SEED).shuffle(result)
    return [TAGS if i == 0 else TAGS[::-1] for i in result]


def make(folder):
    folder.mkdir(mode=0o700)
    for n in range(N):
        body = f"# source {n:04}\nVALUE = 'ID{n:04}'\n#".encode()
        (folder / f"f{n:04}.py").write_bytes(body.ljust(SIZE-1, b"_") + b"\n")


def verify(folder):
    require(len(list(folder.iterdir())) == N, "Changed file count")
    for n in range(N):
        body = f"# source {n:04}\nVALUE = 'ID{n:04}'\n#".encode()
        require((folder / f"f{n:04}.py").read_bytes() == body.ljust(SIZE-1, b"_") + b"\n", "Source changed")


def question(i, step, folder):
    indices = [(127 * i + 73 * step + n) % N for n in (1, 4368)]
    words = [f"ID{x:04}" for x in indices] + ["absent"]
    cmd = f"/find-all @{folder} " + json.dumps(words, separators=(",", ":"))
    expected = [f"Local · {folder} · {N} files · 0 omitted · disk"]
    for x in indices:
        expected.extend([f"ID{x:04} · 1 match", f"f{x:04}.py:2 ID{x:04}'"])
    expected.append("absent · 0 matches")
    return cmd, expected


def signature(i, step):
    return hashlib.sha256(encode(question(i, step, "FOLDER"))).hexdigest()


def process(pid):
    return Path("/proc") / str(pid)


def cpu(pid):
    data = (process(pid) / "schedstat").read_text()
    return int(data.split()[0])


def memory(pid):
    def number(filename, key):
        data = (process(pid) / filename).read_text()
        return next(int(row.split()[1]) for row in data.splitlines() if row.startswith(key + ":"))
    return dict(pss_kib=number("smaps_rollup", "Pss"), hwm_kib=number("status", "VmHWM"))


def send(chat, folder, i, step):
    cmd, expected = question(i, step, folder)
    keys = (cmd+"\r").encode()
    before = cpu(chat.child.pid)
    start = time.monotonic_ns()
    raw = chat.step(keys, START)
    wall = time.monotonic_ns() - start
    work = cpu(chat.child.pid) - before
    observed = lines(raw.partition(START)[0])
    require(observed == [cmd, *expected], f"Unexpected search result {observed[-9:]!r}")
    return dict(cpu_ns=work, wall_ns=wall, answer=signature(i, step))


def trial(chat, folder, i, tag):
    # Clear the previous comparison without selecting or reading files.
    chat.prompt("/status", None)
    results = [send(chat, folder, i, step) for step in (0, 1)]
    return dict(round=i, tag=tag, queries=results, **memory(chat.child.pid))


def source():
    return {p.name: case.sha(p) for p in (
        HERE, SCRIPTS/"check_sandbox.py", SCRIPTS/"check_conversation.py", SCRIPTS/"check_statusline.py")}


def current():
    return {k: int(v) for k, v in (s.split() for s in Path("/sys/fs/cgroup/cpu.stat").read_text().splitlines())}


def collect(path, bins, rounds):
    require(sys.platform == "linux" and sys.flags.isolated and sys.dont_write_bytecode and __debug__
            and sorted(os.sched_getaffinity(0)) == [3] and 1 <= rounds <= 200, "Run with -ISB on CPU 3")
    os.umask(0o077)
    fingerprints = {k: case.sha(v) for k, v in bins.items()}
    header = dict(schema="bolt.folder-pair/1", source=source(), binaries=fingerprints, rounds=rounds, seed=SEED,
                  files=N, file_bytes=SIZE, host=platform.uname().machine, kernel=platform.release(), cpu=3,
                  processor=next(r.split(": ", 1)[1] for r in Path("/proc/cpuinfo").read_text().splitlines()
                                 if r.startswith("model name")),
                  quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(), inference=False)
    with path.open("xb") as stream:
        chain = hashlib.sha256()

        def emit(value):
            raw = encode(value)
            stream.write(raw)
            stream.flush()
            chain.update(raw)

        def pair(a, root, env, _guest):
            folder = root / "suite"
            make(folder)

            def inner(b, second, other, _):
                with terminal(a, root, env) as first, terminal(b, second, other) as last:
                    clients = dict(zip(TAGS, (first, last), strict=True))
                    for chat in clients.values():
                        authorize(chat, "s")
                    verify(folder)
                    before = current()
                    emit(header)
                    for i, order in enumerate([TAGS, *schedule(rounds)]):
                        for label in order:
                            emit(trial(clients[label], folder, i, label))
                        if i % 10 == 0:
                            print(i, "of", rounds, "paired", flush=True)
                    after = current()
                    require(not records(root) and not records(second), "Unexpected model request")
                verify(folder)
                return dict(periods=after["nr_throttled"] - before["nr_throttled"])

            report = case.run(bins[TAGS[1]], False, check=inner)
            return dict(periods=report["periods"])

        report = case.run(bins[TAGS[0]], False, check=pair)
        require(source() == header["source"] and fingerprints == {k: case.sha(v) for k, v in bins.items()},
                "Input changed during run")
        emit(dict(sha256=chain.hexdigest(), throttled_periods=report["periods"]))


def audit(path):
    raw = path.read_bytes()
    require(len(raw) < 512*1024, "Oversized file")
    rows = list(map(json.loads, raw.splitlines()))
    header = rows.pop(0)
    end = rows.pop()
    require(raw == b"".join(map(encode, [header, *rows, end]))
            and end["sha256"] == hashlib.sha256(raw[:-len(encode(end))]).hexdigest(), "Changed observations")
    n = header["rounds"]
    require(header["schema"] == "bolt.folder-pair/1" and header["source"] == source()
            and (header["files"], header["file_bytes"], header["seed"]) == (N, SIZE, SEED)
            and set(header["binaries"]) == set(TAGS) and header["inference"] is False
            and 1 <= n <= 200 and len(rows) == 2*(n+1), "Wrong experiment")
    require([(x["round"],x["tag"]) for x in rows] ==
            [(i, s) for i, arms in enumerate([TAGS,*schedule(n)]) for s in arms], "Unbalanced order or missing result")
    for r in rows:
        require(len(r["queries"]) == 2 and 0 < r["pss_kib"] <= r["hwm_kib"]
                and all(q["cpu_ns"] > 0 and q["wall_ns"] > 0 and q["answer"] == signature(r["round"], j)
                        for j,q in enumerate(r["queries"])), "Invalid measurement")
    out = dict(binaries=header["binaries"], n=n, throttled_periods=end["throttled_periods"])
    data = {k: [r for r in rows[2:] if r["tag"] == k] for k in TAGS}

    def percent(values, scale=1e6):
        return [round(v/scale, 3) for v in (statistics.median(values), sorted(values)[(95*n-1)//100])]

    for tag, group in data.items():
        out[tag] = {k: percent([r[k] for r in group], 1) for k in ("pss_kib","hwm_kib")}
    for name, stages in (("first", [0]), ("repeat", [1]), ("both", [0, 1])):
        for metric in ("wall_ns", "cpu_ns"):
            series = [[sum(r["queries"][j][metric] for j in stages) for r in data[k]] for k in TAGS]
            for tag, values in zip(TAGS, series, strict=True):
                out[tag][name + "_" + metric[:-2] + "ms"] = percent(values)
            if metric == "wall_ns":
                ratios = [b/a for a, b in zip(*series, strict=True)]
                out[name] = dict(paired_multiplier_p50=round(statistics.median(ratios), 4),
                                 faster=sum(v < 1 for v in ratios))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    dst = parser.add_mutually_exclusive_group(required=True)
    dst.add_argument("--capture", type=Path)
    dst.add_argument("--audit", type=Path)
    parser.add_argument("--rounds", type=int, default=100)
    parser.add_argument("--twice", type=Path)
    parser.add_argument("--reuse", type=Path)
    args = parser.parse_args()
    if args.capture:
        bins = {k: getattr(args, k).resolve(strict=True) for k in TAGS}
        collect(args.capture, bins, args.rounds)
    print(json.dumps(audit(args.capture or args.audit), sort_keys=True))


if __name__ == "__main__":
    main()
