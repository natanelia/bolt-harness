#!/usr/bin/env python3
"""Measure a two-request read against isolated, scripted local providers.

No user project, signed-in account, external network or model is involved.
Run on Linux x86-64 with bubblewrap and a private staging directory for Pi.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import tempfile

import bench_cli as cli
import bench_first_screen as tty
from compare import distribution, environment, require
import read_task_audit as oracle
import read_task_peer as peer

SCHEMA = "bolt.read-task/1"
SCOPE = ("Fresh Linux namespaces and CLI profiles. Single read-only synthetic source file. "
         "Two scripted local provider requests with native tool results. No inference, sign-in "
         "or external network. CLI fork to decoded evidence, answer pipe read, and clean exit.")
ARMS = ("bolt", "codex", "pi", "claude")
SEED = 450712
PEER = Path(peer.__file__)
LOCAL = PEER.parents[1] / "integrations/local/peer.py"
PYTHON = Path("/usr/bin/python3")
STDLIB = "/usr/lib/python3.13"
LIBS = ("libssl.so.3", "libcrypto.so.3", "libexpat.so.1", "libz.so.1", "libzstd.so.1",
        "libbz2.so.1.0", "liblzma.so.5", "libffi.so.8")
METRICS = ("first_ns", "evidence_ns", "answer_ns", "wall_ns", "maxrss_kib", "cpu_us")


def runtime():
    # Only the system interpreter's isolated standard library, never site packages.
    return [PYTHON, Path("/usr/bin/cat"), *(Path("/lib/x86_64-linux-gnu") / n for n in LIBS)]


def stage(folder):
    tty.profile(folder)
    shutil.copyfile(PEER, folder / "peer.py")
    subprocess.run(["/usr/bin/g++", "-std=c++23", "-DBOLT_READ_TASK", "-O2", cli.SOURCE,
                    "-o", folder / "timed"], check=True, timeout=60, cwd=folder, env=cli.HOST_ENV)
    project = folder / "project"
    project.mkdir()
    return project


def order(cycles):
    """Balanced positions and first-order carryover in four-round blocks."""
    rng = random.Random(SEED)
    yield 0, rng.sample(ARMS, len(ARMS))
    for block in range(0, cycles, 4):
        arms = rng.sample(ARMS, len(ARMS))
        rows = [[arms[(i+j) % 4] for j in (0, 1, 3, 2)] for i in range(4)]
        rng.shuffle(rows)
        for index, row in enumerate(rows, 1):
            if block + index <= cycles:
                yield block + index, row


def observe(arm, binary, node, folder, cycle):
    # Reuse each official package's exact runtime files and synthetic UID map
    # from the startup test. Replace the empty project with a read-only mount.
    command = tty.terminal_command(arm, binary, node, folder / "peer.py")
    split = command.index("--")
    prefix = command[:split]
    pos = prefix.index("/work")
    require(prefix[pos - 1] == "--tmpfs" and command[split + 1] == "/measure", "Unexpected CLI launcher")
    prefix[pos-1:pos+1] = ["--ro-bind", str(folder / "project"), "/work"]
    prefix += ["--new-session", "--setenv", "TERM", "dumb", "--setenv", "NO_COLOR", "1",
               "--ro-bind", str(folder / "timed"), "/timed",
               "--ro-bind", str(LOCAL), "/fixture.py", "--ro-bind", STDLIB, STDLIB]
    for path in runtime():
        prefix += ["--ro-bind", str(path), str(path)]
    argv = prefix + ["--", str(PYTHON), "-ISB", "/measure", arm, str(cycle)] + command[split+2:]
    cli.subreaper()
    code, out, err = cli.isolated(argv)
    if code or err:
        # The worker emits only validation failures. Avoid echoing tool output.
        trace = re.findall(rb'File "/measure", line (\d+)', err)
        raise ValueError(f"{arm} read fixture failed in round {cycle} at "
                         f"{','.join(x.decode() for x in trace)} (exit {code}, {len(err)} diagnostic bytes)")
    return peer.decode(out)


def sample_cycle(paths, node, folder, cycle, sequence):
    path = folder / "project" / "label.py"
    path.write_bytes(peer.fixture(cycle)[0].encode())
    for position, arm in enumerate(sequence):
        row = observe(arm, paths[arm], node, folder, cycle)
        row["position"] = position
        oracle.validate(row)
        require(row["arm"] == arm and row["cycle"] == cycle, "Mismatched task result")
        yield row


def identities(paths, node, folder):
    tools, drivers = cli.identities(paths, node, folder / "timed")
    tools["codex"]["package"] = {n: cli.pinned(p) for n, p in tty.codex_files(paths["codex"]).items()}
    runtime_files = tty.runtime_files(folder)
    runtime_files.update({str(p): p for p in runtime()})
    drivers.update(bench=cli.digest(Path(__file__)), tty=cli.digest(Path(tty.__file__)),
                   simulated=cli.digest(PEER), local=cli.digest(LOCAL), audit=cli.digest(Path(oracle.__file__)),
                   runtime={k: cli.pinned(p) for k, p in runtime_files.items()},
                   python=subprocess.check_output([PYTHON, "-IS", "-V"], env=cli.HOST_ENV).decode().strip())
    require(cli.digest(folder / "peer.py") == drivers["simulated"], "Changed staged fixture")
    return tools, drivers


def versions(paths, node):
    found = {}
    cli.subreaper()
    for arm, binary in paths.items():
        argv = cli.sandbox(arm, binary, ["--version"], node=node if arm == "pi" else None)
        code, out, err = cli.isolated(argv)
        require(code == 0, f"Cannot identify {arm}")
        found[arm] = cli.response(arm, "--version", out, err)[1]
        if arm == "pi":
            code, out, err = cli.isolated([*argv[:argv.index("--")+1], "/app/node", "--version"])
            require(code == 0 and not err, "Cannot identify Node.js")
            found["node"] = out.decode().strip()
    return found


def summary(rows):
    return {arm: {metric: distribution(s[metric] for s in rows[arm]) for metric in METRICS}
            for arm in ARMS}


def benchmark(paths, node, cycles, folder, stream):
    project = stage(folder)
    binaries, drivers = identities(paths, node, folder)
    series = hashlib.sha256()

    def write(value):
        raw = cli.encode(value)
        require(len(raw) <= cli.LIMIT and stream.write(raw) == len(raw), "Invalid write")
        stream.flush()
        series.update(raw)

    header = dict(schema=SCHEMA, scope=SCOPE, arms=ARMS, cycles=cycles, warmups=1,
                  protocols=peer.PROTOCOLS, tools=peer.TOOLS, prompt_sha256=peer.sha(peer.PROMPT),
                  binaries=binaries, drivers=drivers, versions=versions(paths, node), host=cli.host(),
                  seed=SEED, start=environment())
    write(header)
    rows = {arm: [] for arm in ARMS}
    for cycle, sequence in order(cycles):
        for sample in sample_cycle(paths, node, folder, cycle, sequence):
            write(sample)
            if cycle:
                rows[sample["arm"]].append(sample)
        require((project / "label.py").read_bytes() == peer.fixture(cycle)[0].encode(), "Source changed")
        if not cycle:
            print("Warm-up complete", flush=True)
        elif cycle % 10 == 0:
            print(f"Completed {cycle}/{cycles} matched rounds", flush=True)
    end = environment()
    require(identities(paths, node, folder) == (binaries, drivers), "Build or fixture changed")
    write(dict(summary=summary(rows), records_sha256=series.hexdigest(), end=end))


def validate_header(head):
    def sha(value):
        return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)

    def artifact(item):
        return sha(item["sha256"]) and type(item["bytes"]) is int and item["bytes"] > 0

    cycles, versions_ = head["cycles"], head["versions"]
    require(head["schema"] == SCHEMA and head["arms"] == list(ARMS) and head["scope"] == SCOPE
            and head["seed"] == SEED and head["warmups"] == 1 and head["tools"] == peer.TOOLS
            and head["protocols"] == peer.PROTOCOLS and head["prompt_sha256"] == peer.sha(peer.PROMPT)
            and type(cycles) is int and 1 <= cycles <= 500 and (cycles <= 4 or cycles % 4 == 0),
            "Unexpected read task or settings")
    require(head["host"]["machine"] == "x86_64" and head["host"]["os"] == "Linux"
            and set(versions_) == set(ARMS) | {"node"}
            and all(re.fullmatch(cli.VERSION[arm], versions_[arm]) for arm in ARMS)
            and re.fullmatch("v"+cli.SEMVER, versions_["node"]), "Invalid platform or version")
    tools = head["binaries"]
    require(set(tools) == set(ARMS) and all(map(artifact, tools.values())), "Missing executable")
    package = tools["codex"]["package"]
    require(set(package) == set(tty.CODEX_PARTS) and all(map(artifact, package.values())),
            "Incomplete Codex package")
    pi = tools["pi"]
    require(artifact(pi["node"]) and artifact(pi["modules"]) and pi["modules"]["entries"] > 0,
            "Incomplete Pi runtime")
    drivers = head["drivers"]
    files = set(tty.runtime_files(Path("."))) | set(map(str, runtime()))
    require(all(sha(drivers[k]) for k in ("wait4", "bwrap", "launcher", "script", "bench", "tty",
                                           "simulated", "local", "audit"))
            and set(drivers["libraries"]) == set(cli.LIBRARIES)
            and all(map(sha, drivers["libraries"].values()))
            and set(drivers["runtime"]) == files and all(map(artifact, drivers["runtime"].values()))
            and drivers["python"].startswith("Python 3.13."), "Missing runtime identity")


def audit(path):
    """Regenerate the fixture, check exact rows, then independently aggregate."""
    series = hashlib.sha256()
    rows = {arm: [] for arm in ARMS}
    with Path(path).open("rb") as source:
        def read(include=True):
            raw = source.readline(cli.LIMIT + 1)
            require(0 < len(raw) <= cli.LIMIT and raw.endswith(b"\n"), "Lost or oversized row")
            value = json.loads(raw)
            require(isinstance(value, dict) and raw == cli.encode(value), "Malformed row")
            if include:
                series.update(raw)
            return value

        try:
            head = read()
            validate_header(head)
            for cycle, sequence in order(head["cycles"]):
                for position, arm in enumerate(sequence):
                    row = read()
                    oracle.validate(row)
                    require((row["cycle"], row["position"], row["arm"]) == (cycle, position, arm),
                            "Changed or repeated CLI order")
                    if cycle:
                        rows[arm].append(row)
            result = summary(rows)
            last = read(False)
            require(set(last) == {"records_sha256", "summary", "end"}
                    and last["records_sha256"] == series.hexdigest()
                    and cli.encode(last["summary"]) == cli.encode(result)
                    and last["end"]["time_ns"] > head["start"]["time_ns"] and not source.read(1),
                    "Incorrect read task summary or trailing records")
        except (TypeError, AttributeError, KeyError, IndexError, OverflowError) as exc:
            raise ValueError("Incomplete read task evidence") from exc
    return head, result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in (*ARMS, "node"):
        parser.add_argument("--" + key, type=Path)
    parser.add_argument("--cycles", type=int)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--audit", type=Path)
    args = parser.parse_args()
    paths = {arm: getattr(args, arm) for arm in ARMS}
    if args.audit:
        if args.node or args.cycles is not None or args.out or any(paths.values()):
            parser.error("--audit accepts only an existing JSONL file")
        path = args.audit
    else:
        n = args.cycles
        if not (n and 1 <= n <= 500 and (n <= 4 or n % 4 == 0) and args.node and all(paths.values()) and args.out):
            parser.error("Supply all four CLI paths, --node, --out and --cycles 1–4 or a multiple of four up to 500")
        require(os.uname().machine == "x86_64" and os.uname().sysname == "Linux", "Linux x86-64 only")
        node = args.node.resolve(strict=True)
        paths = {k: v.resolve(strict=True) for k, v in paths.items()}
        path = args.out
        with tempfile.TemporaryDirectory(prefix="bolt-read-task-") as tmp, path.open("xb") as stream:
            benchmark(paths, node, n, Path(tmp), stream)
    head, result = audit(path)
    print(f"{head['cycles']} rounds. First request, evidence, answer, exit (p50/p95 ms), peak RSS (KiB)")
    for arm, stats in result.items():
        cells = []
        for key in METRICS[:-1]:
            scale = 1e6 if key.endswith("_ns") else 1
            cells.append("/".join(f"{stats[key][k]/scale:.2f}" for k in ("p50", "p95")))
        print(arm.ljust(8), *cells)


if __name__ == "__main__":
    main()
