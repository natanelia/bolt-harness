#!/usr/bin/env python3
"""Pair independent Linux recovery commands on intact journals and torn/corrupt controls."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import struct
import subprocess
import tempfile
import zlib

from bench_history import setup
from compare import distribution, environment, require, sha, terminal
from search_fixtures import clean_env

SEED = 205177
SOURCE = Path(__file__).with_name("measure_child.cpp")


def draft(binary, root):
    project = root/"project"
    project.mkdir()
    (root/"tasks").mkdir(mode=0o700)
    # Long quoted context lines exercise JSON escaping without modifying
    # protected inputs or generating a candidate-controlled test program.
    source = ('version = 0\n' + ('# ' + '"' * 43320 + '\n') * 3).encode()
    (project/"version.py").write_bytes(source)
    actions = []
    for i in range(8):
        actions.append(dict(op="inspect", path="version.py", start=1, end=1))
        actions.append(dict(op="change", base=f"r{i}", edits=[
            dict(span=f"s{i+1}", old=f"version = {i}", new=f"version = {i+1}")
        ]))
    actions.append(dict(op="finish", answer="Private proposal. Test fixture not selected."))
    data = b"".join(json.dumps(v).encode()+b"\n" for v in actions)
    p = subprocess.run([binary, "--state", root/"tasks", "--json", "fix", "Change version",
                        "--provider", "session", "--file", "version.py", "--max-edits", "8",
                        "--max-decisions", "20"], env=clean_env(root), cwd=project, capture_output=True,
                       input=data, timeout=30)
    t = terminal(p.stdout)[-1]
    receipt = t["receipt"]
    require(p.returncode == 5 and receipt["status"] == "partial" and receipt["usage"]["edits"] == 8
            and not receipt["unresolved_effects"] and not receipt["host_changes"]
            and (project/"version.py").read_bytes() == source, "Expected exactly eight private revisions")
    journal = root/"tasks"/(receipt["task"] + ".bolt")
    require(journal.stat().st_size > 2 * 1024 * 1024, "Fixture was silently reduced")
    return journal


def bodies(data):
    """Independently inventory the original wire bytes and all sequence and CRC boundaries."""
    prev, start, rows = bytes(32), 0, []
    while start < len(data):
        magic, seq, size, chain = struct.unpack_from("<4sII32s", data, start)
        end = start + 44 + size
        require(magic == b"BH3\0" and seq == len(rows)+1 and chain == prev and end+4 <= len(data)
                and zlib.crc32(data[start:end]) == struct.unpack_from("<I", data, end)[0],
                "Unexpected framing")
        rows.append(dict(start=start, size=size, body=json.loads(data[start+44:end])))
        prev = hashlib.sha256(data[start:end+4]).digest()
        start = end + 4
    return rows


def recover(launcher, binary, path, code=0):
    root = path.parent.parent
    proc = subprocess.run([launcher, binary, "--state", path.parent, "--json", "recover", path.stem],
                          cwd=root/"project", env=clean_env(root), stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=25)
    events = list(map(json.loads, proc.stdout.splitlines()))
    require(proc.returncode == code and len(events) == 1 and events[0]["event"] == "terminal"
            and events[0]["exit"] == code, ("Recovery protocol", proc.returncode, proc.stdout[-250:]))
    stats = json.loads(proc.stderr)
    require(stats["maxrss_kib"] > 0 and stats["wall_ns"] > 0, "Missing child measurement")
    return events[0].get("result", {}), stats


def verify(launcher, binary, path, expected_status):
    intact = path.read_bytes()
    frames = bodies(intact)
    row, _ = recover(launcher, binary, path)
    require(row["schema"] == "bolt.recovery/1" and row["task"] == path.stem
            and row["state"] == "complete" and row["recorded"] == expected_status
            and row["current"] is False and row["pending"] is None
            and row["grants_restored"] == row["effects_replayed"] == 0
            and row["watermark"] == row["through"] == len(frames) and not row["more"]
            and [e["sequence"] for e in row["events"]] == list(range(1, len(frames)+1))
            and row["events"][-1]["kind"] == "delivery", "Incorrect historical result")
    # Bind each negative control to one isolated change. A broken previous
    # digest or sequence with a repaired last CRC must still be rejected.
    last = frames[-1]["start"]
    for offset in [4, 12, None]:
        corrupt = bytearray(intact)
        if offset is None:
            corrupt[-1] ^= 1
        else:
            corrupt[last + offset] ^= 1
            struct.pack_into("<I", corrupt, len(corrupt)-4, zlib.crc32(corrupt[last:-4]))
        path.write_bytes(corrupt)
        rejected, _ = recover(launcher, binary, path, 6)
        require(not rejected, "Corruption promoted into a historical task")
    for cut in [last+1, len(intact)-1]:
        path.write_bytes(intact[:cut])
        torn, _ = recover(launcher, binary, path, 6)
        require(torn["state"] == "truncated" and torn["recorded"] is None
                and torn["watermark"] == len(frames)-1, "Torn delivery promoted")
    path.write_bytes(intact)
    return row, dict(bytes=len(intact), frames=len(frames), max_body=max(f["size"] for f in frames),
                     sha256=sha(path), negative_controls=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--control", type=Path, required=True)
    parser.add_argument("--cycles", type=int, default=100)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cpu", type=int)
    args = parser.parse_args()
    require(platform.system() == "Linux" and 1 <= args.cycles <= 1000, "Use Linux and 1..1000 pairs")
    if args.cpu is not None:
        os.sched_setaffinity(0, {args.cpu})
    arms = {"candidate": args.binary.resolve(strict=True), "control": args.control.resolve(strict=True)}
    report = dict(schema="bolt.journal-bench/1", seed=SEED, pairs=args.cycles, fixtures={},
                  host=dict(kernel=platform.release(), arch=platform.machine(), affinity=sorted(os.sched_getaffinity(0)),
                            quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                            cpu=next(line.split(":",1)[1].strip() for line in Path("/proc/cpuinfo").read_text()
                                     .splitlines() if line.startswith("model name"))),
                  binaries={name: sha(exe) for name, exe in arms.items()}, launcher=sha(SOURCE),
                  source=sha(Path(__file__)), samples=[], summary={})
    rng = random.Random(SEED)
    with tempfile.TemporaryDirectory(prefix="bolt-journal-") as tmp:
        top = Path(tmp).resolve()
        launcher = top/"measure"
        subprocess.run(["g++", "-O2", "-std=c++23", "-Wall", "-Wextra", "-Werror",
                        SOURCE, "-o", launcher], check=True, timeout=30)
        for case, expected in [("read", "answered"), ("eight_edits", "partial")]:
            root = top/case
            root.mkdir()
            if case == "read":
                path, = setup(arms["control"], root, 1, 1)
            else:
                path = draft(arms["control"], root)
            reference = None
            for exe in arms.values():
                observed = verify(launcher, exe, path, expected)
                require(reference is None or observed == reference, "Historical replay differs")
                reference = observed
            report["fixtures"][case] = reference[1]
            for exe in arms.values():
                require(recover(launcher, exe, path)[0] == reference[0], "Warmup differs")
            # Balance starting order even on small experiments.
            first = list(arms) * (args.cycles // 2) + list(arms)[:args.cycles % 2]
            rng.shuffle(first)
            report[case+"_before"] = environment()
            for pair, lead in enumerate(first):
                for position, arm in enumerate(sorted(arms, key=lambda a: a != lead)):
                    observed, stats = recover(launcher, arms[arm], path)
                    require(observed == reference[0], "Measured replay differs")
                    report["samples"].append(dict(case=case, pair=pair, position=position, arm=arm, **stats))
            report[case+"_after"] = environment()
            require(sha(path) == reference[1]["sha256"], "Replay changed the journal")
            report["summary"][case] = {
                arm: {k: distribution(r[k] for r in report["samples"] if r["arm"] == arm and r["case"] == case)
                      for k in stats} for arm in arms}
            print(case, json.dumps(report["summary"][case], sort_keys=True), flush=True)
    with args.out.open("x") as output:
        json.dump(report, output, separators=(",", ":"))
        output.write("\n")


if __name__ == "__main__":
    main()
