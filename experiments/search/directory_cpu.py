#!/usr/bin/env python3
"""Linux. Run from Bolt root. Fresh --context . at fixed bytes, including single-file directory.
Linux wait4 charges user/system time to the child, not to Python. No strace or perf.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import resource
import struct
import sys
import tempfile
sys.path.insert(0, str(Path.cwd() / "scripts"))
from bench_find_all import targets
from bench_lookups import fixture
from bench_tree import describe, digest, native
from compare import distribution, environment, require, sha
from search_fixtures import clean_env, record

SEED = 0x3C2815A0
SIZES = (1, 1024, 8192)
KIB = 4096


def reference(folder, count):
    def mark(tag, filename, obj):
        s = obj.lstat()
        b = filename.encode()
        h.update(tag + struct.pack("<Q", len(b)) + b +
                 struct.pack("<QQI", s.st_dev, s.st_ino, s.st_mode & 0o7777))
    h = hashlib.sha256(b"bolt.live-scan/1")
    all_bytes = hashlib.sha256()
    mark(b"r", ".", folder)
    mark(b"d", ".", folder)
    for file in sorted(folder.iterdir()):
        mark(b"f", file.name, file)
        body = file.read_bytes()
        h.update(struct.pack("<Q", len(body)))
        h.update(body)
        all_bytes.update(body)
    h.update(struct.pack("<Q", 0))
    rows = []
    for q, t in targets(KIB, count).items():
        hits = [] if t is None else [dict(path=t[0], line=t[1], byte=t[2], excerpt=t[3])]
        rows.append(dict(query=q, hits=hits, truncated=False, matches=len(hits)))
    return dict(schema="bolt.scan/1", scope=".", directory=True, revision=h.hexdigest(),
                view="live, rechecked", files=count, bytes=KIB*1024, omitted=0,
                host_changes=False, model_calls=0, results=rows), all_bytes.hexdigest()


def measure(exe, folder, env, state, result):
    args = ["--json", "--no-history", "--state", str(state), "search", "--context", ".",
            *[entry["query"] for entry in result["results"]]]
    start = resource.getrusage(resource.RUSAGE_CHILDREN)
    response, wall_ns = native(exe, args, folder, env)
    end = resource.getrusage(resource.RUSAGE_CHILDREN)
    event = json.loads(response)
    require(event["schema"]=="bolt.event/1" and event["event"]=="terminal" and
            event["status"]=="answered" and event["exit"]==0 and event["seq"]==1,
            "unexpected command")
    raw = event["result"]
    observed = raw.pop("observed_us")
    recheck = raw.pop("recheck_us")
    require(raw == result and observed > 0 and recheck > 0, (raw, result))
    return dict(wall_ns=wall_ns, user_us=round((end.ru_utime-start.ru_utime)*1e6),
                system_us=round((end.ru_stime-start.ru_stime)*1e6),
                observed_us=observed, recheck_us=recheck, revision=raw["revision"])


def run(exe, reps, root, out):
    env = clean_env(root)
    state = root / "state"
    binary = describe(exe, env, root)
    tables = {}
    for count in SIZES:
        folder = root / str(count)
        folder.mkdir()
        fixture(KIB, count, folder)
        tables[count] = reference(folder, count)
    bodies = {d for _, d in tables.values()}
    require(len(bodies) == 1, "different source bytes")
    record(out, dict(schema="bolt.directory-cpu/1", binary=binary, seed=SEED,
                     affinity=sorted(os.sched_getaffinity(0)), repeats=reps, kib=KIB,
                     inputs=tables, script=sha(Path(__file__)), initial=environment()))
    order = random.Random(SEED)
    rows = {n: [] for n in SIZES}
    for trial in range(reps + 1):
        for count in order.sample(SIZES, len(SIZES)):
            r = measure(exe, root/str(count), env, state, tables[count][0])
            record(out, dict(trial=trial, files=count, **r))
            if trial:
                rows[count].append(r)
    for n in SIZES:
        require(reference(root/str(n), n) == tables[n], "input changed")
    require(digest(exe)==binary["sha256"] and not state.exists(), "binary or history changed")
    summary = {n:{field:distribution([r[field] for r in samples]) for field in (
              "wall_ns","system_us","user_us","observed_us","recheck_us")}
              for n,samples in rows.items()}
    record(out, dict(summary=summary, final=environment()))
    print(json.dumps(summary))


if __name__ == "__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("bh", type=Path)
    cli.add_argument("--cycles", type=int, default=100)
    cli.add_argument("--out", type=Path, required=True)
    a=cli.parse_args()
    require(1 <= a.cycles <= 500 and sys.platform=="linux","invalid profile")
    with tempfile.TemporaryDirectory() as d, a.out.open("x") as f:
        run(a.bh.resolve(strict=True), a.cycles, Path(d), f)
