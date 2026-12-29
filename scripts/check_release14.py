#!/usr/bin/env python3
"""Check alpha.14 release inputs and selected packages without executing their contents."""
import sys

from package import ROOT, platform_dir, require, sha
import preview_gate
import release_bundle as core
from release_bundle import MIB, read

VERSION = "5.0.0-alpha.14"
TITLE = f"Bolt-{VERSION}-preview"
LAB = ROOT / platform_dir(VERSION, True).removesuffix("platforms/")
CONTROLLER = "00a93578bcead27b3740d873cd817b860ad6263a"
INPUTS = "945ca938bcd98688acc10d49dd35cc33d684398c35293621ffd8c2cf9821d5eb"
EXECUTABLE = "e4fb827a42bcec7b64c055ceacb212d0244b651dd6108256b896b479a34bb783"
OPTIONAL = preview_gate.OPTIONAL
distribution = core.distribution


def input_files():
    # A user-supplied records tree can never supply the reference bytes.
    saved = read(LAB / "inputs.json.gz", 2 * MIB)
    require(sha(saved) == INPUTS, "Changed alpha.14 input archive")
    if core.platform.version_at(ROOT) == VERSION:
        files = core.current_inputs(ROOT, VERSION)
    else:
        files = {k: v.encode() for k, v in core.decode_inputs(saved)["source"].items()}
    core.check_inputs(saved, CONTROLLER, files)
    return files


def records(path=LAB, inputs=None):
    release = core.build_records(path, input_files(), VERSION, inputs or path / "inputs.json.gz")
    require(release.header["revision"] == CONTROLLER and release.inputs_sha256 == INPUTS
            and release.linux["sha256"] == EXECUTABLE, "Wrong alpha.14 build")
    return release


def audit(path=LAB, **options):
    return preview_gate.audit(sys.modules[__name__], path, **options)


def main():
    preview_gate.main(sys.modules[__name__])


if __name__ == "__main__":
    main()
