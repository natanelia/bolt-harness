#!/usr/bin/env python3
"""Audit seven alpha.8 Linux PTY captures offline. No CLI, guest or service is started.

The idle editor, 100 keys within one command and 100 independent midstream
keystrokes are different conditions. Linux echoes cooked input during a task.
The editor handles input after the prompt returns. Neither measures display
paint. Controller PSS excludes the producer, kernel buffers and guest memory.
"""
import argparse
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import re
import stat

import audit_platforms as archive
import audit_platforms8 as platforms
import audit_terminal as terminal
import bench_welcome
from recorded_drivers import historical_recorder
import repeated_flood as flood
from audit_offline import load, sha
from compare import distribution
from check_evidence import require

LAB = platforms.LAB / "terminal"


def welcome(folder, binary, host, cpu, memory_limit):
    """Compare three forms separately. Live fixture IDs can differ between runs."""
    builds = dict(control=archive.LINUX_SHA, trial=binary)
    versions = dict(control=archive.VERSION, trial=platforms.VERSION)
    require(builds["control"] != binary, "Expected different control and trial binaries")
    result = dict(binaries=builds, versions=versions)
    for filename, label, continuous in (("start.jsonl", "sampled_at_prompt", False),
                                        ("preview.jsonl", "continuous", True)):
        path = folder / filename
        header = terminal.header(path, binaries=builds, platform=host, cpu=cpu, cycles=100, copies=8,
                                 script=historical_recorder(bench_welcome),
                                 schema=bench_welcome.CONTINUOUS if continuous else bench_welcome.SCHEMA)
        require(header["before"]["memory_limit"] == memory_limit
                and result.setdefault("quota", header["quota"]) == header["quota"], "Different prompt budgets")
        samples = bench_welcome.audit(path, require_continuous=continuous)
        result[label] = {}
        for form in bench_welcome.FORMS:
            result[label][form] = {}
            for arm, version in versions.items():
                rows = samples[form, arm]
                require(len(rows) == 100 and all(r["release"] == version for r in rows),
                        "Unexpected prompt release or trial count")
                metrics = dict(start_ns=distribution(r["start_ns"] for r in rows),
                               preview_pss_kib=distribution(r["preview"]["Pss"] for r in rows))
                if continuous:
                    metrics["elapsed_ns"] = distribution(r["elapsed_ns"] for r in rows)
                else:
                    metrics["prompt_pss_kib"] = distribution(r["prompt"]["Pss"] for r in rows)
                    metrics["prompt_anon_pss_kib"] = distribution(r["prompt"]["Pss_Anon"] for r in rows)
                    metrics["prompt_file_pss_kib"] = distribution(r["prompt"]["Pss_File"] for r in rows)
                result[label][form][arm] = metrics
    return result


def streams(path, binary, host):
    result = terminal.streams(path, binary, host)
    report = load(path)
    effects, peaks = set(), {}
    for arm in ("optional", "required"):
        trial = report[arm]
        metric = trial["metrics"]
        effect = metric["effect_id"]
        require(re.fullmatch("[0-9a-f]{32}", effect) and effect not in effects
                and type(metric["command_exit"]) is int and metric["command_exit"] == 0
                and metric["response_clock"] == "cli_stdout"
                and type(metric["first_byte_us"]) is int and 0 < metric["first_byte_us"] <= trial["elapsed_us"],
                "Expected distinct, completed synthetic stream commands")
        effects.add(effect)
        peaks[arm] = trial["memory"]["controller_pss_peak_sample_kib"]
    return dict(keys_in_one_task=terminal.SAMPLES, cooked_echo_us=result["echo_us"],
                required_gap_status=result["required"], echo_peak_pss_kib=result["echo_peak_pss_kib"],
                controller_peak_sample_kib=peaks)


def audit(binary=None, *, folder=LAB):
    """An aggregate caller can supply the already verified Linux executable digest."""
    if binary is None:
        _, builds = platforms.audit()
        binary = builds["linux-x86_64"]["sha256"]
    result, header = observations(folder, binary, platforms.VERSION)
    result["welcome"] = welcome(folder, binary, result["host"], result["cpu"], header["initial"]["memory_limit"])
    return result


def observations(folder, binary, version):
    """Five single-release trials. Return the host record for binding to a separate comparison."""
    require(re.fullmatch("[0-9a-f]{64}", binary), "Expected a Linux release digest")
    idle, flow, stream, churn, repeated = (folder / name for name in
        ("chat.json", "flow.jsonl", "streams.json", "churn.jsonl", "flood.jsonl"))
    # The JSONL headers below check both regular-file status and size.
    require(all(stat.S_ISREG(p.lstat().st_mode) for p in (idle, stream)),
            "Missing or linked terminal report")
    repeated_header = terminal.header(repeated, binary=binary, profile="full", platform="Linux",
                                      machine="x86_64", cycles=100, mib=500, warmup=1)
    kernel, cpu = repeated_header["kernel"], repeated_header["cpu"]
    host = ["Linux", kernel, "x86_64"]
    terminal.header(flow, binary=binary, version="bh " + version, samples=100,
                    host=[*host, repeated_header["python"]])
    churn_header = terminal.header(churn, binary=binary, cpu=cpu, kernel=kernel)
    require(churn_header["initial"]["memory_limit"] == repeated_header["initial"]["memory_limit"],
            "Different memory limits in the two stress workloads")
    # The standalone reader validates every row, driver, process/effect identity,
    # diagnostic boundary, warm-up, digest and summary before printing one object.
    output = io.StringIO()
    with redirect_stdout(output):
        flood.audit(repeated, None, "full", historical=True)
    independent = json.loads(output.getvalue())
    stats = terminal.check_chat_flow.audit(flow, historical=True)
    terminal.check_chat_flow.check_limits(stats)
    return dict(binary=binary, host=host, cpu=cpu,
                idle_editor_us=terminal.idle(idle, binary), paused_pty_ns=stats,
                single_stream=streams(stream, binary, host),
                independent_floods=dict(mib_each=500, samples=100, warmup_excluded=1, metrics=independent),
                burst_churn=terminal.churn(churn, binary, kernel, cpu),
                scope="Synthetic Linux PTYs. Cooked echo is kernel feedback during a command. "
                      "Independent editor echo follows prompt recovery. No display-paint or workload-wide memory measurement."), repeated_header


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--folder", type=Path, default=LAB)
    args = cli.parse_args()
    try:
        print(json.dumps(audit(folder=args.folder), indent=2, sort_keys=True, allow_nan=False))
    except (ValueError, OSError, TypeError, AttributeError, KeyError, IndexError, StopIteration, RecursionError) as exc:
        cli.error(f"Incomplete or inconsistent terminal reports. {exc}")
