#!/usr/bin/env python3
"""Prepare the same Rust tests for offline ARM Linux and Wine trials.

The two target test executables come from Cargo's artifact messages. The
process suite will launch a separate release binary at a fixed guest path.
No release source or test assertion is rewritten.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess

from package import ROOT, TARGETS, command, inspect_native, require, sha

GUEST_PATHS = {"linux-arm64": "/bin/bh", "windows-x86_64": r"Z:\tmp\home\bh.exe",
               "windows-arm64": r"Z:\tmp\home\bh.exe"}


def build(profile, out):
    target = TARGETS[profile]
    dest = out/profile
    dest.mkdir(mode=0o700, exist_ok=False)
    env = dict(os.environ, BOLT_RELOCATED_TEST_CLI=GUEST_PATHS[profile], CARGO_PROFILE_DEV_DEBUG="0",
               CARGO_PROFILE_DEV_STRIP="symbols", CARGO_PROFILE_DEV_INCREMENTAL="false")
    env.pop("BOLT_TRUSTED_GUEST", None)
    print("Building offline test harnesses for "+target, flush=True)
    raw = subprocess.check_output(["cargo", "zigbuild", "--target", target, "--locked", "--offline", "--tests",
                                   "--message-format", "json-render-diagnostics"], cwd=ROOT, env=env)
    files = {}
    suffix = ".exe" if profile.startswith("windows") else ""
    for line in raw.splitlines():
        event = json.loads(line)
        if event["reason"] != "compiler-artifact" or not event["profile"]["test"] or not event["executable"]:
            continue
        name = {"bh": "unit", "cli": "cli"}[event["target"]["name"]]+suffix
        require(name not in files, "Duplicate test executable")
        data = Path(event["executable"]).read_bytes()
        inspect_native(profile, data, test_harness=True)
        with (dest/name).open("xb") as handle:
            handle.write(data)
        files[name] = sha(data)
    require(set(files) == {"cli"+suffix, "unit"+suffix}, "Missing Cargo output")
    meta = dict(schema="bolt.compat.tests/1", compiler=command("rustc", "--version"), target=target,
                cli=GUEST_PATHS[profile], tests_sha256=sha((ROOT/"tests/cli.rs").read_bytes()), files=files)
    (dest/"tests.json").write_text(json.dumps(meta, sort_keys=True, indent=2)+"\n", encoding="utf-8")
    print(profile+"   ready", flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--profile", choices=tuple(GUEST_PATHS))
    args = p.parse_args()
    out = args.out.absolute()
    out.mkdir(mode=0o700, exist_ok=False)
    for profile in ([args.profile] if args.profile else GUEST_PATHS):
        build(profile, out)


if __name__ == "__main__":
    main()
