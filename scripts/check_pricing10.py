#!/usr/bin/env python3
"""Run or audit the four-test repair and three independent alpha.10 regrades.

Capture requires the trusted Linux x86-64 checkpoint binary and its offline
guest. The two decisions are scripted. Replay never starts a client or guest.
"""
import argparse
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import archived10
import check_addon_repair as repair
import check_release10 as release
from audit_offline import load, sha
from check_evidence import require


HERE = Path(__file__).resolve()
BASE = HERE.with_name("check_pricing9.py")
FOLDER = "pricing"
REPAIR = "offline/repair.json"


def driver(*, archived=False):
    """Reuse the original three-case grader, isolated from alpha.9 replay."""
    spec = spec_from_file_location("_pricing10", BASE)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    module.release = release
    original = module.reference

    def reference(path, binary):
        require(load(path).get("schema") == "bolt.addon-repair/2", "Missing local exchange evidence")
        summary, trials, patch = original(path, binary)
        digest = archived10.recorder if archived else sha
        summary.update(schema="bolt.checkout-boundaries/4", wrapper=digest(HERE),
                       producer=digest(Path(repair.__file__)))
        return summary, trials, patch

    module.reference = reference
    return module


def proof(study, build, path):
    expected = build.linux["sha256"]
    summary, trials, export = study.reference(path, expected)
    require(summary["checker"] == build.checker, "Checkout used a different checker")
    return summary, trials, export


def replay(folder, build):
    study = driver(archived=build.linux["sha256"] == archived10.LINUX)
    path = folder / REPAIR
    evidence = proof(study, build, path)
    results = study.replay(folder / FOLDER, evidence)
    before, negative, fixed = (results[key] for key in study.CASES)
    pair = load(path)
    require(pair["patch_sha256"] == evidence[0]["delivery"]
            and pair["check"]["candidate"] == fixed["candidate"] != negative["candidate"]
            and before["candidate"] == negative["candidate"], "Regrade lost the patch identities")
    observed = [(r["status"], r["after"]["passed"], r["after"]["total"]) for r in (before, negative, fixed)]
    return dict(repair=pair["fix"]["task"], recheck=pair["check"]["task"],
                checker=build.checker, binary=build.linux["sha256"], export=evidence[0]["delivery"],
                original_alternate=observed[0], expanded_alternate=observed[1], expanded_repair=observed[2])


def capture(folder, binary, build):
    binary = binary.resolve(strict=True)
    release.native(build, release.LINUX, binary.read_bytes())
    study = driver()
    folder.mkdir(mode=0o700)
    path = folder / REPAIR
    path.parent.mkdir(mode=0o700)
    # Run both capture tools with their normal cleanup and diagnostics.
    subprocess.run([sys.executable, "-EsB", repair.__file__, binary, "--out", path],
                   check=True, stdin=subprocess.DEVNULL, timeout=600)
    proof(study, build, path)
    with tempfile.TemporaryDirectory(prefix="bolt-grading10-") as work:
        study.capture(binary, build.linux["sha256"], path, folder / FOLDER, Path(work).resolve())
    require(sha(binary) == build.linux["sha256"], "Changed binary during grading")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--capture", type=Path, help="New folder for repair and follow-up checks")
    action.add_argument("--audit", type=Path, help="Folder containing offline/repair.json and pricing/")
    parser.add_argument("--binary", type=Path, help="The recorded Linux ELF, required only for capture")
    opts = parser.parse_args()
    if bool(opts.capture) != bool(opts.binary):
        parser.error("Use --capture NEW_DIR --binary PATH or --audit DIR")
    os.umask(0o077)
    build = release.records(release.LAB)
    if opts.capture:
        capture(opts.capture.absolute(), opts.binary, build)
    print(json.dumps(replay(opts.capture or opts.audit, build), sort_keys=True))


if __name__ == "__main__":
    main()
