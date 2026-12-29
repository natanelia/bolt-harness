#!/usr/bin/env python3
"""Check a verified single-platform NymCode package offline. No account or project required."""
import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
# A trusted package contains these modules. Support isolated Python from any directory.
sys.path.insert(0, str(ROOT / "scripts"))
import check_host as host
import check_host_cancel as cancel
import check_vouchers as vouchers
from check_host import binary_id, require

FIELDS = ("binary_sha256", "bh_version", "bh_target", "host", "machine", "os_release")


def package_files(root):
    binary = root / ("nymcode.exe" if os.name == "nt" else "nymcode")
    manifest = root / "BUILD.json"
    for path in (binary, manifest):
        require(path.is_file() and not path.is_symlink(), f"Missing ordinary package file {path.name}")
    require(os.access(binary, os.X_OK), "Expected an executable nymcode")
    return binary, manifest


def citation(binary):
    server = runpy.run_path(str(ROOT / "integrations/mcp/checkout.py"))
    receipt = server["run"](server["definition"](binary))
    ref, = receipt["references"]
    # Keep the reviewed location and protocol. Omit ephemeral paths and task IDs.
    return dict(status=receipt["status"], tools=sorted(server["TOOLS"]), protocol=server["PROTOCOL"],
                path=ref["path"], line=ref["line"], host_changes=receipt["host_changes"])


def exercise(root):
    require("NYMCODE_MANAGED_POLICY" not in os.environ,
            "This disposable installation test is unavailable in a managed session")
    require("NYMCODE_MCP_FD" not in os.environ, "Run outside any existing MCP task")
    binary, manifest = package_files(root)
    build, label, identity = host.package(binary, manifest)
    before = binary_id(manifest)
    with tempfile.TemporaryDirectory(prefix="nymcode-host-") as home:
        portable = host.verify(binary, Path(home).resolve(), manifest)
    with tempfile.TemporaryDirectory(prefix="nymcode-vouchers-") as home:
        review = vouchers.exercise(binary, Path(home).resolve())
    mcp = citation(binary)
    with tempfile.TemporaryDirectory(prefix="nymcode-cancel-") as home:
        stop = cancel.exercise(binary, Path(home).resolve(), manifest)
    require(stop["manifest_checked"] is True and all(stop[k] == portable[k] for k in FIELDS)
            and portable["binary_sha256"] == identity == review["binary"]
            and portable["bh_version"] == build["version"] and portable["bh_target"] in host.TARGETS[label],
            "Checks disagree about the platform, build or executable")
    require(package_files(root) == (binary, manifest) and host.package(binary, manifest) == (build, label, identity)
            and binary_id(manifest) == before, "Package changed during installation check")
    return dict(schema="bolt.install/1", platform=label, build_sha256=before, checker=build["checker"],
                host=portable, vouchers=review, mcp=mcp, interrupt=stop, translation="not assessed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="Save the full report to a fresh file outside the package")
    args = parser.parse_args()
    try:
        if args.out:
            require(not args.out.exists() and not args.out.is_symlink()
                    and not args.out.resolve().is_relative_to(ROOT), "Choose a fresh path outside the package")
        report = exercise(ROOT)
        if args.out:
            with args.out.open("x", encoding="utf-8", newline="\n") as out:
                print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False), file=out)
    except (KeyError, ValueError, TypeError, OSError, RuntimeError, subprocess.SubprocessError) as err:
        parser.error(f"Installation check stopped. {err}")
    status, mcp = report["host"], report["mcp"]
    print(f'NymCode {status["bh_version"]} | {status["bh_target"]} | {len(status["passed"])} host checks passed')
    print(f'Voucher review | {report["vouchers"]["citations"]} citations | '
          f'MCP | {len(mcp["tools"])} read-only tools | {mcp["path"]}:{mcp["line"]}')
    print(f'Interrupt | exit {report["interrupt"]["exit"]} | no grants restored or effects replayed')
    print("Offline tests passed. Translation, provider access and guest execution remain untested.")


if __name__ == "__main__":
    main()
