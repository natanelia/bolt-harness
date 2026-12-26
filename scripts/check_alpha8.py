#!/usr/bin/env python3
"""Recompute the alpha.8 report from captured evidence, without launching a guest, CLI or model."""
import argparse
from collections import deque
import hashlib
import json
from pathlib import Path
import stat
import subprocess

import analyze_carrier
import audit_addons
import audit_addons8
import audit_formal8
import audit_lanes
import audit_offline
import audit_platforms8 as platforms
import audit_sessions8
import audit_tty8
import bench_direct_call
import bench_ranges
import check_addon_repair
import check_alpha7 as previous
import check_pricing8
import compare_recorded
from audit_offline import sha
from check_evidence import digest, require
from compare import distribution

LAB = platforms.LAB
VERSION = platforms.VERSION
# Binds the actual observations, including failed cases and all timed trials.
# A local digest checks consistency only. It cannot attest to authorship.
PIN = "a097f33878c62bae21a1c12cc8ad29c5c3d961caede2fe98b9f88242bf22044e"


def binding(root):
    """Bind the relative names and contents of evidence, excluding prose and the optional paced run."""
    parts = []
    for path in sorted(root.rglob("*")):
        name = path.relative_to(root).as_posix()
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            continue
        require(stat.S_ISREG(mode), "Expected a regular observation " + name)
        if path.suffix == ".md" or name == "terminal/soak.jsonl":
            continue
        require(0 < path.stat().st_size <= 16 * 1024 * 1024, "Invalid size for " + name)
        parts.extend((name.encode(), sha(path).encode()))
    require(parts, "No evidence")
    return digest("bolt.release-observations/1", *parts)


def output_loss(binary):
    """Bind both successful delivery and the observed failure to report cancellation."""
    with (LAB / "terminal/client-output.jsonl").open("rb") as stream:
        header, *rows = map(json.loads, stream)
    require(header["schema"] == "bolt.client-output/1" and header["binary"] == binary
            and header["driver"] == sha(Path(__file__).with_name("check_client_output.py"))
            and len(rows) == 6, "Incorrect client output probe")
    mismatches = []
    for row, (name, status, expected, refs) in zip(rows, [
            ("delivered", "answered", 0, 1), ("closed-final", "answered", 5, 1),
            ("closed-pages", "partial", 5, 0), ("paused-pages", "partial", 5, 0),
            ("interrupt-input", "cancelled", 130, 0), ("interrupt-pages", "cancelled", 130, 0)], strict=True):
        require(row["intact"] is True and row["case"] == name and row["recorded"] == status
                and row["expected_exit"] == expected and row["refs"] == refs
                and row["client_terminal"] is (name in ("delivered", "interrupt-input")),
                "Incorrect client output recovery")
        if row["actual_exit"] != expected:
            mismatches.append(name)
    require(mismatches == ["interrupt-pages"] and rows[-1]["actual_exit"] == 5
            and rows[-1]["decisions"] == 1, "Missing or different observed exit failure")
    return dict(probes=len(rows), exit_mismatches=mismatches, observed_exit=5, expected_exit=130,
                recorded=rows[-1]["recorded"], wait_ns=rows[-1]["wait_ns"])


def guest_and_auth():
    # These exact local fixtures ran on the checkpoint test executable. Do not
    # ascribe their results to a signed-in account or to another host profile.
    unit = audit_offline.load(LAB / "offline/login.json")["unit"]
    require(unit == "e582931db7926d4a2d7273f848d81c50b50e111cb4396b06a2523b4c1a279ab9"
            and sha(LAB / "guest/profiles.txt") == "84407ddf2463920fe0ef3cf787fcf49e5213470d89dd00e8ed2df36bc498f959"
            and sha(LAB / "offline/bedrock.txt") == "6fab074eca655de6cbf740380c8da2780ede1c9fd109bc1ce3a9545c94ccaed3",
            "Different checkpoint test executable or fixture results")
    return dict(unit=unit, guest=["python", "javascript", "typescript"], launcher_cleanup="passed",
                bedrock="local fixture", live_inference=False)


