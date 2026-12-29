#!/usr/bin/env python3
"""Observe echo and concurrent pipe loss in the pinned alpha.12 controller."""
import argparse
import json
from pathlib import Path
import check_duplex11 as reference
import preview_study
from check_release12 import EXECUTABLE
from release_bundle import parse, read, sha

HERE = Path(__file__).resolve()
_engine = preview_study.isolated(reference, "66360bed93ede137eac3a504509bd64769c3c2d52715a6a6cea51795b6f69392")
_engine.EXECUTABLE = EXECUTABLE
lab = _engine.lab


def drivers():
    files = reference.drivers()
    for path in (HERE, Path(preview_study.__file__)):
        files[path.name] = sha(read(path))
    return files


_engine.drivers = drivers
capture, audit = _engine.capture, _engine.audit


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument("--binary", type=Path)
    operation.add_argument("--audit", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if bool(args.binary) != bool(args.out):
        parser.error("Use --binary APP --out NEW_FILE or --audit FILE")
    if args.binary:
        data = capture(args.binary.resolve(strict=True), 500, 100)
        result = audit(data)
        with args.out.open("x") as out:
            print(json.dumps(data, indent=2, sort_keys=True), file=out)
    else:
        result = audit(parse(read(args.audit)))
    print(json.dumps(result, sort_keys=True))
