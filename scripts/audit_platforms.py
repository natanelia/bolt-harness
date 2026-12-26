#!/usr/bin/env python3
"""Cross-check the alpha.7 source, build records, LLVM manifests and smoke transcripts offline.

This checks consistency only. It cannot verify executable or IR bytes, archive
signatures, publisher identity, Apple notarization or the runtime environment.
Only Linux x86-64 has a native smoke record. Linux arm64 and both Windows
records use compatibility fixtures. Neither macOS target has a smoke record.
"""
import argparse
import json
from pathlib import Path
import re
import stat

from package import (ROOT, TARGETS, check_fingerprint, checker_input, check_smoke,
                     package_version, platform_dir, require, sha)
from package_ir import check_records

LAB = ROOT / "evidence/alpha7"
VERSION = "5.0.0-alpha.7"
CODE = "53bdf0057afe1e4dee4fb6612ca5285e624343dc"
SOURCE = "9e259c87d12965bda394e211fbf3ad7eacef831d7724042ff92c71a2a9b0caec"
CHECKER = "d66e48dfc3950b51a1664388a74e5961d302ddb1c0b4ec8c52631c65392e375c"
SMOKE = "58f84c5b146b80ed85f1e0264777f1e6534cb45d220781dfa45785ca26c6c4dd"
TOOLS = dict(compiler="rustc 1.100.1 (20ddd0171 2026-11-25)", cargo="cargo 1.100.1 (3acc79c0c 2026-11-05)",
             zig="0.14.1", cargo_zigbuild="cargo-zigbuild 0.25.1")
LLVM = "23.1.5"


def read(path):
    require(stat.S_ISREG(path.lstat().st_mode), "Expected a regular platform audit input")
    with path.open("rb") as stream:
        data = stream.read(256 * 1024 + 1)
    require(0 < len(data) <= 256 * 1024, "Empty or oversized platform audit input")
    return data


def source_inputs():
    # Enumerate independently of build.rs so a dropped input cannot silently disappear.
    source = {name: read(ROOT / name) for name in ("Cargo.toml", "Cargo.lock", "build.rs", "scripts/smoke.sh")}
    for folder in ("src", "crates", "guest", "tests/fixtures/lanes"):
        for path in (ROOT / folder).rglob("*"):
            name = path.relative_to(ROOT).as_posix()
            if checker_input(name) and not path.is_dir():
                source[name] = read(path)
    image, = re.findall(rb'const CHECKPOINT_IMAGE: &str =\s*"(sha256:[a-f0-9]{64})";', source["src/guest.rs"])
    require(package_version(source) == VERSION and sha(source["scripts/smoke.sh"]) == SMOKE
            and check_fingerprint(source, image.decode(), True) == (SOURCE, CHECKER),
            "Unexpected alpha.7 source, checkpoint or smoke driver")
    return source


def unique(pairs):
    record = dict(pairs)
    require(len(pairs) == len(record), "Duplicate field in platform evidence")
    require(all(type(record[k]) is int for k in ("bytes", "definitions", "declarations") if k in record),
            "Expected integer lengths and counts")
    return record


def check_row(row):
    label, ir = row["label"], row["llvm_ir"]
    require(row["target"] == TARGETS[label] and row["image_override"] is None
            and type(row["exit"]) is int and row["exit"] == 0 and ir["llvm"] == LLVM
            and all(type(n) is int and n > 0 for n in (row["bytes"], row["elapsed_us"], ir["modules"],
                                                       ir["controller_bytes"], ir["definitions"], ir["declarations"]))
            and all(re.fullmatch("[0-9a-f]{64}", h) for h in (row["sha256"], ir["sha256"])),
            "Invalid release build for " + label)
    if label.startswith("linux"):
        require(row["elf_interpreter"] is None, "Expected a static Linux build")
    elif label.startswith("macos"):
        pages = row["ad_hoc_pages_verified"]
        require(row["minimum_macos"] == "13.0.0" and "/usr/lib/libSystem.B.dylib" in row["libraries"] and
                (type(pages) is int and pages > 0 if label == "macos-arm64" else pages is None),
                "Wrong macOS deployment or page coverage record")
    else:
        require("kernel32.dll" in row["libraries"] and
                all(re.fullmatch(r"[a-z0-9_-]+\.dll", name) for name in row["libraries"]),
                "Unexpected Windows import record")


def audit(root=LAB):
    """Return the reviewed manifest header and rows by target label. Requires no Git or toolchain."""
    try:
        return _audit(Path(root))
    except (FileNotFoundError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        raise ValueError("Missing or malformed alpha.7 platform evidence") from exc


def _audit(root):
    platforms = root / "platforms"
    evidence = platform_dir(VERSION, True)
    header, *rows = [json.loads(line, object_pairs_hook=unique)
                     for line in read(platforms / "builds.jsonl").splitlines()]
    require(header["schema"] == "bolt.build/1" and header["revision"] == CODE
            and header["checkpoint"] is True and header["tools"] == TOOLS
            and header.get("host_tools", "private-per-capture") == "private-per-capture",
            "Wrong alpha.7 build revision, compiler or profile")
    require([r["label"] for r in rows] == list(TARGETS), "Expected the six release targets in package order")
    source = source_inputs()
    for row in rows:
        check_row(row)
        name = row["label"] + ".json"
        raw = read(root / "ir" / name)
        # Reject ambiguous JSON before handing the original, digest-bound bytes to the package reader.
        json.loads(raw, object_pairs_hook=unique)
        source[evidence.removesuffix("platforms/") + "ir/" + name] = raw
    check_records(source, evidence, header, rows)
    require(len({r["sha256"] for r in rows}) == len(rows)
            and len({r["llvm_ir"]["sha256"] for r in rows}) == len(rows)
            and len({r["llvm_ir"]["controller_sha256"] for r in rows}) == len(rows),
            "Duplicate target artifact identity")
    # The pinned smoke driver prints one line for each completed exercise.
    checks = re.findall(r"^ *echo '([^']+ passed)'$", source["scripts/smoke.sh"].decode(), re.M)
    for row in rows:
        label = row["label"]
        if label.startswith("macos"):
            continue
        raw = read(platforms / (label + ".txt"))
        source[evidence + label + ".txt"] = raw
        check_smoke(source, VERSION, True, label, row["sha256"])
        lines = raw.decode().splitlines()
        host = label.replace("-arm64", "-aarch64")
        guest = "not probed" if label == "linux-x86_64" else "unsupported host profile"
        doctor = [f"Bolt {VERSION}   ·   {host}", "  Linux guest   " + guest,
                  "  Profile       linux-amd64/qemu-checkpoint/1", "  No inference or project code ran."]
        require([line for line in lines if line.startswith(("Bolt ", "  Linux guest ", "  Profile ",
                                                            "  No inference "))] == doctor
                and [line for line in lines if line.endswith(" passed")] == checks,
                "Unexpected smoke host, checkpoint profile or check sequence for " + label)
    return header, {row["label"]: row for row in rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=LAB)
    _, builds = audit(parser.parse_args().root)
    modules = sum(row["llvm_ir"]["modules"] for row in builds.values())
    print(f"Matched {len(builds)} targets and {modules} LLVM module records. "
          "Smoke records cover one native Linux host and three compatibility fixtures.")
