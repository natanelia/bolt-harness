#!/usr/bin/env python3
"""Capture or replay the offline alpha.11 voucher repair and its counterexample.

Only capture starts Bolt. It needs the pinned Linux x86-64 controller, rootless
Docker and the matching local checkpoint image. All decisions are scripted.
"""
import argparse
from recorded_drivers import historical_recorder
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import archived11
import check_addon_repair as repair
import check_pricing10 as previous
import check_release11 as release
import package
from audit_lanes import matches
from audit_offline import load, sha
from bench_engine_probe import IMAGE
from check_evidence import require
from check_pricing_boundaries import CASES
from release_bundle import LINUX, MIB, encode, exact, read

HERE = Path(__file__).resolve()
REPAIR, FOLDER = previous.REPAIR, previous.FOLDER
FILES = (REPAIR, "pricing/report.json", "pricing/checkout.patch", *(f"pricing/{case}.jsonl" for case in CASES))


def driver(*, archived=False):
    """Give the shared three-case grader a private module and current recorder identities."""
    study = previous.driver()
    study.release = release
    original = study.reference

    def reference(path, binary):
        require(binary == release.EXECUTABLE, "Wrong alpha.11 controller")
        summary, trials, patch = original(path, binary)
        if archived:
            summary["producer"] = archived11.recorder(Path(repair.__file__))
        wrapper = archived11.recorder(HERE) if archived else sha(HERE)
        summary.update(schema="bolt.checkout-boundaries/5", controller=release.CONTROLLER,
                       shared=summary["wrapper"], wrapper=wrapper, peer=sha(Path(repair.peer.__file__)),
                       addons=sha(Path(repair.addons.__file__)), handbook=(historical_recorder if archived else sha)(repair.addons.HANDBOOK))
        return summary, trials, patch

    study.reference = reference
    return study


def guest(receipt):
    """Both sides must have fresh launches, including the expected failed grade."""
    path = receipt["critical_path"]
    intervals = path["guest_host_intervals"]
    included = path["included_in_guest"]
    require(matches(intervals, samples=2, restarts=0, restart_check_us=0)
            and all(type(n) is int and n > 0 for n in (included["qemu_us"], included["driver_us"],
                    intervals["create_us"], intervals["attach_us"], intervals["cleanup_us"]))
            and matches(receipt, runner=IMAGE, history="journal", explain_change=False)
            and matches(receipt["usage"], guest_attempts=2, checks=2), "Incomplete fresh guest evidence")


def replay(folder, build=None):
    """The standalone audit can use the pinned source archive without a platform capture."""
    require(not any(p.is_symlink() for p in (folder, folder / "offline", folder / FOLDER)),
            "Linked checkout records")
    _, checker = package.check_fingerprint(release.input_files(), IMAGE, True)
    if build is not None:
        require(build.version == release.VERSION and build.header["revision"] == release.CONTROLLER
                and build.linux["sha256"] == release.EXECUTABLE and build.image == IMAGE
                and build.checker == checker, "Different checkout build")
    study = driver(archived=True)
    path = folder / REPAIR
    proof = study.reference(path, release.EXECUTABLE)
    summary = proof[0]
    require(summary["checker"] == checker, "Different checkout checker")
    trials = study.replay(folder / FOLDER, proof)
    pair = load(path)
    fixed, checked = pair["fix"], pair["check"]
    alternate, negative, expanded = (trials[key] for key in CASES)
    require(fixed["candidate"] == checked["candidate"] == expanded["candidate"] != negative["candidate"]
            and alternate["candidate"] == negative["candidate"]
            and fixed["contract"] == checked["contract"] == alternate["contract"] != negative["contract"]
            and negative["contract"] == expanded["contract"], "Lost checkout revision or contract identity")
    for receipt in (fixed, checked, alternate, negative, expanded):
        guest(receipt)
    grades = [(r["status"], r["after"]["passed"], r["after"]["total"]) for r in (alternate, negative, expanded)]
    exact(grades, [["verified", 4, 4], ["failed", 16, 18], ["verified", 18, 18]], "checkout judgments")
    return dict(repair=fixed["task"], recheck=checked["task"], checker=checker, binary=release.EXECUTABLE,
                export=summary["delivery"], original_alternate=grades[0], expanded_alternate=grades[1],
                expanded_repair=grades[2])


def audit_report(folder, build, dist=None):
    """Bind all six files to the same replay and, when supplied, the release packages."""
    def hashes():
        return {name: package.sha(read(folder / name, MIB)) for name in FILES}

    require(not any(p.is_symlink() for p in (folder, folder / "offline", folder / FOLDER)),
            "Linked checkout records")
    files = hashes()
    result = replay(folder, build)
    require(files == hashes(), "Changed checkout evidence during replay")
    if dist is not None:
        require(all(dist.common.get(build.series + name) == value for name, value in files.items()),
                "Packaged repair and follow-ups differ")
    return dict(sha256=package.sha(encode(files)), bundled=dist is not None, scripted=True, **result)


def capture(folder, binary):
    binary = binary.resolve(strict=True)
    body = read(binary, 32 * MIB)
    require(package.sha(body) == release.EXECUTABLE, "Wrong alpha.11 executable")
    require(release.core.platform.version_at(release.ROOT) == release.VERSION,
            "Run capture from the original alpha.11 release source")
    package.inspect_native(LINUX, body)
    image, _, checker = package.controller_identity(release.input_files(), {LINUX: body}, True)
    require(image == IMAGE, "Unexpected checkpoint image")
    folder.mkdir(mode=0o700)
    path = folder / REPAIR
    path.parent.mkdir(mode=0o700)
    subprocess.run([sys.executable, "-EsB", repair.__file__, binary, "--out", path],
                   stdin=subprocess.DEVNULL, check=True, timeout=600)
    study = driver()
    require(study.reference(path, release.EXECUTABLE)[0]["checker"] == checker, "Different repair checker")
    with tempfile.TemporaryDirectory(prefix="bolt-grading11-") as work:
        study.capture(binary, release.EXECUTABLE, path, folder / FOLDER, Path(work).resolve())
    require(sha(binary) == release.EXECUTABLE, "Changed executable during grading")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--capture", type=Path, help="Unused folder for repair and follow-up checks")
    action.add_argument("--audit", type=Path, help="Folder containing offline/repair.json and pricing/")
    parser.add_argument("--binary", type=Path, help="Pinned alpha.11 Linux executable for capture")
    opts = parser.parse_args()
    if bool(opts.capture) != bool(opts.binary):
        parser.error("Use --capture NEW_DIR --binary PATH or --audit DIR")
    os.umask(0o077)
    try:
        if opts.capture:
            capture(opts.capture.absolute(), opts.binary)
        print(json.dumps(replay(opts.capture or opts.audit), sort_keys=True))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError,
            subprocess.SubprocessError) as err:
        parser.error(f"Incomplete or inconsistent checkout evidence. {err}")


if __name__ == "__main__":
    main()
