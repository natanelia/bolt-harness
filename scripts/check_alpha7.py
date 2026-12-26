#!/usr/bin/env python3
"""Audit Bolt alpha.7 on Linux using the saved evidence. No model, guest, compiler or CLI is launched."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

import audit_addons
import audit_lanes
import audit_offline
import audit_platforms as platforms
import audit_terminal
import bench_code_mode
import check_addon_repair
import check_churn
import site_evidence
from audit_offline import load, sha
from bench_welcome import take
from check_evidence import ROOT, require
from compare import distribution

LAB = ROOT / "evidence/alpha7"
LINUX = "linux-x86_64"


def header(path):
    with path.open("rb") as stream:
        return take(stream)


def functional(root, binary):
    folder = root / "offline"
    peers = audit_offline.audit(folder)
    require(peers["binary"] == binary, "Offline reports refer to a different Linux build")
    report = check_addon_repair.audit_report(folder / "repair.json", binary)
    fix = report["fix"]
    require(fix["checker"] == platforms.CHECKER and
            sha(folder / "checkout.patch") == report["patch_sha256"],
            "Checkout checker or review patch differs from the retained result")
    return dict(providers=peers, addons=audit_addons.audit(root, binary),
                checkout=dict(candidate=fix["candidate"], passed=fix["after"]["passed"],
                              human_review=fix["review"], replay=report["check"]["status"]),
                lanes=audit_lanes.audit(root / "lanes"))


def code_mode(path, binary, *, version=platforms.VERSION):
    capture = header(path)
    require(capture["pairs"] == 100 and capture["script"] == sha(ROOT / "scripts/bench_code_mode.py")
            and capture["binary"] == dict(version="bh " + version, sha256=binary),
            "Unexpected Code Mode benchmark, executable or trial count")
    samples = bench_code_mode.audit(path)
    return {arm: dict(decisions=rows[0]["decisions"], wire_bytes=rows[0]["wire_bytes"],
                      process_ns=distribution(r["process_ns"] for r in rows))
            for arm, rows in samples.items()}


def match_clients(commands, discovery):
    clients = header(commands)["binaries"]
    rows = load(discovery, lines=True)
    require(len(clients) == len(rows) == 5 and {r["arm"] for r in rows} == set(clients),
            "Client comparison and MCP tests cover different CLIs")
    for row in rows:
        client = clients[row["arm"]]
        require(all(row[key] == client[key] for key in ("version", "sha256")),
                "Client comparison and MCP tests used different commands")
        if row["arm"] == "pi":
            require(client["node"]["sha256"] == row["node_sha256"]
                    and client["node"]["version"] == row["node"]
                    and client["modules"]["sha256"] == row["tree_sha256"],
                    "Different Pi runtime or installed modules")


def controls(root, binary):
    meta, row = load(root / "terminal/control.jsonl", lines=True)
    platforms.check_row(row)
    require(meta["revision"] == audit_terminal.CONTROL and meta["tools"] == platforms.TOOLS
            and meta["checkpoint"] is True and meta["schema"] == "bolt.build/1"
            and row["label"] == LINUX and row["sha256"] != binary, "Wrong layout control")
    return audit_terminal.audit(root, binary, row["sha256"])


def soak(path, binary, *, cycles=204):
    h = header(path)
    require(h["binary"] == binary and h["script"] == sha(ROOT / "scripts/bench_churn.py")
            and [h[k] for k in ("interval_ms", "cycles", "pages", "page_bytes", "size_mib")]
            == [300000, cycles, 3, 12288, 4], "Wrong paced workload or executable")
    result = check_churn.audit(path)
    sample, = result["samples"]
    require(result["complete"] and sample["sessions"] == 10 and sample["total_pages"] == 30 * cycles,
            "Incomplete ten-terminal retention exercise")
    require(max(sample["pss_growth_kib"]) < 2048 and max(sample["fds_growth"]) <= 0
            and max(sample["threads_growth"]) <= 0, "Paced terminal retention guard failed")
    return sample


def guest(root):
    # Preserve both outcomes from the same checkpoint-profile unit-test build.
    folder = root / "guest"
    require(sha(folder / "compile-load.txt") ==
            "630bee497f98533f14d832b5c6110a57738d727509eee6e9143f5b933d630bc8" and
            sha(folder / "quiet.txt") ==
            "855e11bb09c04fbbf3bc8356846cc63d0d1ec16075a817c553d34f8e33bc4409",
            "Guest workload evidence changed")
    return dict(compile_load=dict(python="passed", javascript="passed", typescript="limit-exceeded"),
                quiet=dict(python="passed", javascript="passed", typescript="passed"))


def formal(root):
    # The formal driver has its own imports. Run the trusted audit script in a
    # separate interpreter so neither set of helpers can shadow the other.
    p = subprocess.run([sys.executable, "-EsB", str(ROOT / "formal/audit.py"), str(root / "formal.json")],
                       capture_output=True, timeout=60)
    require(p.returncode == 0 and len(p.stdout) < 4096, "Formal evidence audit failed")
    return json.loads(p.stdout)


def audit(path=None, require_soak=False):
    meta, builds = platforms.audit(LAB)
    linux = builds[LINUX]
    binary = linux["sha256"]
    if path is not None:
        require(path.is_file() and path.stat().st_size == linux["bytes"] and sha(path) == binary,
                "Supplied executable differs from the measured Linux build")
    out = dict(revision=meta["revision"], targets=len(builds), linux_sha256=binary,
               executable_checked=path is not None, formal=formal(LAB), guest=guest(LAB),
               llvm_modules=sum(b["llvm_ir"]["modules"] for b in builds.values()))
    out.update(functional(LAB, binary))
    out["terminal"] = controls(LAB, binary)
    out["code_mode"] = code_mode(LAB / "terminal/code-mode.jsonl", binary)
    match_clients(LAB / "cli/commands.jsonl", LAB / "cli/mcp.jsonl")
    chart, files = site_evidence.inputs()
    out["chart_sha256"], out["checkout_boundaries"] = site_evidence.verify_pages(chart)
    require(all(p.is_file() for p in files), "Missing measurement archive input")
    out["chart_conditions"] = len(chart) - 1 + len(chart["commands"])
    paced = LAB / "terminal/soak.jsonl"
    out["paced"] = soak(paced, binary) if require_soak or paced.exists() else None
    return out


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--binary", type=Path, help="Also hash this Linux x86-64 executable without running it")
    cli.add_argument("--require-soak", action="store_true", help="Require the separate 17-hour terminal run")
    args = cli.parse_args()
    try:
        result = audit(args.binary, args.require_soak)
    except (OSError, KeyError, TypeError, ValueError, RecursionError, StopIteration,
            AttributeError, subprocess.TimeoutExpired) as error:
        cli.error(f"Incomplete or inconsistent evidence. {error}")
    print(json.dumps(result, indent=2, sort_keys=True))
