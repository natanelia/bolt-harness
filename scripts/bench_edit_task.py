#!/usr/bin/env python3
"""One native exact edit per CLI per fresh offline Linux sandbox. No inference.

Use --audit PATH to reconstruct the expected bytes, check every row and
recompute each percentile without launching the tools.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

import bench_port_session as revisions
import bench_read_task as setup
from bench_read_task import ARMS, cli, order, tty
from compare import distribution, environment, require
import edit_task_audit as oracle
import edit_task_peer as peer

SCHEMA = "bolt.edit-task/1"
SCOPE = ("A fresh Linux namespace and disposable project per CLI, scripted local providers, "
         "no live inference. One read and one approved native edit. Independently check full bytes, "
         "including Bolt’s private export. CLI fork to final result, exit and materialized artifact.")
METRICS = ("first_ns", "evidence_ns", "edit_reply_ns", "edit_ack_ns", "result_ns", "wall_ns",
           "artifact_ns", "maxrss_kib", "cpu_us")
WORKER = Path(peer.__file__).resolve()
DRIVER = Path(__file__).resolve()
CHECKS = peer.contract()


def valid_count(n):
    return type(n) is int and 1 <= n <= 500 and (n <= 4 or n % 4 == 0)


def stage(root):
    # Reuse the same wait4 launcher, runtime and fresh profiles as the read workload.
    setup.stage(root)
    require(CHECKS == oracle.compact(oracle.CONTRACT), "Checker differs from the independent oracle")
    (root / "worker").write_bytes(WORKER.read_bytes())
    (root / "checks").write_bytes(CHECKS)


def command(arm, binary, node, root, cycle):
    native = tty.terminal_command(arm, binary, node, root / "worker")
    index = native.index("--")
    prefix = native[:index]
    at = prefix.index("/work")
    require(prefix[at-1] == "--tmpfs" and native[index+1] == "/measure", "Unexpected workspace or launcher")
    prefix += ["--new-session", "--setenv", "TERM", "dumb", "--setenv", "NO_COLOR", "1",
               "--ro-bind", str(root / "timed"), "/timed",
               "--ro-bind", str(root / "peer.py"), "/fixture/read_task_peer.py",
               "--ro-bind", str(root / "checks"), peer.CHECKS,
               "--ro-bind", str(setup.LOCAL), "/fixture.py",
               "--ro-bind", setup.STDLIB, setup.STDLIB]
    for path in setup.runtime():
        prefix += ["--ro-bind", str(path), str(path)]
    return prefix + ["--", str(setup.PYTHON), "-ISB", "/measure", arm, str(cycle)] + native[index+2:]


def observe(arm, binary, node, root, cycle, position):
    cli.subreaper()
    code, out, err = cli.isolated(command(arm, binary, node, root, cycle))
    if code or err:
        trace = re.findall(rb'File "/measure", line (\d+)', err)
        raise ValueError(f"{arm} edit failed in round {cycle} at {','.join(x.decode() for x in trace)} "
                         f"(exit {code}, {len(err)} diagnostic bytes)")
    row = peer.decode(out)
    require("position" not in row and (row["arm"], row["cycle"]) == (arm, cycle), "Mismatched edit run")
    row["position"] = position
    oracle.validate(row)
    return row


def identities(paths, node, root):
    binaries, drivers = setup.identities(paths, node, root)
    drivers.update(edit_script=cli.digest(DRIVER), edit_worker=cli.digest(WORKER),
                   edit_audit=cli.digest(Path(oracle.__file__)), revision_codec=cli.digest(Path(revisions.__file__)),
                   acceptance=cli.digest(root / "checks"))
    require(cli.digest(root / "worker") == drivers["edit_worker"] and (root / "checks").read_bytes() == CHECKS,
            "Changed staged edit fixture")
    return binaries, drivers


def summary(rows):
    results = {}
    for arm in ARMS:
        metrics = METRICS + (("export_ns",) if arm == "bolt" else ())
        stats = {key: distribution(r[key] for r in rows[arm]) for key in metrics}
        stats["metadata_fallback_runs"] = sum(r["metadata_fallback"] for r in rows[arm])
        results[arm] = stats
    return results


def benchmark(paths, node, cycles, root, stream):
    stage(root)
    binaries, drivers = identities(paths, node, root)
    series = hashlib.sha256()

    def write(value):
        raw = cli.encode(value)
        require(len(raw) <= cli.LIMIT and stream.write(raw) == len(raw), "Invalid evidence write")
        stream.flush()
        series.update(raw)

    write(dict(schema=SCHEMA, scope=SCOPE, arms=ARMS, cycles=cycles, warmups=1, seed=setup.SEED,
               protocols=peer.read.PROTOCOLS, tools=peer.TOOLS, prompt_sha256=peer.sha(peer.PROMPT),
               binaries=binaries, drivers=drivers, versions=setup.versions(paths, node),
               host=cli.host(), start=environment()))
    rows = {arm: [] for arm in ARMS}
    for cycle, sequence in order(cycles):
        for position, arm in enumerate(sequence):
            sample = observe(arm, paths[arm], node, root, cycle, position)
            write(sample)
            if cycle:
                rows[arm].append(sample)
        if not cycle:
            print("Warm-up complete", flush=True)
        elif cycle % 10 == 0:
            print(f"Completed {cycle}/{cycles} matched rounds", flush=True)
    end = environment()
    require(identities(paths, node, root) == (binaries, drivers), "Build or benchmark changed")
    write(dict(summary=summary(rows), records_sha256=series.hexdigest(), end=end))


def validate_header(head):
    def sha(value):
        return isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value)

    def artifact(item):
        return sha(item["sha256"]) and type(item["bytes"]) is int and item["bytes"] > 0

    require(head["schema"] == SCHEMA and head["scope"] == SCOPE and head["arms"] == list(ARMS)
            and valid_count(head["cycles"]) and head["seed"] == setup.SEED
            and type(head["warmups"]) is int and head["warmups"] == 1
            and head["prompt_sha256"] == peer.sha(peer.PROMPT)
            and head["protocols"] == peer.read.PROTOCOLS and head["tools"] == peer.TOOLS,
            "Unexpected edit settings")
    versions = head["versions"]
    require(head["host"]["machine"] == "x86_64" and head["host"]["os"] == "Linux"
            and set(versions) == set(ARMS) | {"node"}
            and all(re.fullmatch(cli.VERSION[arm], versions[arm]) for arm in ARMS)
            and re.fullmatch("v" + cli.SEMVER, versions["node"]), "Invalid platform or version")
    binaries = head["binaries"]
    require(set(binaries) == set(ARMS) and all(map(artifact, binaries.values())), "Incomplete CLI identity")
    package = binaries["codex"]["package"]
    pi = binaries["pi"]
    require(set(package) == set(tty.CODEX_PARTS) and all(map(artifact, package.values()))
            and artifact(pi["node"]) and artifact(pi["modules"])
            and type(pi["modules"]["entries"]) is int and pi["modules"]["entries"] > 0,
            "Incomplete distribution")
    files = set(tty.runtime_files(Path("."))) | set(map(str, setup.runtime()))
    drivers = head["drivers"]
    require(all(sha(drivers[k]) for k in ("wait4", "bwrap", "launcher", "script", "bench", "tty", "simulated",
                                         "local", "audit", "edit_script", "edit_worker", "edit_audit",
                                         "revision_codec"))
            and set(drivers["libraries"]) == set(cli.LIBRARIES)
            and all(map(sha, drivers["libraries"].values()))
            and set(drivers["runtime"]) == files and all(map(artifact, drivers["runtime"].values()))
            and drivers["python"].startswith("Python 3.13.")
            and drivers["acceptance"] == hashlib.sha256(oracle.compact(oracle.CONTRACT)).hexdigest(),
            "Missing runtime or changed acceptance fixture")


def audit(path):
    series = hashlib.sha256()
    rows = {arm: [] for arm in ARMS}
    checkers = set()
    with Path(path).open("rb") as stream:
        def take(include=True):
            raw = stream.readline(cli.LIMIT + 1)
            require(0 < len(raw) <= cli.LIMIT and raw.endswith(b"\n"), "Lost or oversized record")
            obj = json.loads(raw)
            require(type(obj) is dict and raw == cli.encode(obj), "Malformed edit record")
            if include:
                series.update(raw)
            return obj

        try:
            head = take()
            validate_header(head)
            for cycle, sequence in order(head["cycles"]):
                for position, arm in enumerate(sequence):
                    sample = take()
                    oracle.validate(sample)
                    require((sample["cycle"], sample["position"], sample["arm"]) == (cycle, position, arm),
                            "Missing, duplicated or reordered edit")
                    if arm == "bolt":
                        checkers.add(sample["artifact"]["receipt"]["checker"])
                    if cycle:
                        rows[arm].append(sample)
            result = summary(rows)
            trailer = take(False)
            require(len(checkers) == 1 and set(trailer) == {"records_sha256", "summary", "end"}
                    and trailer["records_sha256"] == series.hexdigest()
                    and cli.encode(trailer["summary"]) == cli.encode(result)
                    and trailer["end"]["time_ns"] > head["start"]["time_ns"] and not stream.read(1),
                    "Changed checker, incomplete edit summary or trailing data")
        except (TypeError, AttributeError, KeyError, IndexError, OverflowError) as exc:
            raise ValueError("Incomplete edit evidence") from exc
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
        if not (valid_count(args.cycles) and args.node and all(paths.values()) and args.out):
            parser.error("Supply all four CLI paths, --node, --out and --cycles 1–4 or a multiple of four up to 500")
        require(os.uname().machine == "x86_64" and os.uname().sysname == "Linux", "Linux x86-64 only")
        node = args.node.resolve(strict=True)
        paths = {k: v.resolve(strict=True) for k, v in paths.items()}
        path = args.out
        with tempfile.TemporaryDirectory(prefix="bolt-edit-task-") as tmp, path.open("xb") as stream:
            benchmark(paths, node, args.cycles, Path(tmp), stream)
    header, results = audit(path)
    print(f"{header['cycles']} rounds. Read, edit acknowledgment, result, exit, artifact (p50/p95 ms), peak RSS (KiB)")
    for arm, stats in results.items():
        cells = []
        for metric in ("evidence_ns", "edit_ack_ns", "result_ns", "wall_ns", "artifact_ns", "maxrss_kib"):
            scale = 1e6 if metric.endswith("_ns") else 1
            cells.append("/".join(f"{stats[metric][k]/scale:.2f}" for k in ("p50", "p95")))
        print(arm.ljust(8), *cells)
    print("Codex metadata fallback in", results["codex"]["metadata_fallback_runs"], "measured runs")


if __name__ == "__main__":
    main()
