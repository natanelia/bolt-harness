#!/usr/bin/env python3
"""Check alpha.13 release inputs and selected packages without executing their contents."""
import sys

from package import ROOT, platform_dir, require, sha
import preview_gate
import release_bundle as core
from release_bundle import MIB, read

VERSION = "5.0.0-alpha.13"
TITLE = f"Bolt-{VERSION}-preview"
LAB = ROOT / platform_dir(VERSION, True).removesuffix("platforms/")
CONTROLLER = "1585cc90347dada6602b51d2e6c4bed9602e09e0"
INPUTS = "e2653e8443fd2dbc60931c64dfd37f912d87f5c8943d53ec67073aed042d6534"
EXECUTABLE = "137e42bc338b726b4a30545c7ebafe0ff7c6b8bb5fd24d5c9067dd95e07afaa8"
OPTIONAL = preview_gate.OPTIONAL
distribution = core.distribution


def input_files():
    # A user-supplied records tree can never supply the reference bytes.
    saved = read(LAB / "inputs.json.gz", 2 * MIB)
    require(sha(saved) == INPUTS, "Changed alpha.13 input archive")
    if core.platform.version_at(ROOT) == VERSION:
        files = core.current_inputs(ROOT, VERSION)
    else:
        files = {k: v.encode() for k, v in core.decode_inputs(saved)["source"].items()}
    core.check_inputs(saved, CONTROLLER, files)
    return files


def records(path=LAB, inputs=None):
    release = core.build_records(path, input_files(), VERSION, inputs or path / "inputs.json.gz")
    require(release.header["revision"] == CONTROLLER and release.inputs_sha256 == INPUTS
            and release.linux["sha256"] == EXECUTABLE, "Wrong alpha.13 build")
    return release


def audit(path=LAB, **options):
    return preview_gate.audit(sys.modules[__name__], path, **options)


def main():
    preview_gate.main(sys.modules[__name__])


if __name__ == "__main__":
    main()
