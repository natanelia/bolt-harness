#!/usr/bin/env python3
"""Warm generated fixtures. Compare fresh Bolt binaries with direct ripgrep and GNU sed commands."""
import argparse
import json
import os
from pathlib import Path
import platform
import random
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
from bench_find_all import targets
import bench_ranges as excerpts
from bench_lookups import fixture
from bench_tree import describe, digest, fingerprint, read_rg
from compare import distribution, environment, require
from search_fixtures import clean_env, record

SCHEMA = "bolt.scan-pair/1"
SEED = 782391
CASES = dict(tree=(4096, 8192), smaller=(4096, 1024), large=(32768, 1), ranges=(32768, 1))
LAUNCHER = HERE.with_name("measure_child.cpp")


def want(case, tools, state, project):
    kib, files = CASES[case]
    args = ["--json", "--no-history", "--state", str(state)]
    if case == "ranges":
        spans = excerpts.selections(kib)
        source = excerpts.FILE
        args.extend(["read", source, "--lines", ",".join(f"{a}-{b}" for a, b in spans)])
        other = [str(tools["sed"]), "-n", *[s for a, b in spans for s in ("-e", f"{a},{b}p")],
                 "--", str(project / source)]
        field = "ranges"
        width = excerpts.WIDTH
        expected = [dict(path=source, start=a, end=b, offset=(a-1)*width, next_offset=b*width,
                         text=excerpts.reference([(a, b)])) for a, b in spans]

        def compare(text):
            require(text == excerpts.reference(spans), "Different excerpt contents or order")
    else:
        source = "." if files > 1 else excerpts.FILE
        terms = targets(kib, files)
        args.extend(["search", "--context" if files > 1 else "--read", source, *terms])
        other = [str(tools["rg"]), "--no-config", "--no-ignore", "--hidden", "-nHFbo",
                 "--color", "never", "--no-heading", "-j", "4",
                 *[s for q in terms for s in ("-e", q)], "--", str(project / source)]
        field = "results"
        expected = [dict(query=q, matches=int(bool(m)), truncated=False,
                         hits=[dict(path=m[0], line=m[1], byte=m[2], excerpt=m[3])] if m else [])
                    for q, m in terms.items()]

        def compare(text):
            prefix = str(project) + "/"
            require(all(line.startswith(prefix) for line in text.splitlines()), "Unexpected ripgrep root")
            require(read_rg(text.replace(prefix, "")) == sorted((q, *m[:3]) for q, m in terms.items() if m),
                    "Different ripgrep matches, paths or offsets")

    def check(data):
        row = json.loads(data)
        require(row["schema"] == "bolt.event/1" and row["seq"] == 1 and row["event"] == "terminal"
                and row["exit"] == 0 and row["status"] == "answered", "Missing terminal answer")
        r = row["result"]
        require(r["schema"] == "bolt.scan/1" and r["scope"] == source and r["directory"] == (files > 1)
                and r["bytes"] == kib*1024 and r["files"] == files and r["omitted"] == 0
                and r["view"] == "live, rechecked" and "comparison" not in r
                and not r["host_changes"] and not r["model_calls"] and not state.exists()
                and r[field] == expected and len(r["revision"]) == 64, "Changed Bolt answer")
        return r

    return [*args, "--base", str(project)], other, check, compare


def orders(arms, cycles):
    rng = random.Random(SEED)
    for _ in range(1 + cycles):
        yield rng.sample(arms, len(arms))


CHECKS = dict(pinned=0, dense=0, new_content=5, new_mode=5, new_inode=5, utf8=2, control_byte=2,
              hidden_marker=2, symlink=2, hardlink=2, fifo=2, alias=2, edge=0, past_edge=0,
              counts=0, restored=0)


