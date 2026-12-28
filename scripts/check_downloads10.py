#!/usr/bin/env python3
"""Replay the alpha.10 app installation evidence. With --dist, also check each download in place."""
import argparse
import json
from pathlib import Path
import tarfile
import zipfile

import check_release10 as gate
import package_apps as apps
from check_release10 import encode, exact, parse, read, require, sha

NOTES = gate.LAB / "downloads"
# The cut predates the paced terminal study. Retain its original selection
# even when later studies add evidence for the same executable.
CUT = "8193a95fa174e6fc430ff04dd3d56472734e36452c61ee731c30dcc57aa30171"
MANIFEST = "3d14ff1b05ca7c03dea99c79708c207cf6b1267b381bf99fc91bd08fa98b9673"
LAUNCH = "0ad42cfa14363b82abe2ddd38c08e539f3f94ab709cf2a52330a04076252d017"


def receipts(folder, release):
    data = parse(read(folder / "gate-replay.json"))
    claimed = data.pop("evidence_sha256")
    require(claimed == CUT == sha(encode(data)), "Release selection differs")
    exact(data["platform_records"], release.summary(), "platform records")
    checked = data["checked"]
    raw = read(folder / "readback.json")
    require(sha(raw) == checked["llvm"]["report_sha256"], "Different LLVM report")
    name = apps.archive_name(gate.LINUX, gate.VERSION)
    path = folder / apps.SUMS
    require(sha(read(path)) == MANIFEST, "Different app checksums")
    pins = apps.checksums(path)
    require(set(pins) == {apps.archive_name(t, gate.VERSION) for t in apps.packages.TARGETS} and sha(read(path)) == MANIFEST,
            "Unexpected app inventory")
    raw = read(folder / "app-install.json")
    require(sha(raw) == LAUNCH, "Installation report differs")
    app = parse(raw)
    require(app["schema"] == "bolt.app-install/2" and app["archive"] == name and app["sha256"] == pins[name],
            "Wrong installed app")
    install = app["installation"]
    gate.host_check(release, encode(install["host"]))
    require(install["build_sha256"] == checked["build"]["sha256"] and install["checker"] == release.checker
            and install["vouchers"]["binary"] == install["interrupt"]["binary_sha256"] == release.linux["sha256"],
            "Installation does not match this release")
    return pins, checked, app


def audit(dist=None, *, portable=None, llvm=None, installed=None, folder=NOTES):
    require(dist or not (portable or llvm), "Supply --dist to inspect downloads")
    release = gate.records(gate.LAB, gate.LAB / "inputs.json.gz")
    pins, checked, app = receipts(folder, release)
    if installed:
        # Pids, wall time and temporary names are absent. This replay is for
        # the same kernel and launch procedure, not other native environments.
        exact(parse(read(installed)), app, "clean installation replay")
    if dist:
        bundle = gate.distribution(release, dist)
        exact(bundle.archives, checked["dist"]["archives"], "developer archive hashes")
        exact(apps.check(portable or dist / "apps", bundle), pins, "portable archive hashes")
        require(app["files"] == 1 + len(apps.select(bundle.common)), "Installation file count differs")
        for file, digest in (("check_app_install.py", app["driver"]), ("check_statusline.py", app["terminal"]),
                             ("check_host_cancel.py", app["installation"]["interrupt"]["driver_sha256"]),
                             ("check_vouchers.py", app["installation"]["vouchers"]["driver"])):
            require(bundle.common["scripts/" + file] == digest, "Different install driver " + file)
        if llvm:
            exact(gate.readback_check(release, bundle, llvm, folder / "readback.json"),
                  checked["llvm"], "LLVM pairing")
    return dict(schema="bolt.download-replay/1", release=CUT, version=gate.VERSION,
                app_archives_checked=len(pins) if dist else 0,
                developer_archives_checked=len(checked["dist"]["archives"]) if dist else 0,
                ir_archive_checked=bool(llvm), extra_install_report_matched=bool(installed),
                recorded_install=app["archive"], installed_files=app["files"],
                programs_executed=False, publisher_authenticated=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, help="Developer archives with their original SHA256SUMS")
    parser.add_argument("--apps", type=Path, help="Alternate app directory, defaults to DIST/apps")
    parser.add_argument("--llvm", type=Path, help="Paired all-target LLVM IR ZIP")
    parser.add_argument("--installed", type=Path, help="Compare a repeat report from the same Linux setup")
    args = parser.parse_args()
    try:
        print(json.dumps(audit(args.dist, portable=args.apps, llvm=args.llvm, installed=args.installed), sort_keys=True))
    except (KeyError, OSError, TypeError, ValueError, tarfile.TarError, zipfile.BadZipFile) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
