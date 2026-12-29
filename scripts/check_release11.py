#!/usr/bin/env python3
"""Check alpha.11 release inputs and selected packages without executing their contents."""
import sys

from package import ROOT, platform_dir, require, sha
import preview_gate
import release_bundle as core
from release_bundle import MIB, encode, read

VERSION = "5.0.0-alpha.11"
TITLE = f"Bolt-{VERSION}-preview"
LAB = ROOT / platform_dir(VERSION, True).removesuffix("platforms/")
CONTROLLER = "364f5ec401263086ffbff57a90781f0faee23d41"
INPUTS = "feb619edd7dd208a743abd063a0058cb771441118b0b293e5bcd5f8ef2d0d947"
EXECUTABLE = "4b37dfe0025b18390e16cf92760b9e16502f52df1f2b61ee340c7e80d0e2e4fe"
OPTIONAL = preview_gate.OPTIONAL
distribution = core.distribution
duplex_check = preview_gate.duplex_check
local_launch = preview_gate.local_launch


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


def audit(path=LAB, **options):
    return preview_gate.audit(sys.modules[__name__], path, **options)


def main():
    preview_gate.main(sys.modules[__name__])


if __name__ == "__main__":
    main()
