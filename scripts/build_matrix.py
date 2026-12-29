#!/usr/bin/env python3
"""Cross-build reviewed Bolt sources at one Git revision with offline Cargo and Zig.

The working tree is never reset or cleaned. Each binary goes into a new capture
directory. Use native toolchains for final OS validation and signing.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

from package import TARGETS, command, inspect_native, require


def capture(revision, out):
    source = out/"src"
    source.mkdir(mode=0o700)
    listing = command("git", "ls-tree", "-r", revision, "--", "Cargo.toml", "Cargo.lock", "src", "guest", "examples")
    for line in listing.splitlines():
        item, name = line.split("\t")
        mode, kind, oid = item.split()
        require(kind == "blob" and mode in ("100644", "100755") and re.fullmatch(r"[-a-zA-Z0-9_./]+", name)
                and not name.startswith("/") and ".." not in Path(name).parts, "Unexpected build input")
        path = source/name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with path.open("xb") as dst:
            subprocess.run(["git", "cat-file", "blob", oid], cwd=Path(__file__).resolve().parents[1],
                           stdout=dst, check=True)
        path.chmod(0o500 if mode == "100755" else 0o400)
    return source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="HEAD", help="Reviewed local Git revision")
    parser.add_argument("--out", required=True, type=Path, help="Fresh output folder")
    parser.add_argument("--experimental-image", help="Also build the Linux comparison arm using this pinned image")
    args = parser.parse_args()
    if args.experimental_image and not re.fullmatch("sha256:[0-9a-f]{64}", args.experimental_image):
        parser.error("The experimental image ID must be a full sha256 identifier.")
    revision = command("git", "rev-parse", "--verify", "--end-of-options", args.revision+"^{commit}")
    out = args.out.absolute()
    out.mkdir(mode=0o700, exist_ok=False)
    source = capture(revision, out)
    (out/"revision").write_text(revision+"\n", encoding="ascii")
    tools = dict(compiler=command("rustc", "--version"), cargo=command("cargo", "--version"),
                 zig=command("zig", "version"), cargo_zigbuild=command("cargo-zigbuild", "--version"))
    # Start the slowest compatibility lane first so its VM can run during later builds.
    builds = sorted(TARGETS.items(), key=lambda item: item[0] != "windows-arm64")
    if args.experimental_image:
        builds.insert(2, ("bytecode", TARGETS["linux-x86_64"]))
    target_dir = Path(os.environ.get("CARGO_TARGET_DIR", out/"target")).absolute()
    with (out/"builds.jsonl").open("x", encoding="utf-8") as trace:
        def log(row):
            trace.write(json.dumps(row, sort_keys=True)+"\n")
            trace.flush()
        log(dict(schema="bolt.build/1", tools=tools, revision=revision))
        for label, target in builds:
            experimental = label == "bytecode"
            name = "bh.exe" if "windows" in target else "bh"
            folder = "bytecode" if experimental else target
            dest = out/"bin"/folder
            dest.mkdir(mode=0o700, parents=True, exist_ok=False)
            env = dict(os.environ, CARGO_TARGET_DIR=str(target_dir))
            env.pop("BOLT_TRUSTED_GUEST", None)
            if experimental:
                env["BOLT_TRUSTED_GUEST"] = args.experimental_image
            print(f"Building {folder}", flush=True)
            start = time.monotonic_ns()
            path = out/("build-"+folder+".log")
            with path.open("xb") as handle:
                process = subprocess.run(["cargo", "zigbuild", "--offline", "--locked", "--release", "--target", target],
                                         env=env, cwd=source, stdout=handle, stderr=subprocess.STDOUT, check=False)
            elapsed = (time.monotonic_ns()-start)//1000
            if process.returncode:
                log(dict(label=label, target=target, exit=process.returncode, elapsed_us=elapsed))
                raise SystemExit("Build stopped. Inspect "+str(path))
            binary = dest/name
            shutil.copyfile(target_dir/target/"release"/name, binary)
            binary.chmod(0o500)
            data = binary.read_bytes()
            binary_info = inspect_native("linux-x86_64" if experimental else label, data)
            log(dict(label=label, target=target, exit=0, elapsed_us=elapsed, sha256=hashlib.sha256(data).hexdigest(),
                     bytes=len(data), image_override=env.get("BOLT_TRUSTED_GUEST"), **binary_info))
            print(f"  {elapsed/1e6:.1f} s   {len(data):,} bytes", flush=True)


if __name__ == "__main__":
    main()
