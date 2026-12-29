#!/usr/bin/env python3
"""Smoke test an operator-selected compatibility image without host mounts."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile

from console_evidence import console_evidence
from fault_lab import engine_args
from package import TARGETS, inspect_native, require, sha
from build_compat_tests import GUEST_PATHS

ROOT = Path(__file__).resolve().parents[1]

WINDOWS_SETUP = r"""
set -eu
export HOME=/tmp/home WINEPREFIX=/tmp/home/prefix
export XDG_RUNTIME_DIR=/tmp/home WINEDEBUG=-all,err+module WINEDLLOVERRIDES=mscoree,mshtml=
cd /tmp/home
chmod 0700 bh.exe
runner=$(command -v wine64 || command -v wine)
"$runner" --version
if [ -n "${WINESERVER-}" ]; then "$WINESERVER" -p600; fi
"""

CONSOLE = WINDOWS_SETUP + r"""
chmod 0700 console.exe
"$runner" /tmp/home/bh.exe doctor
"$runner" /tmp/home/console.exe 'Z:\tmp\home\bh.exe' --pipes
export TERM=dumb
if [ -x /usr/local/bin/bolt-terminal ]; then
  cmp /usr/local/bin/bolt-terminal terminal
  /usr/local/bin/bolt-terminal "$runner"
else
  test -n "$WINESERVER"
  /tmp/home/terminal "$runner"
fi
"""

WINDOWS = WINDOWS_SETUP + r"""
bh() {
  if [ -n "${WINESERVER-}" ]; then printf 'Console command  %s\n' "$*" >&2; fi
  "$runner" /tmp/home/bh.exe "$@"
}
bh --version
bh doctor
for lang in python javascript typescript; do
  bh fixture --language "$lang" --out "$lang"
  bh preview --base "$lang" --patch "$lang/both-removed.patch" --json > /tmp/view
  grep -q '"disagreements":1' /tmp/view
  grep -q '"verification":"not_run"' /tmp/view
  for sample in correct clear-all; do
    bh preview --language "$lang" --example "$sample" --json >/tmp/view
    grep -q '"status":"answered"' /tmp/view
  done
  echo "$lang · 3 static previews passed"
done
bh ask --base python --path graph.py --query return --query gone
bh preview --example both-removed
bh review --bundle python-patch
if bh --state private demo; then exit 1; else test "$?" = 2; fi
if [ -f unit.exe ] && [ -f cli.exe ]; then
  "$runner" /tmp/home/unit.exe --test-threads=1
  "$runner" /tmp/home/cli.exe --test-threads=1
