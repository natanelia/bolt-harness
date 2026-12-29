#!/usr/bin/env python3
"""Measure local prompt availability with alpha.12 and the same deferred launcher."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import bench_local_chat as original
from check_release12 import EXECUTABLE
import preview_study

_engine = preview_study.isolated(original, "73635ca8f653c876d6c9a8f155e26e18bd9aab4171f12c6557139cf5e6b105b3")
_engine.CONTROL = EXECUTABLE
CONTROL, STARTER = EXECUTABLE, _engine.STARTER
SCHEMA = _engine.SCHEMA
_reference = _engine.files


def files():
    drivers = _reference()
    for path in (HERE, Path(preview_study.__file__)):
        drivers[str(path.relative_to(_engine.ROOT))] = _engine.sha(path)
    return drivers


_engine.files = files
_reference_audit = _engine.audit


def audit(stream):
    header, rows = _reference_audit(stream)
    _engine.require(header["schema"] == SCHEMA and header["control"] == EXECUTABLE,
                    "Expected the alpha.12 launch trial")
    return header, rows


_engine.audit = audit
summary = _engine.summary

if __name__ == "__main__":
    _engine.main()
