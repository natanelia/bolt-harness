#!/usr/bin/env python3
"""Check alpha.12 release inputs and selected packages without executing their contents."""
import sys

from package import ROOT, platform_dir, require, sha
import preview_gate
import release_bundle as core
from release_bundle import MIB, encode, read

VERSION = "5.0.0-alpha.12"
TITLE = f"Bolt-{VERSION}-preview"
LAB = ROOT / platform_dir(VERSION, True).removesuffix("platforms/")
CONTROLLER = "b0ab6b8f61b6f36d5d3a991e1d5082d38a8b77da"
INPUTS = "3305e35e47949cab4ce4e24b406547553d7b932584de2f9fef79082e39c9ff0e"
EXECUTABLE = "e56e8fb49107254e050e156acaf050557b72605fad692c7d255b8e1ef2ecf0f4"
OPTIONAL = preview_gate.OPTIONAL
distribution = core.distribution
local_launch = preview_gate.local_launch


def duplex_check(stress, release, bundle=None):
    import check_duplex12
    return preview_gate.duplex_check(stress, release, bundle, driver=check_duplex12)


def input_files():
    # A user-supplied records tree can never supply the reference bytes.
    saved = read(LAB / "inputs.json.gz", 2 * MIB)
    require(sha(saved) == INPUTS, "Changed alpha.12 input archive")
    if core.platform.version_at(ROOT) == VERSION:
        files = core.current_inputs(ROOT, VERSION)
    else:
        files = {k: v.encode() for k, v in core.decode_inputs(saved)["source"].items()}
    core.check_inputs(saved, CONTROLLER, files)
    return files


def records(path=LAB, inputs=None):
    release = core.build_records(path, input_files(), VERSION, inputs or path / "inputs.json.gz")
    require(release.header["revision"] == CONTROLLER and release.inputs_sha256 == INPUTS
            and release.linux["sha256"] == EXECUTABLE, "Wrong alpha.12 build")
    return release


def audit(path=LAB, **options):
    return preview_gate.audit(sys.modules[__name__], path, **options)


def main():
    preview_gate.main(sys.modules[__name__])


if __name__ == "__main__":
    main()
