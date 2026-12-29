#!/usr/bin/env python3
"""Exercise only the verified Linux local app bundle from an empty temporary installation."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_local_supervised as supervised
import check_local_welcome as welcome
import package_local as bundle
from package_local import require


def license_check(root):
    """Every linked and build dependency from the launcher has notices in the app."""
    command = ["cargo", "tree", "--locked", "--offline", "--target", "x86_64-unknown-linux-musl",
               "--prefix", "none", "--format", "{p}", "-e", "normal,build"]
    text = subprocess.check_output(command, cwd=root / bundle.LOCAL / "native", text=True)
    names = {tuple(row.split()[:2]) for row in text.splitlines()}
    require(("nymcode-local", "v"+bundle.VERSION) in names, "Wrong launcher version")
    names.remove(("nymcode-local", "v"+bundle.VERSION))
    transaction = (root / "THIRD_PARTY_NOTICES.txt").read_text().splitlines()
    require(names and all(any(line.startswith(f"{crate} {version}   ") for line in transaction)
                          and (root / "licenses/crates" / (crate + "-" + version[1:])).is_dir()
                          for crate, version in names), "Missing dependency notice")
    return len(names)


def run(options):
    require(sys.flags.isolated and ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0,
            "Use python3 -IB on Linux with child subreapers")
    expected = bundle.files(options.app, options.launcher, options.distribution, options.sha256)
    report = bundle.verify(options.archive, expected)
    with tempfile.TemporaryDirectory(prefix="nymcode-local-bundle-") as tmp:
        root = Path(tmp) / bundle.NAME
        # Materialize only known bytes. No archive extraction with attacker-controlled paths.
        for key, data in expected.items():
            path = root / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(bundle.header(key, data).mode)
        report["dependency_notices"] = license_check(root)
        report["restart"] = supervised.check(root, options.gguf, options.infer, cut=25 if options.infer else None)
        if options.gguf:
            report["welcome"] = welcome.check(root, options.gguf, options.infer, supervised=True)
        source = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        require(source == expected, "Changed installation")
        report.update(unchanged=True, fixture=options.gguf is None, first_request=options.infer or options.gguf is None,
                      shutdown=["SIGKILL", "/exit"])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    bundle.source_args(parser)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--gguf", type=Path, help="Optional pinned test model. Startup only by default.")
    parser.add_argument("--infer", action="store_true", help="Exercise first-request cancellation, recovery, worker cleanup and interactive setup.")
    options = parser.parse_args()
    if options.infer and not options.gguf:
        parser.error("--infer needs --gguf")
    print(json.dumps(run(options), sort_keys=True))


if __name__ == "__main__":
    main()