fi
echo WIN-COMPAT-PASS
"""


def read_tests(directory, profile):
    info = (directory/"tests.json").read_bytes()
    require(len(info) < 4096, "Oversized test manifest")
    meta = json.loads(info)
    require(meta["schema"] == "bolt.compat.tests/1" and meta["target"] == TARGETS[profile]
            and meta["cli"] == GUEST_PATHS[profile]
            and meta["tests_sha256"] == sha((ROOT/"tests/cli.rs").read_bytes()), "Test source drift")
    suffix = "" if profile == "linux-arm64" else ".exe"
    result = {}
    for name in ("unit"+suffix, "cli"+suffix):
        path = directory/name
        require(path.is_file() and not path.is_symlink() and path.stat().st_size < 16*1024*1024,
                "Missing or oversized test executable")
        data = path.read_bytes()
        require(sha(data) == meta["files"][name], "Changed test executable")
        inspect_native(profile, data, test_harness=True)
        result[name] = data
    return result


def payload(binary, arm, bundle, tests, windows_arm, script=WINDOWS):
    body = io.BytesIO()
    with tarfile.open(fileobj=body, mode="w") as t:
        def member(name, data, mode=0o755):
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            entry.mode = mode
            t.addfile(entry, io.BytesIO(data))
        if windows_arm:
            member("run.sh", script.encode(), 0o555)
        member("bin/bh" if arm else "bh.exe", binary)
        for name, data in tests.items():
            member(("bin/" if arm else "")+name, data)
        files = ["base.json", "receipt.json", "change.patch", "COMPLETE"] if bundle else []
        for name in files:
            path = bundle/name
            require(path.is_file() and not path.is_symlink() and path.stat().st_size < 65536,
                    "Missing or oversized bundle member")
            member(("tmp/" if arm else "")+"python-patch/"+name, path.read_bytes(), 0o644)
    return body.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True, choices=tuple(GUEST_PATHS))
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--bundle", type=Path, default=ROOT/"evidence/acceptance/python-patch")
    parser.add_argument("--image", required=True, help="Full image ID of the trusted compatibility environment")
    parser.add_argument("--out", type=Path, required=True, help="Fresh transcript path")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--tests", type=Path, help="Trusted Rust test output from build_compat_tests.py")
    modes.add_argument("--console-probe", type=Path, help="Instead run the trusted Windows console fixture")
    parser.add_argument("--terminal-helper", type=Path, help="Static Linux terminal wrapper for the console probe")
    args = parser.parse_args()
    if args.out.exists() or not re.fullmatch("sha256:[0-9a-f]{64}", args.image):
        parser.error("Choose a fresh output and a complete image ID.")
    arm = args.profile == "linux-arm64"
    windows_arm = args.profile == "windows-arm64"
    binary = args.binary.read_bytes()
    inspect_native(args.profile, binary)
    expected = hashlib.sha256(binary).hexdigest()
    tests = read_tests(args.tests, args.profile) if args.tests else {}
    script = WINDOWS
    if bool(args.console_probe) != bool(args.terminal_helper):
        parser.error("Supply both the console probe and its private terminal wrapper")
    if args.console_probe:
        require(not arm and args.console_probe.stat().st_size < 16*1024*1024, "Expected a Windows test binary")
        probe = args.console_probe.read_bytes()
        inspect_native(args.profile, probe, test_harness=True)
        tests["console.exe"] = probe
        require(args.terminal_helper.stat().st_size <= 1024*1024, "Oversized terminal helper")
        wrapper = args.terminal_helper.read_bytes()
        inspect_native("linux-arm64" if windows_arm else "linux-x86_64", wrapper)
        tests["terminal"] = wrapper
        script = CONSOLE
        args.bundle = None
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C"}
    engine = engine_args()
    info = subprocess.check_output([*engine, "info", "--format", "{{json .SecurityOptions}}"],
                                   cwd="/", env=env, timeout=10)
    require(b"name=rootless" in info and b"name=seccomp" in info, "Need a local rootless engine with seccomp")
    tmp = "/tmp:rw,noexec,nosuid,nodev,size=128m,mode=1777" if arm else "/tmp:rw,nosuid,nodev,size=1024m,mode=1777"
    if windows_arm:
        tmp = "/tmp:rw,noexec,nosuid,nodev,size=320m,mode=1777"
    flags = ["--rm", "--pull=never", "--network", "none", "--read-only", "--user", "65534:65534",
             "--tmpfs", tmp, "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
             "--log-driver", "none", "--ulimit", "core=0:0", "-i"]
    if args.console_probe and not windows_arm:
        # Wine may reparent console processes. Collect their exit statuses.
        flags.append("--init")
    wine = "mkdir -m 0700 /tmp/home\ncd /tmp/home\ntar -xf -\n"+script
    cmd = [*engine, "run", *flags, args.image, *([] if arm or windows_arm else ["sh", "-ec", wine])]
    process = subprocess.run(cmd, cwd="/", env=env, input=payload(binary, arm, args.bundle, tests, windows_arm, script),
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=1535 if windows_arm else 230)
    raw = process.stdout.decode("utf-8", "replace").replace("\r", "")
    if args.console_probe:
        raw = raw.replace("\033[?25l", "").replace("\033[?25h", "")
    transcript = re.sub(r"\033\[[0-9;]*m", "", raw)
    finish = "CONSOLE-PASS" if args.console_probe else ("ARM-COMPAT-PASS" if arm else "WIN-COMPAT-PASS")
    require(process.returncode == 0 and finish in transcript
            and not any(marker in transcript for marker in ("Segmentation fault", "test result: FAILED", "StorageFull")),
            f"Compatibility test failed, exit {process.returncode}. Last lines {ascii(transcript[-1500:])}")
    if windows_arm:
        require("aarch64" in transcript and "windows-aarch64" in transcript, "Wrong Windows ARM environment")
    if args.console_probe:
        console_evidence(transcript, args.profile)
    else:
        require(transcript.count("3 static previews passed") == 3 and "Portable inspection" in transcript
                and "unsupported host profile" in transcript and "mismatch" in transcript, "Incomplete test")
    require(all(ch in "\n\t" or ch.isprintable() for ch in transcript), "Unexpected terminal characters")
    if args.tests:
        results = re.findall(r"test result: ok\. (\d+) passed; 0 failed; (\d+) ignored;", transcript)
        require(results == ([("20", "1"), ("15", "0")] if arm else [("19", "1"), ("13", "0")]),
                f"Incomplete cross-platform unit or CLI tests {results}")
    with args.out.open("x", encoding="utf-8") as handle:
        handle.write(f"Profile   {args.profile}   compatibility test only\nExecutable SHA-256   {expected}\n")
        handle.write(f"Carrier   {args.image}\n")
        for name, data in tests.items():
            handle.write(f"Test executable   {name}   {sha(data)}\n")
        handle.write(f"\n{transcript.strip()}\n")
    print(f"{args.profile}   passed   {expected}")


if __name__ == "__main__":
    main()
