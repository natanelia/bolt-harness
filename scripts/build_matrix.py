#!/usr/bin/env python3
"""Cross-build reviewed NymCode sources at one Git revision with offline Cargo and Zig.

The working tree is never reset or cleaned. Each binary goes into a new capture
directory. Use native toolchains for final OS validation and signing.
"""
import argparse
from contextlib import contextmanager, nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import tempfile

from package import TARGETS, check_binary_source, command, inspect_native, require, source_fingerprint


def extract_objects(source, listing, writer, reader):
    """Read raw, length-framed Git objects. Keep byte boundaries and executable bits."""
    for line in listing.splitlines():
        item, name = line.split("\t")
        mode, kind, oid = item.split()
        require(kind == "blob" and mode in ("100644", "100755")
                and re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", oid)
                and re.fullmatch(r"[-a-zA-Z0-9_./]+", name)
                and all(part not in ("", ".", "..") for part in name.split("/")), "Unexpected build input")
        # Send only one object ID at a time so neither pipe can fill while
        # the reader is waiting to write another request.
        writer.write(oid.encode("ascii")+b"\n")
        writer.flush()
        header = reader.readline(96)
        match = re.fullmatch(rb"([0-9a-f]+) blob ([0-9]{1,20})\n", header)
        require(match and match[1].decode("ascii") == oid, "Git returned an unexpected object")
        remaining = int(match[2])
        path = source/name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with path.open("xb") as dst:
            while remaining:
                chunk = reader.read(min(remaining, 128*1024))
                require(chunk and dst.write(chunk) == len(chunk), "Incomplete Git object")
                remaining -= len(chunk)
        require(reader.read(1) == b"\n", "Incorrect Git object boundary")
        path.chmod(0o500 if mode == "100755" else 0o400)


def capture(revision, out):
    source = out/"src"
    source.mkdir(mode=0o700)
    listing = command("git", "ls-tree", "-r", revision, "--", "Cargo.toml", "Cargo.lock", "build.rs", "src", "crates",
                      "guest", "examples", "tests/fixtures/lanes")
    require(listing, "Missing build inputs")
    with subprocess.Popen(["git", "cat-file", "--batch"], cwd=Path(__file__).resolve().parents[1],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        extract_objects(source, listing, proc.stdin, proc.stdout)
        proc.stdin.close()
        require(proc.stdout.read(1) == b"" and proc.wait() == 0, "Unexpected end of Git stream")
    return source


@contextmanager
def ir_workspace(out, shared, target):
    """Share build scripts and proc macros only within this one trusted capture."""
    require(target in TARGETS.values(), "Unknown target directory")
    if shared is None:
        with tempfile.TemporaryDirectory(prefix="nymcode-llvm-", dir=out) as private:
            yield Path(private)
        return
    # Cargo puts host tools under <root>/release and target outputs under
    # <root>/<triple>/release when --target is explicit. Never reuse the
    # latter, even when a requested target equals the native host.
    root = Path(shared)
    directory = root/target
    require(root.parent == out and root.is_dir() and not root.is_symlink()
            and not os.path.lexists(directory), "Expected a fresh private compiler target")
    yield root
    require(directory.is_dir() and not directory.is_symlink(), "Missing private target outputs")
    shutil.rmtree(directory)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="HEAD", help="Reviewed local Git revision")
    parser.add_argument("--out", required=True, type=Path, help="Fresh output folder")
    parser.add_argument("--target", choices=tuple(TARGETS), action="append", help="Select a platform. Default is all six.")
    parser.add_argument("--checkpoint", action="store_true", help="Build the separately pinned checkpoint preview")
    parser.add_argument("--llvm-ir", action="store_true",
                        help="Emit and verify ThinLTO IR with the matching Linux rustc LLVM library")
    parser.add_argument("--share-host-tools", action="store_true",
                        help="Keep Cargo host tools within this LLVM IR capture. Rebuild every target.")
    args = parser.parse_args(argv)
    if args.share_host_tools and not args.llvm_ir:
        parser.error("--share-host-tools requires --llvm-ir")
    return args


