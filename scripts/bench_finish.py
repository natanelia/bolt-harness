#!/usr/bin/env python3
"""Vary explicit end-of-edit summaries on the pinned project-opening protocol."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

HERE = Path(__file__).resolve()
REFERENCE = HERE.with_name("bench_opening.py")
spec = spec_from_file_location("pinned_opening", REFERENCE)
trial = module_from_spec(spec)
spec.loader.exec_module(trial)
trial.require(trial.lab.sha(REFERENCE) == "0b892a3a3751f3a12ab6bc4a7ec5024dcb75feae0c0e01ea1961e0a5fb357949",
              "Opening protocol changed")

# Work on an isolated module with a new experiment identity. Preserve the
# fixed three-file projects, exact delivered-result grade and inference path.
trial.HERE = HERE
trial.CPUS = [2, 3]
trial.project.EXE = "c5a2354b07bd4275fae22cdbb78679f9fc1c2041d4144dcbc3a905fed280a205"
trial.project.CHECKER = "bdc30b1659c1db7479a3e8d38aa6e0017fa898f8f3a56b27f96fd821f9d0d519"
trial.project.OPS += ("finish-change",)
base_config = trial.config
base_label = trial.project.describe


def config(arm):
    return dict(base_config(arm), schema="bolt.finish/1", reference=trial.lab.sha(REFERENCE))


def label(action, case):
    if action.get("op") == "change" and "finish" in action:
        return "finish-change"
    return base_label(action, case)


# The scripted arm is deliberately unchanged. Its two-decision repair
# rechecks the ordinary fallback even with the extra shape available.
# check_saved.py exercises the successful shortcut and rejection cases.
trial.project.describe = label
trial.config = config

if __name__ == "__main__":
    trial.main()
