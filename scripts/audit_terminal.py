#!/usr/bin/env python3
"""Audit alpha.7 Linux terminal receipts and their paired control without executing either build.

    python3 -EsB scripts/audit_terminal.py [--root evidence/alpha7]

The flood samples measure cooked echo within one command. The idle and paused
trials use fresh terminals. Memory numbers apply only to the sampled processes.
"""
import argparse
from contextlib import redirect_stdout
import json
from pathlib import Path
import re
import stat

import audit_commands
from audit_offline import binary_id, load, sha
from audit_platforms import CHECKER, LAB, VERSION
import bench_churn
import bench_commands
import bench_layout
import bench_welcome
from recorded_drivers import archived_map, historical_recorder
import check_chat
import check_chat_flow
import check_churn
import check_streams
from compare import distribution, require

CONTROL = "fdf7b235d259a3781f5cbafa2411ff10560cd69c"
# Same guest, different source fingerprint before the Linux page placement change.
CONTROL_CHECKER = "e4d3baef8b5aa76a38e72e6587a77e21f01d5658fb5588d7c987721de4d64292"
SAMPLES = 100
MIB = 1 << 20


def header(path, **expected):
    # The layout and churn readers expect complete, small local captures.
    def unique(pairs):
        fields = dict(pairs)
        require(len(fields) == len(pairs), f"Duplicate field in {path.name}")
        return fields

    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= 4 * MIB, f"Invalid capture {path.name}")
    with path.open("rb") as source:
        raw = source.readline(65536)
    require(raw.endswith(b"\n"), f"Incomplete header in {path.name}")
    h = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(h, dict) and all(h.get(k) == v and type(h.get(k)) is type(v) for k, v in expected.items()),
            f"Different input or sample plan in {path.name}")
    return h


def idle(path, binary):
    report = load(path)
    samples = report.pop("samples")
    require(report == dict(schema="bolt.terminal-idle/1", condition=check_chat.IDLE,
                           binary=binary, script=historical_recorder(check_chat))
            and isinstance(samples, list) and len(samples) == SAMPLES, "Different idle trial")
    for row in samples:
        require(set(row) == {"ready_us", "echo_us"} and type(row["ready_us"]) is int and row["ready_us"] > 0
                and type(row["echo_us"]) is int and row["echo_us"] >= 0, "Invalid idle timing")
    return {k: distribution(row[k] for row in samples) for k in ("ready_us", "echo_us")}


