#!/usr/bin/env python3
"""Run the single-use-peer comparison against the Linux alpha.10 preview."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path


HERE = Path(__file__).resolve()
REFERENCE = HERE.with_name("bench_isolated_decodes.py")
spec = spec_from_file_location("isolated_preview", REFERENCE)
driver = module_from_spec(spec)
spec.loader.exec_module(driver)
driver.require(driver.lab.sha(REFERENCE) == "de8233be0a9c6098b85e89986832f7e9172312e214d88f9e5e864cc9c9e80fba",
               "Isolated protocol changed")
driver.HERE = HERE
driver.project.EXE = "486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10"
driver.project.CHECKER = "a1b52fa15dade44bd835ecf903f2982a092df13eb0e0f59ab2605baa1143821d"
driver.project.OPS += ("finish-change",)
parent_config = driver.config
label = driver.project.describe


def describe(action, case):
    if action.get("op") == "change" and "finish" in action:
        return "finish-change"
    return label(action, case)


def config(scripted):
    return dict(parent_config(scripted), schema="bolt.preview-decisions/1", protocol=driver.lab.sha(REFERENCE),
                revision="d893691cdd8aa414b46f7cd577969747e1479185")


driver.project.describe = describe
driver.config = config

if __name__ == "__main__":
    driver.main()
