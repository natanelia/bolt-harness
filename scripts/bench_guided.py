#!/usr/bin/env python3
"""A short project reference against the frozen explicit-finish development control."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

HERE = Path(__file__).resolve()
REFERENCE = HERE.with_name("bench_finish.py")
spec = spec_from_file_location("fixed_finish", REFERENCE)
reference = module_from_spec(spec)
spec.loader.exec_module(reference)
trial = reference.trial
trial.require(trial.lab.sha(REFERENCE) == "a4b3281d1e7a858753b1af8f0b6007fbee800f88ec3ce9be0ac459f4a88abeb8",
              "Finish protocol changed")
trial.HERE = HERE
trial.project.EXE = "c42f2921d5354120fe1185406ac2a895b78398abaa376bbe3a4ae61b6065cfab"
trial.project.CHECKER = "d5115248e10eddcef42deac6ed6f2cda985f512a607b89b620e8069a01ac3f2f"
original = trial.config


def config(arm):
    return dict(original(arm), schema="bolt.brief/1", finish=trial.lab.sha(REFERENCE))


trial.config = config

if __name__ == "__main__":
    trial.main()