def main():
    args = parse_args()
    revision = command("git", "rev-parse", "--verify", "--end-of-options", args.revision+"^{commit}")
    out = args.out.absolute()
    out.mkdir(mode=0o700, exist_ok=False)
    source = capture(revision, out)
    identity = source_fingerprint({p.relative_to(source).as_posix(): p.read_bytes()
                                   for p in source.rglob("*") if p.is_file()})
    (out/"revision").write_text(revision+"\n", encoding="ascii")
    tools = dict(compiler=command("rustc", "--version"), cargo=command("cargo", "--version"),
                 zig=command("zig", "version"), cargo_zigbuild=command("cargo-zigbuild", "--version"))
    # Start the slowest compatibility lane first so its VM can run during later builds.
    builds = sorted(TARGETS.items(), key=lambda item: item[0] != "windows-arm64")
    if args.target:
        builds = [(name,TARGETS[name]) for name in dict.fromkeys(args.target)]
    elif args.llvm_ir:
        builds.sort(key=lambda item: item[0]!="linux-x86_64")
    target_dir = Path(os.environ.get("CARGO_TARGET_DIR", out/"target")).absolute()
    host = (tempfile.TemporaryDirectory(prefix="nymcode-host-", dir=out)
            if args.share_host_tools else nullcontext(None))
    with host as shared, (out/"builds.jsonl").open("x", encoding="utf-8") as trace:
        def log(row):
            trace.write(json.dumps(row, sort_keys=True)+"\n")
            trace.flush()
        features = ["--features", "checkpoint"] if args.checkpoint else []
        header = dict(schema="bolt.build/1", tools=tools, revision=revision, checkpoint=args.checkpoint)
        if args.share_host_tools:
            header["host_tools"] = "private-per-capture"
        log(header)
        for label, target in builds:
            name = "nymcode.exe" if "windows" in target else "nymcode"
            folder = target
            dest = out/"bin"/folder
            dest.mkdir(mode=0o700, parents=True, exist_ok=False)
            env = dict(os.environ, CARGO_TARGET_DIR=str(target_dir))
            env.pop("NYMCODE_TRUSTED_GUEST", None)
            env["MACOSX_DEPLOYMENT_TARGET"] = "13.0"
            print(f"Building {folder}", flush=True)
            start = time.monotonic_ns()
            path = out/("build-"+folder+".log")
            common = ["--offline", "--locked", "--release", "--target", target, *features]
            command_line = ["cargo", "zigbuild", *common]
            directory = nullcontext(target_dir)
            if args.llvm_ir:
                # No stale modules from a previous build. Bound retained disk
                # space to one compiler workspace plus the verified ZIP files.
                from capture_ir import capture_ir
                env.pop("CARGO_BUILD_BUILD_DIR", None)
                directory = ir_workspace(out, shared, target)
                command_line = ["cargo-zigbuild", "rustc", "--bin", "nymcode", *common, "--", "--emit=llvm-ir"]
            with directory as work:
                env["CARGO_TARGET_DIR"] = str(work)
                with path.open("xb") as handle:
                    process = subprocess.run(command_line, env=env, cwd=source, stdout=handle,
                                             stderr=subprocess.STDOUT, check=False)
                elapsed = (time.monotonic_ns()-start)//1000
                if process.returncode:
                    log(dict(label=label, target=target, exit=process.returncode, elapsed_us=elapsed))
                    raise SystemExit("Build stopped. Inspect "+str(path))
                release = Path(work)/target/"release"
                binary = dest/name
                shutil.copyfile(release/name, binary)
                binary.chmod(0o500)
                data = binary.read_bytes()
                check_binary_source(data, identity)
                binary_info = inspect_native(label, data)
                binary_sha = hashlib.sha256(data).hexdigest()
                if args.llvm_ir:
                    binary_info["llvm_ir"] = capture_ir(release, out/"ir"/(label+".zip"),
                                                        revision, label, target, binary_sha, args.checkpoint)
                log(dict(label=label, target=target, exit=0, elapsed_us=elapsed, sha256=binary_sha,
                         bytes=len(data), image_override=env.get("NYMCODE_TRUSTED_GUEST"), **binary_info))
            print(f"  {elapsed/1e6:.1f} s   {len(data):,} bytes", flush=True)


if __name__ == "__main__":
    main()
