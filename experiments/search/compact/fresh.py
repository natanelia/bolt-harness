#!/usr/bin/env python3
"""Randomized paired fresh processes on one 8,192-file tree. No model or service."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import compare_readers
import prepare
from release_bundle import MIB, parse, read, require

lab = compare_readers.protocol()
bench = lab.parallel
wire = lab.wire
SCHEMA = "bolt.compact-fresh/1"
CONFIG = dict(release=3, **{k: n for k, (n, _) in prepare.CONFIGS.items()})
ARMS = {"ordinary": ("release", 0), **{k: (k, n) for k, n in CONFIG.items()}, "rg4": ("rg", None)}
METRICS = ("wall_ns", "cpu_us", "maxrss_kib")
DIAGNOSTIC = ("minor_faults", "voluntary_switches", "forced_switches")


def pins():
    return parse(read(compare_readers.LABELS, MIB))


def drivers():
    return {**lab.methods(), HERE.name: lab.digest(HERE), lab.cli.LAUNCHER.name: lab.digest(lab.cli.LAUNCHER)}


def invoke(cmd, cwd, env):
    result = subprocess.run(cmd, env=env, cwd=cwd, capture_output=True, check=True, timeout=25,
                            stdin=subprocess.DEVNULL, text=True)
    return parse(result.stderr), result.stdout


def plan(header):
    require(header["schema"] == SCHEMA and header["drivers"] == drivers()
            and type(header["rounds"]) is int and header["rounds"] in (1, 100)
            and header["seed"] == lab.cli.SEED and header["architecture"] == "x86_64"
            and wire(header["cpus"]) == wire([0, 1, 2, 3]) and header["arms"] == list(ARMS)
            and all(isinstance(header[k], str) and header[k] for k in ("cpu", "kernel", "quota", "filesystem"))
            and header["content"] == bench.fixture(bench.KIB, bench.FILES)
            and all(re.fullmatch("[0-9a-f]{64}", header[k]) for k in ("revision", "tree")),
            "Unexpected workload, architecture or order")
    binaries = header["binaries"]
    compare_readers.check_builds(CONFIG, binaries, pins())
    require(binaries["release"]["sha256"] == lab.BASE and binaries["rg"]["sha256"] == lab.REF["rg"]
            and set(binaries) == {*CONFIG, "rg"}, "Wrong reference executables")


def trial(row, label, revision):
    _, n = ARMS[label]
    require(all(lab.positive(row[k]) for k in METRICS)
            and all(type(row[k]) is int and row[k] >= 0 for k in DIAGNOSTIC), "Missing counter")
    keys = {*METRICS, *DIAGNOSTIC}
    if n is not None:
        keys.update(("observed_us", "recheck_us", "revision"))
        require(lab.positive(row["observed_us"]) and lab.positive(row["recheck_us"])
                and row["revision"] == revision, "Incomplete read or changed identity")
        if n:
            keys.add("dispatch")
            require(wire(row["dispatch"]) == wire(bench.counters(bench.FILES, n)), "Serial fallback")
    require(set(row) == keys, "Unexpected counter")


def capture(root, release, builds, rounds, write):
    home, project, state = root / "home", root / "project", root / "state"
    home.mkdir()
    project.mkdir()
    env = dict(bench.clean_env(home), TMPDIR=str(root))
    files = dict(release=release, rg=Path(shutil.which("rg", path=env["PATH"])).resolve(strict=True))
    for key in prepare.CONFIGS:
        path = (builds / ("bh-" + key)).resolve(strict=True)
        require(prepare.verify(key, path) == pins()[key], "Unexpected candidate")
        files[key] = path
    require(lab.digest(files["release"]) == lab.BASE and lab.digest(files["rg"]) == lab.REF["rg"],
            "Expected alpha.11 and the reference ripgrep")
    launcher = root / "measure"
    subprocess.run(["g++", "-std=c++23", "-O2", lab.cli.LAUNCHER, "-o", launcher], check=True, timeout=60)
    tools = {key: bench.describe(p, env, root) for key, p in files.items()}
    data = bench.fixture(bench.KIB, bench.FILES, project)
    tree = bench.fingerprint(project)
    rev = lab.release_identity(release, project, files, env)
    header = dict(schema=SCHEMA, drivers=drivers(), binaries=tools, content=data, revision=rev, tree=tree,
                  rounds=rounds, seed=lab.cli.SEED, arms=list(ARMS), architecture=platform.machine(),
                  cpu=next(s.split(":", 1)[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                           if s.startswith("model name")), kernel=platform.release(),
                  cpus=sorted(os.sched_getaffinity(0)), quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                  filesystem=subprocess.check_output(["stat", "-fc", "%T", root], text=True).strip(),
                  before=bench.environment())
    plan(header)
    write(header)
    args, rg, check, check_rg = lab.cli.want("tree", files, state, project)
    reference = None
    for index, order in enumerate(lab.cli.orders(list(ARMS), rounds)):
        rows = {}
        for label in order:
            key, n = ARMS[label]
            cmd = rg if n is None else [files[key], *args, *(["--parallel"] if n else [])]
            row, stdout = invoke([launcher, *cmd], project, env)
            if n is None:
                check_rg(stdout)
            else:
                view = check(stdout)
                row.update(observed_us=view.pop("observed_us"), recheck_us=view.pop("recheck_us"),
                           revision=view["revision"])
                if n:
                    row.update(dispatch=view.pop("parallel"))
                if reference is None:
                    reference = wire(view)
                require(wire(view) == reference, "Changed answer or scope")
            trial(row, label, rev)
            rows[label] = row
        write(dict(index=index, order=order, samples=rows))
        if index % 20 == 0:
            print("Checked", index, "of", rounds, file=sys.stderr, flush=True)
    require(not state.exists() and bench.fingerprint(project) == tree, "Changed original fixture")
    checks = {}
    for key, count in CONFIG.items():
        checks[key] = bench.check_edges(files[key], count, project, env, rev)
        require(bench.fingerprint(project) == tree, "Changed fixture after controls")
    require(drivers() == header["drivers"] and all(lab.digest(p) == tools[k]["sha256"] for k, p in files.items()),
            "Changed build or method")
    write(dict(after=bench.environment(), checks=checks, tree=tree))


def audit(stream):
    digest = sha256()

    def take(final=False):
        raw = stream.readline(65537)
        require(0 < len(raw) <= 65536, "Incomplete or oversized capture")
        row = parse(raw)
        require(wire(row) == raw, "Noncanonical row")
        if not final:
            digest.update(raw)
        return row

    header = take()
    plan(header)
    samples = {k: [] for k in ARMS}
    for idx, order in enumerate(lab.cli.orders(list(ARMS), header["rounds"])):
        record = take()
        rows = record["samples"]
        require(set(rows) == set(order) and wire(record) == wire(dict(index=idx, order=order, samples=rows)),
                "Missing build or shifted round")
        for label in order:
            trial(rows[label], label, header["revision"])
            if idx:
                samples[label].append(rows[label])
    last = take()
    require(wire(last) == wire(dict(tree=header["tree"], checks=dict.fromkeys(CONFIG, bench.CHECKS),
                                   after=last["after"])), "Incomplete verification")
    require(take(True) == {"sha256": digest.hexdigest()} and not stream.read(1), "Changed or trailing evidence")
    return samples


def report(samples):
    result = {}
    for key, rows in samples.items():
        values = {field: lab.distribution([r[field] for r in rows]) for field in METRICS}
        for control in ("ordinary", "release", "rg4"):
            ratios = [r["wall_ns"] / b["wall_ns"] for r, b in zip(rows, samples[control], strict=True)]
            values[control] = dict(wins=sum(v < 1 for v in ratios), p50=lab.distribution(ratios)["p50"])
        result[key] = values
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    action = cli.add_mutually_exclusive_group(required=True)
    action.add_argument("--audit", type=Path)
    action.add_argument("--capture", type=Path)
    cli.add_argument("--release", type=Path)
    cli.add_argument("--builds", type=Path)
    cli.add_argument("--rounds", type=int, default=100, choices=[1, 100])
    args = cli.parse_args()
    if args.capture:
        require(args.release and args.builds and sys.flags.isolated and sys.dont_write_bytecode
                and "BOLT_MANAGED_POLICY" not in os.environ and __debug__, "Use -ISB and supply the trusted builds")
        os.umask(0o077)
        with args.capture.open("xb") as stream, tempfile.TemporaryDirectory(prefix="bolt-compact-") as tmp:
            digest = sha256()

            def write(item):
                raw = wire(item)
                require(stream.write(raw) == len(raw), "Incomplete write")
                stream.flush()
                digest.update(raw)

            capture(Path(tmp).resolve(), args.release.resolve(strict=True), args.builds, args.rounds, write)
            write(dict(sha256=digest.hexdigest()))
    with (args.capture or args.audit).open("rb") as stream:
        print(json.dumps(report(audit(stream)), sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
