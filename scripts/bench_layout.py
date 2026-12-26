#!/usr/bin/env python3
"""Measure a fresh Bolt terminal and a separate, independently reviewed local citation on Linux."""
import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import random
import re
import shutil
import tempfile
from time import monotonic_ns
from unittest.mock import patch

import bench_residency
from bench_residency import measure as rollup
from bench_churn import child_snapshot
from check_chat import PLAIN, receive, terminal
from check_evidence import digest
from citation_pairs import expected
from compare import distribution, environment, require, sha, tree
from search_fixtures import HIT, LINE, LINE_BYTES, inputs, record

LEGACY = "bolt.layout/1"
SCHEMA = "bolt.layout/2"
SEED = 672314
ARMS = ("control", "trial")
STAGES = ("prompt", "preview", "ready", "cited")
BODY = b"def charge(quantity, rate):\n    return quantity * rate\n"


def placements(cycles, copies):
    rng = random.Random(SEED)
    for cycle in range(cycles + 1):
        for arm in rng.sample(ARMS, len(ARMS)):
            yield cycle, arm, cycle % copies


def snapshot(process, counters=child_snapshot):
    # Only sample this trial’s child. Keep aggregate counters, no addresses or paths.
    item = counters(process)
    exe = Path(process.args[0]).stat()
    classes = defaultdict(int)
    category = None
    for line in Path("/proc", str(process.pid), "smaps").read_text().splitlines():
        if re.match(r"^[0-9a-f]+-[0-9a-f]+ ", line):
            _, flags, _, device, inode, *_ = line.split()
            major, minor = (int(n, 16) for n in device.split(":"))
            main = int(inode) == exe.st_ino and os.makedev(major, minor) == exe.st_dev
            category = ("text" if "x" in flags else "data") if main else "other"
        elif line.startswith("Pss:"):
            _, value, unit = line.split()
            require(category and unit == "kB", "Unknown mapping accounting")
            classes[category] += int(value)
    require(process.poll() is None and classes["text"] > 0 and classes["data"] > 0,
            "Child exited or executable mappings unavailable")
    # A waiting controller can finish setting up a worker after flushing the
    # prompt. Count both boundaries and always report the closing rollup.
    item["initial_pss"] = item["Pss"]
    item.update(rollup(process))
    item.update(text=classes["text"], data=classes["data"], other=classes["other"])
    return item


def visit(exe, root, work, witness):
    with tempfile.TemporaryDirectory(dir=root) as folder:
        state = Path(folder) / "state"
        with terminal(exe, root, ["chat", "-p", "--read", "fee.py", "--state", state, "--bare"]) as (p, fd, start):
            greeting = receive(fd, PLAIN)
            startup = monotonic_ns() - start
            require(b"fee.py" in greeting, "Missing grant")
            prompt = snapshot(p)
            command = b"/view fee.py\r"
            require(os.write(fd, command) == len(command), "Short request")
            preview = receive(fd, PLAIN)
            require(preview.count(BODY.replace(b"\n", b"\r\n")) == 1 and b"live, rechecked" in preview,
                    "Incorrect or unchecked preview")
            after = snapshot(p)
            require(os.write(fd, b"/exit\r") == 6, "Short exit")
    # The existing fixture checks bytes, location, reference and receipt on
    # replay. The timing of this task includes the extra samples, so omit it.
    with patch.object(bench_residency, "measure", snapshot):
        result = bench_residency.sample(exe, root, work, witness)
    return dict(start_ns=startup, prompt=prompt, preview=after, **result)


def measure(executables, cycles, copies, root, output):
    work, bodies, _ = inputs(root, "search")
    witness = expected(bodies, "single")
    (root / "project").mkdir()
    (root / "project/fee.py").write_bytes(BODY)
    hashes = {arm: sha(p) for arm, p in executables.items()}
    # Separate inodes avoid attributing someone else's concurrent mapping to
    # either arm. Rotate copies to expose variation across independent loads.
    programs = {}
    for arm, exe in executables.items():
        for i in range(copies):
            copy = root / f"{arm}-{i}"
            shutil.copyfile(exe, copy)
            copy.chmod(0o500)
            require(sha(copy) == hashes[arm], "Executable copy differs")
            programs[arm, i] = copy
    first = tree(root / "project"), tree(work)
    uname = os.uname()
    with output.open("x", encoding="utf-8") as sink:
        record(sink, dict(schema=SCHEMA, binaries=hashes, seed=SEED, cycles=cycles, copies=copies,
                          platform=[uname.sysname, uname.release, uname.machine],
                          script=sha(Path(__file__)), fixture=hashlib.sha256(BODY).hexdigest(),
                          before=environment(), units="KiB"))
        for cycle, arm, copy in placements(cycles, copies):
            data = visit(programs[arm, copy], root, work, witness)
            record(sink, dict(cycle=cycle, arm=arm, copy=copy, **data))
        require(first == (tree(root / "project"), tree(work)), "Host work changed")
        require(all(sha(p) == hashes[arm] for (arm, _), p in programs.items()), "Changed executable")
        record(sink, dict(after=environment()))