def carrier():
    folder = LAB / "lanes"
    expected = audit_offline.load(folder / "carrier.json")
    # These two state sizes are bound by the capture digest. Their independent
    # recomputation needs the optional guest bundle, unlike the event intervals.
    expected.pop("checkpoint_bytes")
    measured = analyze_carrier.analyze(folder, None, None, None)
    require(measured == expected, "Carrier timing does not match the task traces")
    return measured["control"]


def functional(binary):
    folder = LAB / "offline"
    peers = audit_offline.audit(folder)
    require(peers["binary"] == check_pricing8.BINARY == binary, "Wrong controller in checkout reports")
    report = check_addon_repair.audit_report(folder / "repair.json", binary)
    fix = report["fix"]
    reviewed = check_pricing8.audit(LAB / "pricing")
    attempts = {key: dict(status=r["status"], passed=r["after"]["passed"], total=r["after"]["total"])
                for key, r in reviewed.items()}
    return dict(offline=peers, clients=audit_addons.audit(LAB, binary, version=VERSION),
                tools=audit_addons8.audit(), checkout=dict(candidate=fix["candidate"],
                passed=fix["after"]["passed"], review=fix["review"], replay=report["check"]["status"],
                patch=report["patch_sha256"], cases=attempts), lanes=audit_lanes.audit(LAB / "lanes"),
                carrier=carrier())


def read_peak(binary):
    """Compare fresh-process peak RSS on identical reads, separate from warm terminal PSS."""
    folder = LAB / "files"
    path = folder / "read-peak.jsonl"
    stats = bench_ranges.audit(path, verbose=False)
    expected = previous.header(folder / "excerpts.jsonl")
    h = previous.header(path)
    keys = ("cycles", "kib", "source", "lines", "output_bytes", "output", "host", "cpu", "quota")
    require(all(h[k] == expected[k] for k in keys)
            and (h["kib"], h["cycles"], h["output_bytes"]) == (32768, 100, 2048)
            and h["arms"] == ["bolt", "control"]
            and h["script"] == sha(Path(bench_ranges.__file__))
            and h["driver"]["source"] == sha(Path(bench_ranges.__file__).with_name("measure_child.cpp"))
            and h["binaries"]["bolt"]["sha256"] == binary
            and h["binaries"]["control"]["sha256"] == previous.platforms.LINUX_SHA,
            "Peak read and file excerpts need the same approved workload and binaries")
    result = {}
    with path.open("rb") as source:
        next(source)
        rows = [json.loads(line) for line in source]
    for arm in h["arms"]:
        selected = [r for r in rows if r.get("arm") == arm and r["trial"] > 0]
        require(len(selected) == h["cycles"], "Incomplete memory observations")
        result[arm] = dict(wall_ns=stats[arm],
                           cpu_us=distribution(r["cpu_us"] for r in selected),
                           peak_rss_kib=distribution(r["maxrss_kib"] for r in selected))
    return result


def check_launch_files(note, before, after, finished):
    """Bind the samefile observation to two sweeps. It cannot measure page sharing."""
    start = before["start"]["time_ns"]
    require(note["schema"] == "bolt.screen-files/1" and note["same_file"] is False
            and note["paced_start_ns"] < start < after["start"]["time_ns"] < note["observed_ns"] < finished,
            "Incorrect file identity observation or interval")
    for key, head in (("shared", before), ("separate", after)):
        record = note[key]
        file = record["file"]
        require(record["start_ns"] == head["start"]["time_ns"] and file["mtime_ns"] < start
                and all(file[k] == head["binaries"]["bolt"][k] for k in ("bytes", "sha256")),
                "Incorrect screen file or campaign")


def screen_memory(directory):
    """Shared and separate Bolt files in successive five-client campaigns."""
    bench = compare_recorded.bench_first_screen
    shared_path = directory / "pss-shared.jsonl"
    separate_path = directory / "pss.jsonl"
    before, shared = bench.audit_pss(shared_path)
    after, separate = bench.audit_pss(separate_path)
    require(sha(shared_path) != sha(separate_path)
            and before["start"]["time_ns"] < after["start"]["time_ns"]
            and all(before[k] == after[k] for k in ("cycles", "host", "binaries", "drivers", "versions",
                                                     "schema", "scope", "markers", "environment", "seed"))
            and before["cycles"] == 100,
            "Different screen trial method or reused observations")
    with separate_path.open("rb") as stream:
        tail, = deque(stream, maxlen=1)
    check_launch_files(audit_offline.load(directory / "pss-files.json"), before, after,
                       json.loads(tail)["end"]["time_ns"])
    return {"shared_bolt": shared, "separate_bolt": separate}