def streams(path, binary, platform):
    r = load(path)
    drivers = {p.name: sha(p) for p in (Path(check_streams.__file__), Path(check_chat.__file__), check_streams.CLIENT)}
    require(r["schema"] == "bolt.streams/1" and r["binary"] == binary and r["drivers"] == archived_map(drivers)
            and [r["os"], r["kernel"], r["machine"]] == platform and type(r["mib"]) is int and r["mib"] == 500,
            "Unexpected stream fixture")
    size = r["mib"] * MIB
    focus = size // 2 - 4096
    for arm, status in (("optional", "answered"), ("required", "unresolved")):
        trial = r[arm]
        m = trial["metrics"]
        pss = trial["memory"]["controller_pss_peak_sample_kib"]
        require(trial["status"] == status and all(type(trial[key]) is int for key in ("elapsed_us", "command_us"))
                and 0 < trial["elapsed_us"] <= trial["command_us"] and type(pss) is int and pss > 0
                and m["bytes_err"] == size and m["truncated"] is True and type(m["bytes_out"]) is int,
                f"Incomplete {arm} stream observation")
        d = m["diagnostics"]
        require(d["withheld"] is True and d["category"] is None and d["invalid_utf8_at"] is None
                and d["focus"] == [focus, focus + 16384]
                and d["lost"] == [[4096, focus], [focus + 16384, size - 32768]]
                and d["head_end"] == 4096 and d["tail_start"] == size - 32768, "Wrong diagnostic coverage")
    # The fixture writes 381 JSONL bytes in four events. The duplex arm
    # inserts one additional flood after the 83-byte thread/turn preamble.
    a, b = (r[k]["metrics"] for k in ("optional", "required"))
    require(a.get("stdout_lost") is None and a["bytes_out"] == 381
            and b["bytes_out"] == size + a["bytes_out"]
            and b["stdout_lost"] == [83 + 96 * 1024, b["bytes_out"]], "Incorrect required-stream gap")
    samples = r["optional"]["echo"]
    require(isinstance(samples, list) and len(samples) == SAMPLES, "Missing cooked echo observations")
    last = 0
    for i, row in enumerate(samples):
        require(set(row) == {"at_mib", "echo_us", "pss_kib"} and all(type(x) is int for x in row.values())
                and row["echo_us"] >= 0 and row["pss_kib"] > 0
                and max(last, 1 + i * (r["mib"] - 2) // SAMPLES) <= row["at_mib"] < r["mib"],
                "Invalid or out-of-flood echo observation")
        last = row["at_mib"]
    return dict(echo_us=distribution(x["echo_us"] for x in samples),
                echo_peak_pss_kib=max(x["pss_kib"] for x in samples), required=r["required"]["status"])


def churn(path, binary, kernel, cpu):
    header(path, binary=binary, script=sha(Path(bench_churn.__file__)), machine="x86_64", kernel=kernel, cpu=cpu,
           interval_ms=0, cycles=SAMPLES, pages=3, size_mib=4)
    result = check_churn.audit(path)
    require(result["complete"] and [r["sessions"] for r in result["samples"]] == [1, 10],
            "Expected both one and ten terminals")
    summary = {}
    for row in result["samples"]:
        require(max(row["pss_growth_kib"]) < 2048 and max(row["fds_growth"]) <= 0
                and max(row["threads_growth"]) <= 0, "Terminal retention guard failed")
        summary[str(row["sessions"])] = dict(pages=row["total_pages"], max_final_growth_kib=max(row["pss_growth_kib"]),
                                             peak_prompt_pss_kib=row["prompt_pss_peak_kib"])
    return summary


def prompt_pairs(folder, binaries, cycles):
    common = dict(binaries=binaries, cycles=cycles, copies=8)
    start, preview, layout = (folder / name for name in ("start.jsonl", "preview.jsonl", "layout.jsonl"))
    script = historical_recorder(bench_welcome)
    first = header(start, **common, script=script, schema=bench_welcome.SCHEMA)
    platform, cpu = first["platform"], first["cpu"]
    require(isinstance(platform, list) and len(platform) == 3 and platform[::2] == ["Linux", "x86_64"]
            and isinstance(cpu, str) and cpu and isinstance(platform[1], str) and platform[1], "Unknown Linux host")
    header(preview, **common, script=script, schema=bench_welcome.CONTINUOUS, platform=platform, cpu=cpu)
    for path in (start, preview):
        samples = bench_welcome.audit(path, require_continuous=path == preview)
        require(all(rows[0]["release"] == VERSION for rows in samples.values()), "Unexpected terminal release")
    header(layout, **common, script=sha(Path(bench_layout.__file__)), schema=bench_layout.SCHEMA, platform=platform)
    with redirect_stdout(None):
        memory = bench_layout.audit(layout)
    require(memory["control"][0]["checker"] == CONTROL_CHECKER and memory["trial"][0]["checker"] == CHECKER,
            "Wrong checker in the citation trial")
    return platform, cpu


def paired(folder, binaries):
    platform, cpu = prompt_pairs(folder, binaries, SAMPLES)
    fixed = None
    for core in (2, 3):
        path = folder / f"commands-{core}.jsonl"
        header(path, binaries=binaries, cycles=240, copies=8, affinity=[core], kernel=platform[1], cpu=cpu,
               launcher=sha(bench_commands.SOURCE), measure=sha(Path(bench_commands.__file__)))
        head, proof, _ = audit_commands.audit(path)
        # Live read IDs include the temporary file identity. The sealed ask
        # revision and the exact help outputs must agree across both CPUs.
        current = head["help"], proof["ask"]
        require(proof["version"] == "bh " + VERSION and (fixed is None or fixed == current),
                "Different command build, help or sealed evidence")
        fixed = current
    return platform, cpu


def audit(root: Path, sha256: str, control: str):
    require(sha256 != control and all(re.fullmatch("[0-9a-f]{64}", h) for h in (sha256, control)),
            "Expected two different executable hashes")
    folder = root / "terminal"
    binaries = dict(trial=sha256, control=control)
    platform, cpu = paired(folder, binaries)
    require(prompt_pairs(folder / "confirmation", binaries, 500) == (platform, cpu),
            "Unexpected host for the 500-pair confirmation")
    flow = folder / "flow.jsonl"
    h = header(flow, binary=sha256, version="bh " + VERSION, samples=SAMPLES)
    require(h["host"][:3] == platform, "Different flow host")
    stats = check_chat_flow.audit(flow, historical=True)
    check_chat_flow.check_limits(stats)
    return dict(binary=sha256, control=control, terminal_pairs_per_form=SAMPLES, confirmation_per_form=500,
                command_pairs_per_cpu_case=240,
                flow_p95_ns={k: v["p95"] for k, v in stats.items()}, idle=idle(folder / "chat.json", sha256),
                stream=streams(folder / "streams.json", sha256, platform),
                churn=churn(folder / "churn.jsonl", sha256, platform[1], cpu))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=LAB)
    args = cli.parse_args()
    try:
        directory = args.root / "terminal"
        meta, host = load(directory / "control.jsonl", lines=True)
        require(meta["schema"] == "bolt.build/1" and meta["checkpoint"] is True and meta["revision"] == CONTROL
                and host["label"] == "linux-x86_64" and host["target"] == "x86_64-unknown-linux-musl"
                and host["exit"] == 0, "Wrong Linux control")
        print(json.dumps(audit(args.root, binary_id(directory, None), host["sha256"]), indent=2))
    except (OSError, KeyError, ValueError, TypeError, IndexError, StopIteration, RecursionError) as error:
        cli.error(f"Invalid terminal evidence. {error}")
