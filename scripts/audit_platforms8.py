#!/usr/bin/env python3
"""Check the alpha.8 source, six build records, LLVM manifests and four smoke logs offline.

A record match does not attest to its author or verify the LLVM module bytes.
Use --capture for the six raw executable files and verify_release.py for paired archives.
"""
import argparse
import gzip
import json
from pathlib import Path
import re

from audit_platforms import TOOLS, check_row, current_inputs, read, unique, version_at
from check_evidence import digest
from package import (ROOT, TARGETS, checker_input, check_fingerprint, check_smoke, checked_builds, controller_identity,
                     package_version, platform_dir, require, sha, universal)
from package_ir import check_records

VERSION = "5.0.0-alpha.8"
EVIDENCE = platform_dir(VERSION, True)
LAB = ROOT / Path(EVIDENCE).parent
INPUTS_SHA = "beddb8b4ef3bc08da5f5477f5306e9148a639eae791032ca4cd0af43d95ae787"
# Release maintainer: review binding(canonical_capture) before setting this tuple.
# The first digest covers the actual source inputs, smoke driver and all records.
# The final two fields bind the assembled macOS executable to both slices.
PIN = ("05b97133125d82784575fdd77b8085e709ecefea476bc8930951b2924c9a863c", 13580848,
       "7d398ff73fd09e6623df3c5956428832ab88921b572d41e394f1070f1aa7a9df")


def smoke(source, builds, version=VERSION):
    evidence = platform_dir(version, True)
    checks = re.findall(r"^ *echo '([^']+ passed)'$", source["scripts/smoke.sh"].decode(), re.M)
    for label, row in builds.items():
        if label.startswith("macos"):
            continue
        check_smoke(source, version, True, label, row["sha256"])
        lines = source[evidence + label + ".txt"].decode().splitlines()
        host = label.replace("-arm64", "-aarch64")
        guest = "not probed" if label == "linux-x86_64" else "unsupported host profile"
        doctor = [f"Bolt {version}   ·   {host}", "  Linux guest   " + guest,
                  "  Profile       linux-amd64/qemu-checkpoint/1", "  No inference or project code ran."]
        require([s for s in lines if s.startswith(("Bolt ", "  Linux guest ", "  Profile ", "  No inference "))] == doctor
                and [s for s in lines if s.endswith(" passed")] == checks and lines[-1] == "BOLT-PORTABLE-PASS",
                "Unexpected host, checkpoint profile or check sequence for " + label)


def source_inputs(root, revision, *, release=VERSION, archive_sha=None):
    """Check the fixed archive before decoding. Never run these bytes."""
    raw = read(root / "inputs.json.gz", 512 * 1024)
    require(sha(raw) == (INPUTS_SHA if archive_sha is None else archive_sha), f"Changed {release} input archive")
    saved = json.loads(gzip.decompress(raw), object_pairs_hook=unique)
    source = {name: body.encode() for name, body in saved["source"].items()}
    require(saved["controller"] == revision and package_version(source) == release,
            "Unexpected archived controller or version")
    version = version_at(ROOT)
    require(re.fullmatch(r"5\.0\.0-alpha\.[1-9][0-9]*", version) and
            int(version.rsplit(".", 1)[1]) >= int(release.rsplit(".", 1)[1]), f"Expected {release} or a later preview")
    if version == release:
        live = current_inputs(ROOT)
        live["scripts/smoke.sh"] = read(ROOT / "scripts/smoke.sh")
        for folder in ("guest", "examples", "tests/fixtures/lanes"):
            for path in (ROOT / folder).rglob("*"):
                if path.is_file() and "__pycache__" not in path.parts:
                    live[path.relative_to(ROOT).as_posix()] = read(path)
        require(live == source, f"Changed {release} source, capture fixture or smoke script")
    return source