def validate_tree(project, tools, env, revision):
    """Compare complete answers and denials on controlled changes after all timed tree trials."""
    results = {}
    state = project.parent / "state"
    target = project / "block7111.ts"
    original, mode = target.read_bytes(), target.stat().st_mode & 0o777
    saved = project.parent / "saved.ts"
    terms = list(targets(*CASES["tree"]))

    def trial(label, queries=terms, pin=False):
        args = ["--json", "--no-history", "--state", state, "search", "--base", project, "--context", "."]
        if pin:
            args.extend(["--expected-revision", revision])
        answers = []
        for key in ("control", "bolt"):
            p = subprocess.run([tools[key], *args, *queries], cwd=project, env=env,
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=12)
            row = json.loads(p.stdout)
            require(not p.stderr and row["event"] == "terminal" and row["seq"] == 1
                    and row["status"] == {0: "answered", 2: "blocked", 5: "stale"}[CHECKS[label]]
                    and row["exit"] == p.returncode == CHECKS[label] and not state.exists(),
                    f"Unexpected {key} outcome on {label}")
            results[label] = p.returncode
            if p.returncode:
                require("result" not in row, f"Disclosure after {label}")
            else:
                answer = row["result"]
                require(answer.pop("observed_us") > 0 and answer.pop("recheck_us") > 0
                        and (not pin or answer["revision"] == revision), f"Missing evidence on {label}")
                answers.append(answer)
        if answers:
            require(answers[0] == answers[1], f"Different scope, identity or hits on {label}")
            return answers[0]["results"]

    trial("pinned", pin=True)
    dense, absent = trial("dense", ["value", "value_absent"], pin=True)
    require(dense["matches"] == 65536 and dense["truncated"] and len(dense["hits"]) == 8
            and absent["matches"] == 0 and not absent["truncated"], "Bad dense result")
    target.write_bytes(b" " * len(original))
    trial("new_content", pin=True)
    target.write_bytes(original)
    target.chmod(mode ^ 0o100)
    trial("new_mode", pin=True)
    target.chmod(mode)
    target.rename(saved)
    target.write_bytes(original)
    trial("new_inode", pin=True)
    for name, data in [("utf8", b"\xff"), ("control_byte", b"\x1b"), ("hidden_marker", b"client_secret")]:
        target.write_bytes(data)
        trial(name)
    target.unlink()
    target.symlink_to(saved)
    trial("symlink")
    target.unlink()
    target.hardlink_to(saved)
    trial("hardlink")
    target.unlink()
    os.mkfifo(target)
    trial("fifo")
    target.unlink()
    saved.rename(target)
    alias = project / "Block7111.ts"
    alias.write_bytes(original)
    trial("alias")
    alias.unlink()
    for label, width in (("edge", 65536), ("past_edge", 65537)):
        target.write_bytes(b" " * width)
        trial(label)
    target.write_bytes("αβ\r\nxyxyxy".encode())
    xy, yx = trial("counts", ["xy", "yx"])
    require((xy["matches"], yx["matches"]) == (3, 2)
            and [(h["line"], h["byte"]) for h in xy["hits"]] == [(2, 6), (2, 8), (2, 10)],
            "Per-pattern counts or UTF-8 offsets differ")
    target.write_bytes(original)
    trial("restored", pin=True)
    require(results == CHECKS, "Incomplete mutation controls")
    return results

def sample(case, root, out, tools, env, launcher, cycles):
    project = root / case
    project.mkdir()
    kib, files = CASES[case]
    content = fixture(kib, files, project)
    before = fingerprint(project)
    args, command, check, compare = want(case, tools, root / "state", project)
    direct = "sed" if case == "ranges" else "rg"
    arms = ["control", "bolt", direct]
    identity = None
    record(out, dict(case=case, kib=kib, files=files, content=content, fingerprint=before, arms=arms))
    for round_id, order in enumerate(orders(arms, cycles)):
        rows = {}
        for arm in order:
            cmd = command if arm == direct else [tools[arm], *args]
            p = subprocess.run([launcher, *cmd], cwd=project, env=env, stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=25, check=True)
            row = rows[arm] = json.loads(p.stderr)
            if arm == direct:
                compare(p.stdout)
            else:
                r = check(p.stdout)
                row["observe_us"], row["recheck_us"] = r.pop("observed_us"), r.pop("recheck_us")
                identity = identity or r
                require(identity == r, "Scope, revision or output changed between builds or trials")
        record(out, dict(case=case, round=round_id, order=order, rows=rows, revision=identity["revision"]))
    require(before == fingerprint(project), "Fixture mutated")
    if case == "tree":
        record(out, dict(checks=validate_tree(project, tools, env, identity["revision"])))
        require(before == fingerprint(project), "Fixture was not restored")
    record(out, dict(end=case, fingerprint=before))


