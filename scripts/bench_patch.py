#!/usr/bin/env python3
"""Time Rust repair through export of an independently checked patch and inverse.

Both commands start fresh. Each pair uses synthetic files, an attached scripted
decision and a separate private directory. Never runs repository code or Git.
"""
import argparse
from dataclasses import dataclass
from functools import cache
import json
from pathlib import Path
import platform
import random
import re
import statistics
import subprocess
import tempfile
import time

from bench_port_session import compact, digest, file_record, valid
from bench_tree import fingerprint
from package import require, sha
from search_fixtures import clean_env, describe, environment, record

SCHEMA = "bolt.patch-loop/1"
DRIVER = Path(__file__).resolve()
LAUNCH = DRIVER.with_name("measure_child.cpp")
SEED = 495671
CASES = ("small", "source", "repeated", "blank", "crlf", "separate")
ARMS = ("control", "trial")
FILE = "label.ts"
HEADER = b"--- a/label.ts\n+++ b/label.ts\n"
NEEDLES = (b"Grey", b"Gray", b"mark = 42")


@dataclass(frozen=True)
class Work:
    source: bytes
    request: bytes
    contract: bytes
    patch: bytes
    inverse: bytes

    def expected(self):
        after = self.source.replace(b"Grey", b"Gray")

        def revision(body):
            return digest(b"bolt.project/1", compact([file_record(FILE, body, True)]))

        def observations(body):
            rows = [dict(id=i, kind="return", value=body.count(q), after=[]) for i, q in enumerate(NEEDLES)]
            return digest(b"bolt.observations/1", compact(dict(error=None, line=None, rows=rows)))

        return dict(size=len(self.source), input=sha(self.request), contract=sha(self.contract),
                    base=revision(self.source), candidate=revision(after),
                    before=observations(self.source), after=observations(after),
                    changes=self.source.count(b"Grey"), patch=sha(self.patch), undo=sha(self.inverse),
                    patch_digest=digest(b"bolt.patch/1", compact(self.patch.decode())))


@cache
def fixture(name):
    """Build exact one-line changes. The two sites in separate have disjoint context."""
    require(name in CASES, "Unknown workload")
    lead = tail = b""
    keep = b"export const mark = 42;\n"
    ink = b"export const ink = 'Grey';\n"
    if name == "source":
        lead = b"".join(f"export const rate{i} = {i} + 9;\n".encode() for i in range(1700))
        tail = b"".join(f"export const value{i} = {i} + 7;\n".encode() for i in range(1700))
    if name == "repeated":
        lead = tail = b"// row\n" * 9000
    if name == "blank":
        lead = tail = b"\n" * 65000
    if name == "crlf":
        lead = b"// value\r\n" * 12000 + keep.replace(b"\n", b"\r\n")
        ink, keep = ink.rstrip(b"\n"), b""
    if name == "separate":
        tail = b"// other field\n" * 8000 + b"// backup Grey\n"
    source = lead + ink + keep + tail
    require(len(source) <= 128 * 1024, "File exceeds controller cap")
    lines = source.splitlines(keepends=True)
    targets = [i for i, line in enumerate(lines) if b"Grey" in line]

    def unified(reverse):
        def row(sign, line):
            return sign + line + (b"" if line.endswith(b"\n") else b"\n\\ No newline at end of file\n")

        data = [HEADER]
        for i in targets:
            start, end = max(i - 3, 0), min(i + 4, len(lines))
            coord = f"{start+1},{end-start}"
            data.append(f"@@ -{coord} +{coord} @@\n".encode())
            data.extend(row(b" ", line) for line in lines[start:i])
            left, right = lines[i], lines[i].replace(b"Grey", b"Gray")
            if reverse:
                left, right = right, left
            data.extend([row(b"-", left), row(b"+", right)])
            data.extend(row(b" ", line) for line in lines[i+1:end])
        return b"".join(data)

    actions = [dict(op="inspect", path=FILE, start=i+1, end=i+1) for i in targets]
    edits = [dict(span=f"s{n+1}", old="Grey", new="Gray") for n in range(len(actions))]
    actions.append(dict(op="change", base="r0", edits=edits))
    cases = [dict(name=tag, path=FILE, literal=q.decode(), before=source.count(q),
                  after=source.replace(b"Grey", b"Gray").count(q))
             for tag, q in zip(("old", "new", "keep"), NEEDLES)]
    return Work(source, b"".join(compact(a)+b"\n" for a in actions),
                compact(dict(kind="text", cases=cases)), unified(False), unified(True))


@cache
def expected(name):
    return fixture(name).expected()


