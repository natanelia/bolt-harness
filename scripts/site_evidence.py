#!/usr/bin/env python3
"""Rebuild the interactive charts from audited local measurements. No new timings."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

import bench_cli
import bench_find_all
import bench_ranges
import bench_welcome
from compare import distribution, require

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "evidence" / "development"
START = LAB / "terminal-start"
BODY = LAB / "large-file"
TARGET = ROOT / "website" / "measurement-data.js"
CLI = LAB / "cli"
CLI_BUILD = "c7e005d"
NAMES = {"bolt": "Bolt", "codex": "Codex", "claude": "Claude Code", "agy": "Antigravity", "pi": "Pi"}


def command_views(path, revision, binary, records):
    """One panel per flag with the same tool order. Preserve measured round order."""
    header, stats = bench_cli.audit(path)
    require(header["cycles"] == 100 and header["binaries"]["bolt"]["sha256"] == binary,
            "Unexpected command trial count or Bolt build")
    views = []
    for flag in bench_cli.FLAGS:
        tools = []
        for arm, name in NAMES.items():
            rows = [r for r in records if r["cycle"] and r["arm"] == arm and r["flag"] == flag]
            require([r["cycle"] for r in rows] == list(range(1, 101)), "Missing CLI observation")
            series = {}
            for key in ("wall_ns", "maxrss_kib"):
                values = [r[key] for r in rows]
                require(distribution(values) == stats[flag][arm][key], "Command chart percentiles drifted")
                series[key] = values
            version = header["binaries"][arm]["version"]
            version = version.removeprefix("bh ").removeprefix("codex-cli ").removesuffix(" (Claude Code)")
            if "node" in header["binaries"][arm]:
                version += " · Node " + header["binaries"][arm]["node"]["version"]
            tools.append(dict(id=arm, name=name, version=version, bytes=rows[0]["output_bytes"],
                              stream=rows[0]["stream"], series=series))
        views.append(dict(id=flag[2:], label=flag, revision=revision, rounds=header["cycles"],
                          metrics=["wall_ns", "maxrss_kib"], tools=tools))
    return views


def inputs():
    files = {START / "README.md", BODY / "README.md", LAB / "grouped-search.md"}

    def read(path):
        files.add(path)
        with path.open("rb") as source:
            return list(map(json.loads, source))

    def build(path):
        header, record = read(path)
        require(header["revision"].startswith(path.stem) and record["exit"] == 0
                and record["label"] == "linux-x86_64" and record["llvm_ir"]["modules"] == 98,
                "Expected the reviewed Linux release capture")
        return record["sha256"]

    control = build(BODY / "b4b56f4.jsonl")
    trial = build(START / "77b59e8.jsonl")
    path = START / "paired.jsonl"
    header = read(path)[0]
    require(header["binaries"] == {"control": control, "trial": trial}
            and header["cycles"] == 100 and header["copies"] == 8, "Inconsistent startup build")
    samples = bench_welcome.audit(path)
    results = {}
    for name in ("bh", "chat", "tui"):
        results[name] = {arm: [r["start_ns"] for r in samples[name, arm]] for arm in ("trial", "control")}
        results[name]["memory"] = [r["prompt"]["Pss"] for r in samples[name, "trial"]]

    path = BODY / "excerpts-codex.jsonl"
    header, *rows, _ = read(path)
    require(header["binaries"]["bolt"]["sha256"] == control and header["kib"] == 32768,
            "Excerpt experiment changed")
    codex = header["binaries"]["codex"]["sha256"]
    stats = bench_ranges.audit(path, verbose=False)
    results["excerpts"] = measured(rows, stats, ("bolt", "codex", "sed"))
    for name, kib, count in (("small", 128, 1), ("medium", 8192, 1), ("large", 32768, 1),
                             ("tree", 4096, 8192)):
        path = (BODY / f"find-{kib}.jsonl" if count == 1 else LAB / f"find-all-{kib}-{count}.jsonl")
        header, *rows, _ = read(path)
        require((header["kib"], header["files"]) == (kib, count)
                and header["binaries"]["codex"]["sha256"] == codex
                and (count > 1 or header["binaries"]["bolt"]["sha256"] == control),
                "Search tool or workload changed")
        results[name] = measured(rows, bench_find_all.audit(path), ("group", "codex4", "rg4"))
    path = CLI / "commands.jsonl"
    _, *records, _ = read(path)
    files.add(CLI / "README.md")
    results["commands"] = command_views(path, CLI_BUILD, build(CLI / f"{CLI_BUILD}.jsonl"), records)
    return results, sorted(files)


def measured(rows, stats, keys):
    series = {key: [r["ns"] for r in rows if r["arm"] == key and r["trial"]] for key in keys}
    for key, values in series.items():
        require(len(values) == 100 and all(distribution(values)[k] == stats[key][k] for k in ("p50", "p95")),
                "Chart sample count or percentiles drifted")
    return series


def archive(destination, files):
    with zipfile.ZipFile(destination, "x", compression=zipfile.ZIP_DEFLATED) as out:
        for path in files:
            member = zipfile.ZipInfo(path.relative_to(ROOT).as_posix())
            out.writestr(member, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(destination) as check:
        require(check.testzip() is None and len(check.namelist()) == len(files)
                and all(check.read(p.relative_to(ROOT).as_posix()) == p.read_bytes() for p in files),
                "Evidence archive changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Replace the generated site data after audit")
    parser.add_argument("--archive", type=Path, help="Create a new ZIP of the underlying evidence")
    args = parser.parse_args()
    results, files = inputs()
    data = ("// Generated by scripts/site_evidence.py. Times in ns. Prompt PSS and command peak RSS in KiB.\n"
            "const timings = " + json.dumps(results, separators=(",", ":"), allow_nan=False) + ";\n").encode()
    if args.write:
        TARGET.write_bytes(data)
    require(TARGET.read_bytes() == data, "Stale site data. Review the inputs before using --write.")
    if args.archive:
        archive(args.archive, files)
    print(f"{len(results)-1 + len(results['commands'])} audited conditions. Chart SHA-256 {hashlib.sha256(data).hexdigest()}")


if __name__ == "__main__":
    main()