def consistent(x, bracketed):
    # Per-mapping values may round down. A worker entering its wait can also
    # fault in pages between reads. Bound the mapping total by both rollups.
    start = x.get("initial_pss") if bracketed else x["Pss"]
    end = x["Pss"]
    resident = x["text"] + x["data"] + x["other"]
    return (type(start) is int and start > 0 and
            0 < end <= x["Rss"] and 0 <= end - x["Pss_Anon"] - x["Pss_File"] - x["Pss_Shmem"] <= 3
            and min(start, end) - 64 <= resident <= max(start, end) + 64)


def audit(path):
    samples = defaultdict(list)
    tasks, base, checks = set(), set(), defaultdict(set)
    # The independently generated fixture fixes this UTF-8 span in module 59.
    reference = {"path": HIT, "line": LINE, "content": digest("bolt.span/1", LINE_BYTES),
                 "from": 6105, "to": 6105 + len(LINE_BYTES)}
    with path.open("rb") as source:
        head = json.loads(next(source))
        count, copies = head["cycles"], head["copies"]
        require(head["schema"] in (LEGACY, SCHEMA) and head["seed"] == SEED and head["units"] == "KiB"
                and set(head["binaries"]) == set(ARMS)
                and all(re.fullmatch(r"[0-9a-f]{64}", v) for v in head["binaries"].values())
                and head["fixture"] == hashlib.sha256(BODY).hexdigest()
                and head["platform"][0] == "Linux" and re.fullmatch(r"[0-9a-f]{64}", head["script"])
                and type(count) is int and type(copies) is int and 1 <= count <= 500 and 1 <= copies <= min(count, 10), "Bad trial header")
        for cycle, arm, copy in placements(count, copies):
            row = json.loads(next(source))
            require((row["cycle"], row["arm"], row["copy"]) == (cycle, arm, copy), "Lost or reordered sample")
            require(row["task"] not in tasks and re.fullmatch(r"[a-f0-9]{32}", row["task"])
                    and all(re.fullmatch(r"[a-f0-9]{64}", row[k]) for k in ("base", "checker"))
                    and all(type(row[k]) is int and row[k] > 0 for k in ("start_ns", "pss_kib"))
                    and row["matches"] == 1 and row["decisions"] == 2,
                    "Unexpected session or task outcome")
            tasks.add(row["task"])
            base.add(row["base"])
            checks[arm].add(row["checker"])
            require({**reference, "revision": row["base"]} == row["ref"], "Reference mismatch")
            for stage in STAGES:
                x = row[stage]
                require(all(type(x[k]) is int and x[k] >= 0 for k in
                            (*bench_residency.FIELDS, "text", "data", "other", "fds", "threads"))
                        and x["text"] and x["data"] and x["fds"] and x["threads"]
                        and consistent(x, head["schema"] == SCHEMA),
                        "Invalid or inconsistent memory samples")
            if cycle:
                samples[arm].append(row)
        require(len(base) == 1 and all(len(checks[arm]) == 1 for arm in ARMS), "Revision or checker drift")
        require(set(json.loads(next(source))) == {"after"} and not source.read(1), "Missing end or trailing records")
    for arm in ARMS:
        rows = samples[arm]
        print(arm, "first prompt in ns", distribution(r["start_ns"] for r in rows))
        for phase in STAGES:
            print(arm, phase, "median KiB",
                  {key: distribution(r[phase][key] for r in rows)["p50"]
                   for key in ("Pss", "Pss_File", "Pss_Anon", "text", "data", "other")})
    return samples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control", type=Path, nargs="?")
    parser.add_argument("trial", type=Path, nargs="?")
    parser.add_argument("--cycles", type=int, default=10)
    parser.add_argument("--copies", type=int, default=3)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--audit", type=Path)
    args = parser.parse_args()
    if args.audit:
        if args.control or args.trial or args.out:
            parser.error("Use --audit alone")
        return audit(args.audit)
    if not (__debug__ and args.control and args.trial and args.out and 1 <= args.cycles <= 500
            and 1 <= args.copies <= min(10, args.cycles)):
        parser.error("Use CONTROL TRIAL --out PATH with 1–500 cycles and 1–10 copies, assertions enabled")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="bolt-layout-") as root:
        measure({key: getattr(args, key).resolve(strict=True) for key in ARMS},
                args.cycles, args.copies, Path(root), args.out)
    audit(args.out)


if __name__ == "__main__":
    main()