def records(root, *, version=VERSION, archive_sha=None):
    """Shared checkpoint record checks. Each release owns its archive and evidence pins."""
    evidence = platform_dir(version, True)
    trace = read(root / "platforms/builds.jsonl")
    header, *rows = [json.loads(line, object_pairs_hook=unique) for line in trace.splitlines()]
    inputs = source_inputs(root, header["revision"], release=version, archive_sha=archive_sha)
    # Keep the original platform binding over the checker, smoke and records.
    # The full archive digest also covers extra fixtures needed by checked_builds.
    source = {k: v for k, v in inputs.items() if checker_input(k) or k == "scripts/smoke.sh"}
    image, = re.findall(rb'const CHECKPOINT_IMAGE: &str =\s*"(sha256:[a-f0-9]{64})";', source["src/guest.rs"])
    identity, checker = check_fingerprint(source, image.decode(), True)
    source[evidence + "builds.jsonl"] = trace
    require(header["schema"] == "bolt.build/1" and re.fullmatch("[a-f0-9]{40}", header["revision"])
            and header["checkpoint"] is True and header["tools"] == TOOLS
            and header["host_tools"] == "private-per-capture", "Wrong release build or profile")
    require([row["label"] for row in rows] == list(TARGETS), "Expected all six targets in release order")
    builds = {row["label"]: row for row in rows}
    directory = evidence.removesuffix("platforms/") + "ir/"
    for label, row in builds.items():
        check_row(row)
        name = label + ".json"
        raw = source[directory + name] = read(root / "ir" / name)
        json.loads(raw, object_pairs_hook=unique)
        if not label.startswith("macos"):
            source[evidence + label + ".txt"] = read(root / "platforms" / (label + ".txt"))
    check_records(source, evidence, header, rows)
    for items in (rows, [row["llvm_ir"] for row in rows]):
        require(len({item["sha256"] for item in items}) == len(rows), "Duplicate artifact")
    require(len({row["llvm_ir"]["controller_sha256"] for row in rows}) == len(rows), "Duplicate controller IR")
    smoke(source, builds, version)
    profile = dict(schema="bolt.distribution/1", version=version, build_revision=header["revision"],
                   platform_evidence=evidence, checker_source=identity, checker=checker)
    stamp = digest("bolt.platform-evidence/1", *(part for k in sorted(source) for part in (k.encode(), source[k])))
    return header, builds, profile, image.decode(), inputs | source, stamp


def inspect_capture(capture, source, profile, image):
    # The packager checks every staged file as well as the native file metadata.
    revision, binaries = checked_builds(Path(capture), source, profile["version"], True)
    require(revision == profile["build_revision"] and controller_identity(source, binaries, True)
            == (image, profile["checker_source"], profile["checker"]), "Wrong native controller or guest profile")
    mac = universal(binaries)
    return len(mac), sha(mac)


def binding(capture):
    """Derive the release constants from a reviewed local capture. Never writes them."""
    _, _, profile, image, source, stamp = records(LAB)
    return (stamp, *inspect_capture(capture, source, profile, image))


def check_bundle(builds, profile, image, mac):
    manifest = ROOT / "BUILD.json"
    if manifest.exists() or manifest.is_symlink():
        meta = json.loads(read(manifest), object_pairs_hook=unique)
        require(meta["version"] == version_at(ROOT), "Version mismatch between package and source")
        if meta["version"] != profile["version"]:
            # This newer package carries the historical records, not these executables.
            return
        executables = {k: dict(bytes=row["bytes"], sha256=row["sha256"])
                       for k, row in builds.items() if not k.startswith("macos")}
        executables["macos-universal"] = dict(bytes=mac[0], sha256=mac[1])
        require(meta["checkpoint"] is True and all(meta[k] == v for k, v in profile.items())
                and re.fullmatch("[a-f0-9]{40}", meta["source_revision"])
                and meta.get("guest_image", image) == image and meta["executables"] == executables,
                "Mismatched preview package, controller or executable")


def audit(root=LAB, *, capture=None):
    """Read-only consistency checks, including BUILD.json if running from a package."""
    try:
        header, builds, profile, image, source, stamp = records(Path(root))
        require(PIN and stamp == PIN[0], "Unpinned or changed alpha.8 source or platform evidence")
        if capture is not None:
            require(inspect_capture(capture, source, profile, image) == PIN[1:], "Wrong combined macOS executable")
        check_bundle(builds, profile, image, PIN[1:])
        return header, builds
    except (OSError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        raise ValueError("Missing or malformed alpha.8 platform evidence") from exc


def receipt_inputs(binary):
    """Return the exact Linux checker inputs for a report in the alpha.8 archive."""
    header, builds = audit()
    require(binary == builds["linux-x86_64"]["sha256"], "Unexpected alpha.8 Linux executable")
    return source_inputs(LAB, header["revision"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=LAB)
    parser.add_argument("--capture", type=Path, help="Also verify the reviewed local combined capture from package_ir.py")
    args = parser.parse_args()
    _, rows = audit(args.root, capture=args.capture)
    count = sum(row["llvm_ir"]["modules"] for row in rows.values())
    kind = "executables" if args.capture else "target records"
    print(f"Matched {len(rows)} {kind} and {count} LLVM module records. "
          "Smoke records cover one native Linux host and three compatibility fixtures.")
