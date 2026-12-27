#!/usr/bin/env python3
"""Compare the ordinary search and --parallel on the same executable and generated root."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import bench_8192 as reference
from bench_lookups import fixture
from bench_tree import describe, digest, fingerprint
from compare import distribution, environment, require
from search_fixtures import clean_env, record

SCHEMA = "bolt.parallel-search/1"
KIB, FILES = reference.CASES["tree"]
CHECKS = dict(pinned=0, dense=0, filtered=0, memory=0, one_cpu=0, insufficient=3,
              changed=5, permission=5, replaced=5, invalid=2, withheld=2,
              symlink=2, hardlink=2, fifo=2, alias=2, nested=0, subtree=2, single=2, first=0, middle=0,
              last=0, mixed=0, restored=0)


def counters(count, workers):
    return dict(readers=workers if count else 0, observed_files=count, rechecked_files=count)


def check_edges(exe, workers, project, env, initial):
    """Differentiate verified batches, serial fallback, missing evidence and denials."""
    state = project.parent / "state"
    saved = project.parent / "original.ts"
    target = project / "block7111.ts"
    original, mode = target.read_bytes(), target.stat().st_mode & 0o777
    checks = {}
    pinned = ["--expected-revision", initial]

    def check(name, count=FILES, flags=(), terms=("value", "value_absent")):
        args = ["--json", "--no-history", "--state", state, "search", "--base", project,
                "--context", ".", *flags, *terms]
        result = None
        for parallel in [False, True]:
            cmd = [exe, *args] + (["--parallel"] if parallel else [])
            if name == "one_cpu":
                cmd = ["taskset", "-c", str(min(os.sched_getaffinity(0))), *cmd]
            p = subprocess.run(cmd, cwd=project, env=env, stdin=subprocess.DEVNULL,
                               capture_output=True, timeout=12)
            event = json.loads(p.stdout)
            status = {0: "answered", 2: "blocked", 3: "exhausted", 5: "stale"}[CHECKS[name]]
            require(not p.stderr and not state.exists() and event["event"] == "terminal"
                    and event["seq"] == 1 and event["status"] == status
                    and p.returncode == event["exit"] == CHECKS[name], f"Unexpected status on {name}")
            if p.returncode:
                require("result" not in event, f"Disclosed data on {name}")
                continue
            answer = event["result"]
            require(answer.pop("observed_us") > 0 and answer.pop("recheck_us") > 0
                    and not answer["model_calls"] and not answer["host_changes"], f"Missing evidence on {name}")
            if parallel:
                require(answer.pop("parallel") == counters(count, workers), f"Unexpected dispatch on {name}")
                require(answer == result, f"Different answer on {name}")
            else:
                require("parallel" not in answer, "Default search opted itself in")
                result = answer
        checks[name] = CHECKS[name]
        return result

    check("pinned", flags=pinned)
    dense, absent = check("dense")["results"]
    require(dense["matches"] == 65536 and dense["truncated"] and len(dense["hits"]) == 8
            and absent["matches"] == 0, "Incorrect dense counts")
    check("filtered", 0, ["--glob", "block0*.ts"])
    check("memory", 0, ["--memory-mib", "32"])
    check("one_cpu", 0)
    check("insufficient", flags=["--memory-mib", "31"])
    target.write_bytes(b" " * len(original))
    check("changed", flags=pinned)
    target.write_bytes(original)
    target.chmod(mode ^ 0o100)
    check("permission", flags=pinned)
    target.chmod(mode)
    target.rename(saved)
    target.write_bytes(original)
    check("replaced", flags=pinned)
    for label, data in [("invalid", b"\xff"), ("withheld", b"client_secret")]:
        target.write_bytes(data)
        check(label)
    target.unlink()
    target.symlink_to(saved)
    check("symlink")
    target.unlink()
    target.hardlink_to(saved)
    check("hardlink")
    target.unlink()
    os.mkfifo(target)
    check("fifo")
    target.unlink()
    saved.rename(target)
    alias = project / "Block7111.ts"
    alias.write_bytes(original)
    check("alias")
    alias.unlink()
    nested = project / "src"
    nested.mkdir()
    check("nested", 0)
    for label, selection in (("subtree", ["--context", "src"]), ("single", ["--read", target.name])):
        cmd = [exe, "--json", "--no-history", "--state", state, "search", "--base", project,
               *selection, "--parallel", "value"]
        p = subprocess.run(cmd, cwd=project, env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=12)
        event = json.loads(p.stdout)
        require(not p.stderr and not state.exists() and p.returncode == event["exit"] == 2
                and event["status"] == "blocked" and "--context ." in event["reason"]
                and "result" not in event, "Unsupported selection was not blocked")
        checks[label] = 2
    nested.rmdir()
    for label, index in (("first", 0), ("middle", 192), ("last", 8191)):
        path = project / f"block{index:04d}.ts"
        data = path.read_bytes()
        path.write_bytes(b" " * 65537)
        check(label, index // 96 * 96)
        path.write_bytes(data)
    target.write_bytes("αβ\r\nxyxyxy".encode())
    xy, yx = check("mixed", terms=("xy", "yx"))["results"]
    require(xy["matches"] == 3 and yx["matches"] == 2
            and [h["byte"] for h in xy["hits"]] == [6, 8, 10], "Incorrect Unicode offsets")
    target.write_bytes(original)
    check("restored", flags=pinned)
    require(checks == CHECKS, "Missing post-run controls")
    return checks


def measure(args, root, out):
    home, project, state = root / "home", root / "project", root / "state"
    home.mkdir()
    project.mkdir()
    env = dict(clean_env(home), TMPDIR=str(root))
    exe = args.bolt.resolve(strict=True)
    tools = dict(ordinary=exe, parallel=exe, rg=Path(shutil.which("rg", path=env["PATH"])).resolve(strict=True))
    if args.prototypes:
        for key, tool in zip(("two", "three"), args.prototypes):
            tools[key] = tool.resolve(strict=True)
    labels = {key: describe(p, env, root) for key, p in tools.items()}
    launcher = root / "measure"
    subprocess.run(["g++", "-std=c++23", "-O2", reference.LAUNCHER, "-o", launcher],
                   check=True, timeout=60)
    content = fixture(KIB, FILES, project)
    before = fingerprint(project)
    base, rg, check, compare = reference.want("tree", tools, state, project)
    cpu = next((s.split(": ", 1)[1] for s in Path("/proc/cpuinfo").read_text().splitlines()
                if s.startswith("model name")), platform.machine())
    record(out, dict(schema=SCHEMA, cycles=args.cycles, seed=reference.SEED, workers=args.workers,
                     driver=digest(HERE), reference=digest(reference.HERE), launcher=digest(reference.LAUNCHER),
                     cpu=cpu, arch=platform.machine(), kernel=platform.release(), python=platform.python_version(),
                     affinity=sorted(os.sched_getaffinity(0)), quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                     scratch=subprocess.check_output(["stat", "-fc", "%T", root], text=True).strip(),
                     tools=labels, arms=list(tools), content=content, fingerprint=before, before=environment()))
    identity = None
    for trial, order in enumerate(reference.orders(list(tools), args.cycles)):
        rows = {}
        for arm in order:
            cmd = rg if arm == "rg" else [tools[arm], *base]
            if arm == "parallel":
                cmd.append("--parallel")
            p = subprocess.run([launcher, *cmd], cwd=project, env=env, stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=25, check=True)
            row = rows[arm] = json.loads(p.stderr)
            if arm == "rg":
                compare(p.stdout)
            else:
                answer = check(p.stdout)
                row["observe_us"], row["recheck_us"] = answer.pop("observed_us"), answer.pop("recheck_us")
                if arm == "parallel":
                    row["dispatch"] = answer.pop("parallel")
                    require(row["dispatch"] == counters(FILES, args.workers), "Serial fallback during timed sample")
                identity = identity or answer
                require(identity == answer and "parallel" not in answer, "Changed output, scope or revision")
        record(out, dict(trial=trial, order=order, rows=rows, revision=identity["revision"]))
    require(fingerprint(project) == before, "Fixture changed")
    checks = check_edges(exe, args.workers, project, env, identity["revision"])
    require(fingerprint(project) == before, "Fixture was not restored")
    require(all(digest(p) == labels[k]["sha256"] for k, p in tools.items()), "Executable changed")
    record(out, dict(checks=checks, fingerprint=before, after=environment()))


def audit(path):
    with path.open() as f:
        head = json.loads(next(f))
        names = head["arms"]
        require(head["schema"] == SCHEMA and head["driver"] == digest(HERE)
                and head["reference"] == digest(reference.HERE) and head["launcher"] == digest(reference.LAUNCHER)
                and head["seed"] == reference.SEED and 1 <= head["cycles"] <= 1000
                and head["content"] == fixture(KIB, FILES) and head["workers"] in (2, 3)
                and head["tools"]["ordinary"] == head["tools"]["parallel"]
                and names in (["ordinary", "parallel", "rg"], ["ordinary", "parallel", "rg", "two", "three"]),
                "Unexpected benchmark or different executable")
        revision = None
        rows = {arm: [] for arm in names}
        for trial, order in enumerate(reference.orders(names, head["cycles"])):
            r = json.loads(next(f))
            revision = revision or r["revision"]
            require(r["trial"] == trial and r["order"] == order and r["revision"] == revision
                    and len(revision) == 64 and set(r["rows"]) == set(names), "Missing or reordered sample")
            for arm, sample in r["rows"].items():
                keys = ["wall_ns", "cpu_us", "maxrss_kib"]
                if arm != "rg":
                    keys += ["observe_us", "recheck_us"]
                require(all(type(sample[k]) is int and sample[k] > 0 for k in keys), "Invalid counter")
                if arm == "parallel":
                    require(sample["dispatch"] == counters(FILES, head["workers"]), "Unexpected fallback")
                if trial:
                    rows[arm].append(sample)
        last = json.loads(next(f))
        require(last["checks"] == CHECKS and last["fingerprint"] == head["fingerprint"]
                and "after" in last and not f.read(), "Missing or trailing evidence")
    for arm, samples in rows.items():
        wall, cpu, peak = (distribution([r[k] for r in samples]) for k in ("wall_ns", "cpu_us", "maxrss_kib"))
        paired = [a["wall_ns"] / b["wall_ns"] for a, b in zip(rows["parallel"], samples)]
        print(f"{arm:9s} p50/p95 {wall['p50']/1e6:.3f}/{wall['p95']/1e6:.3f} ms "
              f"CPU {cpu['p50']/1e3:.3f} ms peak {peak['p50']} KiB "
              f"parallel wins {sum(x < 1 for x in paired)}/{len(samples)} ratio {distribution(paired)['p50']:.4f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bolt", type=Path)
    parser.add_argument("--prototypes", nargs=2, type=Path, metavar=("TWO", "THREE"),
                        help="Also time the pinned two- and three-reader experimental binaries")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--audit", type=Path)
    parser.add_argument("--cycles", type=int, default=100)
    parser.add_argument("--workers", type=int, default=3, choices=(2, 3))
    options = parser.parse_args()
    if not options.audit:
        require(options.bolt and options.out and 1 <= options.cycles <= 1000, "Supply --bolt and a new --out")
        require(platform.system() == "Linux" and platform.machine() == "x86_64" and "BOLT_MANAGED_POLICY" not in os.environ,
                "Requires an unmanaged Linux x86-64 fixture")
        os.umask(0o077)
        with tempfile.TemporaryDirectory(prefix="bolt-readers-") as tmp, options.out.open("x") as report:
            measure(options, Path(tmp).resolve(), report)
    audit(options.audit or options.out)