def order(n):
    rng = random.Random(SEED)
    flips = {case: rng.randrange(2) for case in CASES}
    for pair in range(n + 1):
        for case in rng.sample(CASES, len(CASES)):
            for arm in ARMS if (pair + flips[case]) % 2 else ARMS[::-1]:
                yield pair, case, arm


def events(data):
    rows = [json.loads(line) for line in data.splitlines()]
    require(rows and all(e["schema"] == "bolt.event/1" and e["seq"] == i and
                         (e["event"] == "terminal") == (i == len(rows))
                         for i, e in enumerate(rows, 1)) and rows[-1]["exit"] == 0, "Invalid events")
    return rows


def verify_repair(name, data):
    rows = events(data)
    end = rows[-1]
    require(end["status"] == "verified" and re.fullmatch("[a-f0-9]{32}", end["task"]), "Repair failed")
    receipt = end["receipt"]
    wanted = expected(name)
    usage = receipt["usage"]
    require(receipt["schema"] == "bolt.receipt/1" and receipt["status"] == "verified" and
            receipt["task"] == end["task"] and receipt["exit"] == 0 and
            not receipt["unresolved_effects"] and receipt["host_changes"] is False and
            [f["path"] for f in receipt["scope"]] == [FILE] and receipt["scope"][0]["editable"] is True and
            all(receipt[key] == wanted[key] for key in ("base", "candidate", "patch_digest")) and
            receipt["patch_bytes"] == len(fixture(name).patch), "Different revision")
    require(usage["decisions"] == wanted["changes"]+1 and usage["checks"] == 2 and
            usage["edits"] == 1 and usage["guest_attempts"] == usage["codex_invocations"] ==
            usage.get("provider_attempts", 0) == 0, "Different work")
    grades = [e["data"] for e in rows if e.get("operation") == "evidence"]
    require(len(grades) == 2, "Wrong check inventory")
    for g, key, version in zip(grades, ("before", "after"), ("base", "candidate")):
        for measure in (g, receipt[key]):
            require(measure["skips"] == 0 and measure["passed"] == measure["total"] == 3 and
                    measure["failures"] == [] and measure["revision"] == wanted[version] and
                    measure["observed_digest"] == wanted[key], "Wrong observations")
    require(0 <= receipt["first_eligible_us"] <= receipt["elapsed_us"], "Invalid task clock")
    return end["task"], receipt["first_eligible_us"]


def run(launcher, exe, env, folder, private, name):
    work = fixture(name)
    dest = private/"pair"
    cmd = [launcher, exe, "--state", private/"store", "--json"]
    sample = {"repair": None, "export": None, "passed": False}
    try:
        for op in ("repair", "export"):
            if op == "repair":
                args = ["fix", "Update the ink", "--file", FILE, "--contract", "checks.json",
                        "--provider", "session"]
            else:
                args = ["export", task, "--with-undo", "--out", dest]
            p = subprocess.run(cmd+args, input=work.request if op == "repair" else b"",
                               capture_output=True, env=env, cwd=folder, timeout=26)
            sample[op] = json.loads(p.stderr)
            require(valid(sample[op]) and p.returncode == 0, op + " failed")
            if op == "repair":
                task, sample["eligible_us"] = verify_repair(name, p.stdout)
            else:
                end = events(p.stdout)[-1]
                result = end["result"]
                require(end["status"] == "answered" and end["task"] == task and result["verified"] and
                        not result["host_changes"] and result["undo_bytes"] == len(work.inverse) and
                        (dest/"COMPLETE").is_file() and (dest/"change.patch").read_bytes() == work.patch and
                        (dest/"undo.patch").read_bytes() == work.inverse, "Wrong export")
        require((folder/FILE).read_bytes() == work.source, "Changed checkout")
        sample.update(passed=True, evidence=sha(compact(expected(name))))
    except (OSError, TypeError, KeyError, ValueError, subprocess.TimeoutExpired) as error:
        sample["failure"] = str(error) if type(error) is ValueError else type(error).__name__
    return sample


def specification():
    return {name: expected(name) for name in CASES}