def measurements(binary):
    cli, term = LAB / "cli", LAB / "terminal"
    previous.match_clients(cli / "commands.jsonl", cli / "mcp.jsonl")
    table = compare_recorded.report(platforms)
    require(bench_direct_call.BINARY == binary and bench_direct_call.VERSION == "bh " + VERSION,
            "Wrong named call executable")
    # The page has its own renderer. Check the exact values in the shipped script too.
    import site_cli
    charts, files = site_cli.inputs()
    data = site_cli.chart_bytes(charts)
    require(site_cli.TARGET.read_bytes() == data, "The CLI chart differs from the trials")
    site_cli.check_page(site_cli.TARGET.with_name("measurements.html").read_bytes())
    site_cli.verify_prompt(charts=charts)
    chart = dict(conditions=len(charts) - 1 + len(charts["commands"]),
                 reports=len(files), sha256=hashlib.sha256(data).hexdigest())
    return dict(cli=table.splitlines(), screen_memory=screen_memory(cli),
                chart=chart, sessions=audit_sessions8.audit(),
                tty=audit_tty8.audit(binary), read_peak=read_peak(binary),
                code_mode=previous.code_mode(term / "code-mode.jsonl", binary, version=VERSION),
                direct_call=bench_direct_call.audit(term / "direct-call.json"))


def paced(binary, required):
    path = LAB / "terminal/soak.jsonl"
    if not (required or path.exists() or path.is_symlink()):
        return None
    require(stat.S_ISREG(path.lstat().st_mode), "Missing or linked retention report")
    sample = previous.soak(path, binary, cycles=168)
    paced_header = previous.header(path)
    baseline = previous.header(path.with_name("churn.jsonl"))
    require(all(paced_header[k] == baseline[k] for k in ("cpu", "threads", "kernel", "machine"))
            and paced_header["initial"]["memory_limit"] == baseline["initial"]["memory_limit"],
            "Paced and unpaced terminal runs require the same host profile")
    return dict(sample, sha256=sha(path))


def audit(path=None, *, require_soak=False, capture=None):
    meta, builds = platforms.audit(capture=capture)
    linux = builds["linux-x86_64"]
    binary = linux["sha256"]
    if path is not None:
        require(path.is_file() and path.stat().st_size == linux["bytes"] and sha(path) == binary,
                "Expected the measured Linux x86-64 release")
    require(binding(LAB) == PIN, "Missing or changed alpha.8 observations")
    out = dict(schema="bolt.alpha8/1", revision=meta["revision"], version=VERSION, targets=len(builds),
               llvm_modules=sum(row["llvm_ir"]["modules"] for row in builds.values()),
               linux_sha256=binary, executable_checked=path is not None, capture_checked=capture is not None,
               observations=PIN, formal=audit_formal8.audit(), fixtures=guest_and_auth())
    out["client_output"] = output_loss(binary)
    out.update(functional(binary))
    out.update(measurements(binary))
    out["paced"] = paced(binary, require_soak)
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, help="Hash this Linux x86-64 executable without running it")
    parser.add_argument("--capture", type=Path, help="Also verify all executables in a local package_ir capture")
    parser.add_argument("--require-soak", action="store_true", help="Require the 14-hour ten-terminal exercise")
    args = parser.parse_args()
    try:
        result = audit(args.binary, require_soak=args.require_soak, capture=args.capture)
    except (ValueError, OSError, KeyError, TypeError, AttributeError, RecursionError, IndexError,
            StopIteration, OverflowError, subprocess.TimeoutExpired) as exc:
        parser.error(f"Incomplete or inconsistent evidence. {exc}")
    print(json.dumps(result, sort_keys=True, indent=2, allow_nan=False))
