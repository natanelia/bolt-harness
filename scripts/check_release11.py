#!/usr/bin/env python3
"""Check alpha.11 release inputs and selected packages without executing their contents."""
import argparse
import json
from pathlib import Path
import tarfile
import zipfile
import zlib

from package import ROOT, platform_dir, require, sha
import release_bundle as core
from release_bundle import LINUX, MIB, TARGETS, encode, read

VERSION = "5.0.0-alpha.11"
TITLE = f"Bolt-{VERSION}-preview"
LAB = ROOT / platform_dir(VERSION, True).removesuffix("platforms/")
CONTROLLER = "364f5ec401263086ffbff57a90781f0faee23d41"
INPUTS = "feb619edd7dd208a743abd063a0058cb771441118b0b293e5bcd5f8ef2d0d947"
EXECUTABLE = "4b37dfe0025b18390e16cf92760b9e16502f52df1f2b61ee340c7e80d0e2e4fe"
OPTIONAL = ("binary", "capture", "dist", "apps", "llvm", "runtime", "upgrade")
distribution = core.distribution


def input_files():
    # A user-supplied records tree can never supply the reference bytes.
    saved = read(LAB / "inputs.json.gz", 2 * MIB)
    require(sha(saved) == INPUTS, "Changed alpha.11 input archive")
    if core.platform.version_at(ROOT) == VERSION:
        files = core.current_inputs(ROOT, VERSION)
    else:
        files = {k: v.encode() for k, v in core.decode_inputs(saved)["source"].items()}
    core.check_inputs(saved, CONTROLLER, files)
    return files


def records(path=LAB, inputs=None):
    release = core.build_records(path, input_files(), VERSION, inputs or path / "inputs.json.gz")
    require(release.header["revision"] == CONTROLLER and release.inputs_sha256 == INPUTS
            and release.linux["sha256"] == EXECUTABLE, "Wrong alpha.11 build")
    return release


def audit(path=LAB, *, binary=None, capture=None, dist=None, apps=None, llvm=None, readback=None,
          runtime=None, upgrade=None, required=()):
    require((llvm is None) == (readback is None), "Pair --llvm with --readback")
    require(dist or not (apps or llvm), "Supply --dist to check app or LLVM archives")
    require(set(required) <= set(OPTIONAL), "Unknown audit requirement")
    release = records(path)
    checked = {"inputs": INPUTS}
    if binary:
        core.native(release, LINUX, read(binary, 32 * MIB))
        checked["binary"] = release.linux
    mac = None
    if capture:
        mac = core.capture_check(release, capture)
        checked["capture"] = dict(executables=list(TARGETS), macos_universal=mac)
    if dist:
        bundle = distribution(release, dist, mac)
        require(bundle.meta.get("guest_image") == release.image, "Missing alpha.11 Linux guest")
        require(bundle.common.get(release.series + "inputs.json.gz") == INPUTS, "Missing packaged inputs")
        checked["dist"] = dict(archives=bundle.archives, source_revision=bundle.meta["source_revision"],
                               metadata=bundle.common["BUILD.json"], executables=list(bundle.markers))
        if apps:
            import package_apps
            checked["apps"] = package_apps.check(apps, bundle)
        if llvm:
            checked["llvm"] = core.readback_check(release, bundle, llvm, readback)
    if runtime:
        import audit_sandbox11
        checked["runtime"] = audit_sandbox11.audit(release, runtime)
    if upgrade:
        import check_upgrade11
        data = check_upgrade11.audit(upgrade, builds=release.builds)
        require(data["alpha11_checker"] == release.checker and data["alpha11_sha256"] == EXECUTABLE
                and data["alpha11_revision"] == CONTROLLER, "Different upgrade controller")
        checked["upgrade"] = dict(capture=data["capture_sha256"], outcomes=len(data["outcomes"]),
                                  exports=len(data["exports"]))
    missing = sorted(set(required) - checked.keys())
    require(not missing, "Missing requested checks for " + ", ".join(missing))
    require(records(path) == release, "Release records changed during audit")
    data = dict(schema="bolt.release-check/2", version=VERSION, platform_records=release.summary(),
                profile="unsigned checkpoint preview", publisher_authenticated=False,
                checked=checked, not_checked=sorted(set(OPTIONAL) - checked.keys()),
                live_comparison=False, production_ready=False)
    return dict(data, evidence_sha256=sha(encode(data)))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--records", type=Path, default=LAB)
    p.add_argument("--binary", type=Path, help="Linux x86-64 controller")
    p.add_argument("--capture", type=Path, help="Combined six-target build capture")
    p.add_argument("--dist", type=Path, help="Complete preview directory with guest and checksums")
    p.add_argument("--apps", type=Path, help="Compact platform downloads paired to --dist")
    p.add_argument("--llvm", type=Path, help="LLVM IR ZIP")
    p.add_argument("--readback", type=Path, help="Existing verify_release.py report for this ZIP")
    p.add_argument("--runtime", type=Path, help="Linux Sandboxed and permission transcripts")
    p.add_argument("--upgrade", type=Path, help="Upgrade and rollback report")
    p.add_argument("--require", choices=(*OPTIONAL, "all"), action="append", default=[])
    p.add_argument("--expect", help="Expected evidence SHA-256")
    a = p.parse_args()
    try:
        report = audit(a.records, binary=a.binary, capture=a.capture, dist=a.dist, apps=a.apps,
                       llvm=a.llvm, readback=a.readback, runtime=a.runtime, upgrade=a.upgrade,
                       required=OPTIONAL if "all" in a.require else a.require)
        require(a.expect is None or report["evidence_sha256"] == a.expect, "Evidence pin differs")
        print(json.dumps(report, sort_keys=True, indent=2))
    except (OSError, KeyError, IndexError, TypeError, ValueError, tarfile.TarError, zipfile.BadZipFile,
            EOFError, zlib.error) as err:
        p.error(str(err))


if __name__ == "__main__":
    main()