def measure(args, root, out):
    home = root / "home"
    home.mkdir()
    env = dict(clean_env(home), TMPDIR=str(root))
    tools = dict(control=args.control.resolve(strict=True), bolt=args.bolt.resolve(strict=True))
    for tool in ("rg", "sed"):
        tools[tool] = Path(shutil.which(tool, path=env["PATH"])).resolve(strict=True)
    labels = {key: describe(exe, env, root) for key, exe in tools.items()}
    require(labels["bolt"]["sha256"] != labels["control"]["sha256"], "Identical builds")
    launcher = root / "measure"
    subprocess.run(["g++", "-std=c++23", "-O2", LAUNCHER, "-o", launcher], check=True, timeout=60)
    cpu = next((s.split(": ", 1)[1] for s in Path("/proc/cpuinfo").read_text().splitlines()
                if s.startswith("model name")), platform.machine())
    record(out, dict(schema=SCHEMA, seed=SEED, cycles=args.cycles, cases=args.cases,
                     driver=digest(HERE), launcher=digest(LAUNCHER), tools=labels, cpu=cpu,
                     kernel=platform.release(), python=platform.python_version(), arch=platform.machine(),
                     affinity=sorted(os.sched_getaffinity(0)), quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                     scratch=subprocess.check_output(["stat", "-fc", "%T", root], text=True).strip(),
                     before=environment()))
    for case in args.cases:
        sample(case, root, out, tools, env, launcher, args.cycles)
    require(all(digest(p) == labels[key]["sha256"] for key, p in tools.items()), "A binary changed")
    record(out, dict(after=environment()))


def audit(path):
    result = {}
    with path.open() as f:
        def read():
            return json.loads(next(f))

        head = read()
        cycles = head["cycles"]
        require(head["schema"] == SCHEMA and head["driver"] == digest(HERE) and head["launcher"] == digest(LAUNCHER)
                and head["seed"] == SEED and 1 <= cycles <= 1000 and head["cases"]
                and len(set(head["cases"])) == len(head["cases"]), "Unexpected report or driver")
        for case in head["cases"]:
            start = read()
            arms = ["control", "bolt", "sed" if case == "ranges" else "rg"]
            require(start["case"] == case and start["arms"] == arms
                    and (start["kib"], start["files"]) == CASES[case]
                    and start["content"] == fixture(*CASES[case]), "Wrong fixture or arms")
            data = {arm: [] for arm in arms}
            revision = None
            for i, order in enumerate(orders(arms, cycles)):
                row = read()
                revision = revision or row["revision"]
                require(row["case"] == case and row["round"] == i and row["order"] == order
                        and row["revision"] == revision and len(revision) == 64
                        and set(row["rows"]) == set(arms), "Incomplete pair")
                for arm, values in row["rows"].items():
                    fields = ["wall_ns", "cpu_us", "maxrss_kib"]
                    if arm in ("control", "bolt"):
                        fields.extend(["observe_us", "recheck_us"])
                    require(all(type(values[k]) is int and values[k] > 0 for k in fields), "Bad counter")
                    if i:
                        data[arm].append(values)
            if case == "tree":
                require(read() == dict(checks=CHECKS), "Invalid parity controls")
            require(read() == dict(end=case, fingerprint=start["fingerprint"]), "Changed selection")
            base = data["bolt"]
            for arm, rows in data.items():
                metrics = {key: distribution([r[key] for r in rows]) for key in rows[0]}
                metrics.update(wins=sum(b["wall_ns"] < r["wall_ns"] for b, r in zip(base, rows)),
                               ratio=distribution([b["wall_ns"] / r["wall_ns"] for b, r in zip(base, rows)]))
                result.setdefault(case, {})[arm] = metrics
        require(set(read()) == {"after"} and not f.read(), "Missing or trailing data")
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bolt", type=Path)
    p.add_argument("--control", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--audit", type=Path)
    p.add_argument("--cycles", type=int, default=100)
    p.add_argument("--cases", choices=CASES, nargs="+", default=list(CASES))
    args = p.parse_args()
    if not args.audit:
        require(args.control and args.bolt and args.out and 1 <= args.cycles <= 1000
                and len(set(args.cases)) == len(args.cases), "Supply builds, distinct workloads and a new output")
        require(platform.system() == "Linux" and "BOLT_MANAGED_POLICY" not in os.environ,
                "Run with an unmanaged Linux fixture")
        os.umask(0o077)
        with tempfile.TemporaryDirectory(prefix="bolt-scan-") as tmp, args.out.open("x") as out:
            measure(args, Path(tmp).resolve(), out)
    for case, rows in audit(args.audit or args.out).items():
        for tool, stats in rows.items():
            ms = stats["wall_ns"]
            cpu, rss = (stats[k]["p50"] for k in ("cpu_us", "maxrss_kib"))
            paired = "" if tool == "bolt" else (
                f" Bolt wins {stats['wins']}/{ms['n']} ratio {stats['ratio']['p50']:.3f}")
            print(f"{case:8s} {tool:7s} p50/p95 {ms['p50']/1e6:7.2f}/{ms['p95']/1e6:7.2f} ms "
                  f"cpu {cpu/1000:.3f} ms rss {rss} KiB{paired}")
