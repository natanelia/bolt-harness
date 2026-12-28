#!/usr/bin/env python3
"""Replay the current or preceding 100-round CLI study, with no program launches."""
import argparse
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check_release10 as previous
import check_release11 as current
import revision3_cli as lab
from release_bundle import check_metadata, read, require


def render(previous_release=False, root=ROOT):
    gate = previous if previous_release else current
    release = gate.records(gate.LAB, gate.LAB / "inputs.json.gz")
    path = root / "BUILD.json"
    metadata = None
    if previous_release:
        origin = "Historical controller " + release.header["revision"]
    elif os.path.lexists(path):
        metadata = read(path)
        build = check_metadata(metadata, release)
        origin = "Source package " + build["source_revision"]
    else:
        origin = "Controller source " + release.header["revision"]
    study, _ = previous.cli_study(release, root / release.series / "cli")
    if not previous_release:
        require((read(path) if os.path.lexists(path) else None) == metadata, "Package metadata changed")
    return "\n".join([origin, "Offline measurements · scripted decisions · no inference", "", lab.render(study)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--recorded", action="store_true")
    selection.add_argument("--recorded-alpha10", action="store_true")
    args = parser.parse_args()
    try:
        print(render(args.recorded_alpha10))
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError, RecursionError, OSError):
        version = "alpha.10" if args.recorded_alpha10 else "alpha.11"
        parser.error(f"Cannot verify this {version} study. Check the build records and seven measurement files.")