def measure(args):
    tools = {arm: getattr(args, arm).resolve(strict=True) for arm in ARMS}
    with tempfile.TemporaryDirectory(dir=args.work, prefix="patch.") as tmp, args.out.open("x") as out:
        root = Path(tmp).resolve()
        home, launcher, projects = root/"home", root/"wait", root/"projects"
        home.mkdir()
        projects.mkdir()
        env = clean_env(home)
        subprocess.run(["g++", "-std=c++23", "-O2", LAUNCH, "-o", launcher], check=True, timeout=60)
        ids = {a: dict(describe(p, env), bytes=p.stat().st_size, revision=getattr(args, a+"_revision"))
               for a, p in tools.items()}
        for name in CASES:
            base = projects/name
            base.mkdir()
            work = fixture(name)
            for path, data in ((FILE, work.source), ("checks.json", work.contract)):
                (base/path).write_bytes(data)
                (base/path).chmod(0o600)
        original = fingerprint(projects)
        cpu = next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                   if line.startswith("model name"))
        record(out, dict(schema=SCHEMA, seed=SEED, samples=args.samples, started_ns=time.time_ns(),
                         system=platform.system(), kernel=platform.release(), machine=platform.machine(), cpu=cpu,
                         quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(), storage=args.storage,
                         driver=sha(DRIVER.read_bytes()), launcher=sha(LAUNCH.read_bytes()),
                         inputs=specification(), tools=ids, environment=environment()))
        for i, name, arm in order(args.samples):
            with tempfile.TemporaryDirectory(dir=root, prefix="run.") as w:
                row = run(launcher, tools[arm], env, projects/name, Path(w), name)
                record(out, dict(pair=i, workload=name, arm=arm, **row))
                if not row["passed"]:
                    print("Failed", i, name, arm, row["failure"], flush=True)
                    if i == 0:
                        raise ValueError("Warm-up failed. No comparison.")
        unchanged = (fingerprint(projects) == original and not any(home.iterdir()) and
                     all(sha(p.read_bytes()) == ids[a]["sha256"] for a, p in tools.items()))
        record(out, dict(unchanged=unchanged, finished_ns=time.time_ns(), environment=environment()))


def audit(path):
    with path.open() as f:
        rows = map(json.loads, f)
        head = next(rows)
        count = head["samples"]
        require(head["schema"] == SCHEMA and head["seed"] == SEED and head["system"] == "Linux" and
                head["storage"] in ("ram", "disk") and type(count) is int and 1 <= count <= 1000 and
                head["inputs"] == specification() and set(head["tools"]) == set(ARMS) and
                all(re.fullmatch("[0-9a-f]{64}", head[k]) for k in ("driver", "launcher")), "Invalid header")
        for t in head["tools"].values():
            require(t["bytes"] > 0 and t["version"].startswith("bh ") and
                    re.fullmatch("[0-9a-f]{64}", t["sha256"]) and
                    re.fullmatch("[0-9a-f]{40}", t["revision"]), "Unidentified build")
        result = {(name, arm): [] for name in CASES for arm in ARMS}
        for i, name, arm in order(count):
            row = next(rows, {})
            require((row.get("pair"), row.get("workload"), row.get("arm")) == (i, name, arm),
                    "Incomplete or reordered pair")
            require(row["passed"] is True and "failure" not in row and
                    row["evidence"] == sha(compact(expected(name))) and valid(row["repair"]) and
                    valid(row["export"]) and type(row["eligible_us"]) is int and
                    0 <= row["eligible_us"] * 1000 <= row["repair"]["wall_ns"], "Failed or incomplete observation")
            if i:
                result[name, arm].append(row)
        end = next(rows, {})
        require(end.get("unchanged") is True and end["finished_ns"] > head["started_ns"] > 0 and
                not any(True for _ in rows), "Modified input, partial or trailing data")
    return head, result


def summarize(path):
    head, rows = audit(path)
    print(head["cpu"], head["machine"], head["samples"], "pairs per condition")
    print("Median repair / export, median / p95 combined ms, peak KiB, median CPU ms")
    for name in CASES:
        for arm in ARMS:
            trials = rows[name, arm]
            tasks = [(r["repair"], r["export"]) for r in trials]
            combined = sorted((first["wall_ns"] + second["wall_ns"])/1e6 for first, second in tasks)
            stats = [statistics.median(t[k]["wall_ns"] / 1e6 for t in tasks) for k in (0, 1)]
            stats.extend([statistics.median(combined), combined[(95*len(combined)-1)//100],
                          statistics.median(max(a["maxrss_kib"], b["maxrss_kib"]) for a, b in tasks),
                          statistics.median((a["cpu_us"] + b["cpu_us"])/1e3 for a, b in tasks)])
            print(name, arm, *(round(x, 3) for x in stats))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arm in ARMS:
        parser.add_argument("--"+arm, type=Path)
        parser.add_argument("--"+arm+"-revision")
    parser.add_argument("--samples", type=int, default=100)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--storage", choices=("disk", "ram"), default="disk")
    parser.add_argument("--audit", type=Path)
    args = parser.parse_args()
    if not args.audit:
        if (not args.out or platform.system() != "Linux" or not 1 <= args.samples <= 1000 or
                any(not getattr(args, a) or not re.fullmatch("[0-9a-f]{40}", getattr(args, a+"_revision") or "")
                    for a in ARMS)):
            parser.error("Use two binaries, full Git revision IDs and an output file on Linux.")
        measure(args)
    summarize(args.audit or args.out)


if __name__ == "__main__":
    main()
