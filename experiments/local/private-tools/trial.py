#!/usr/bin/env python3
"""Use the pinned cross-folder controller and grader. Project only known Sandboxed inputs."""
import json
from pathlib import Path
import re
import sys


HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1] / "cross-folder"))
import run as base
from decisions import require


original_header, original_worker = base.configuration, base.worker
original_result, original_grade = base.summarize, base.grade
EXTRA = [HERE.with_name(name) for name in ("worker.py", "adapter.py")]


VALIDATOR = HERE.parent.parent / "named-file/adapter.py"


def configuration(cpus, control):
    profile = original_header(cpus, control)
    for name, expected in (("run.py", "ba53dc72439d01564ec9f9fbfb5e8a87fdd83f875533f6cd12a1b90f0a9872ca"),
                           ("decisions.py", "84a8de539e371e6b712bcb3855dced5cc415e1a794a720a41b92b9fa6f75dac8")):
        require(base.sha(base.HERE.with_name(name)) == expected, "Different reference experiment")
    profile["drivers"].update({str(path.relative_to(base.ROOT)): base.sha(path) for path in [HERE, *EXTRA, VALIDATOR]})
    return dict(profile, schema="bolt.private-tools/1")


def worker(folder, task, weights):
    args = original_worker(folder, task, weights)
    launch = args.index("--")
    require(args[launch+3] == "decisions.py", "Different invocation")
    args[launch+3] = "worker.py"
    args[launch:launch] = ["--ro-bind", VALIDATOR, "/worker/validator.py"] + [arg for p in EXTRA for arg in ("--ro-bind", p, "/worker/" + p.name)]
    return args


def summarize(root, *args):
    row = original_result(root, *args)
    path = root / "exchange/projection"
    require(path.is_file() and path.stat().st_size <= 2048, "Missing projection")
    return dict(row, projection=[json.loads(data) for data in path.read_bytes().splitlines()])


def grade(row, task, native):
    entries = row["projection"]
    require(isinstance(entries, list) and 0 < len(entries) == len(row["steps"]), "Lost selection")
    for index, note in enumerate(entries):
        require(set(note) == {"content", "grammar", "compact", "before", "after"} and type(note["compact"]) is bool
                and all(base.integer(note[k], 1, 65536) for k in ("before", "after"))
                and ((note["compact"] and note["after"] < note["before"])
                     or (not note["compact"] and native and index > 0 and note["before"] == note["after"]))
                and all(re.fullmatch("[0-9a-f]{64}", note[k]) for k in ("content", "grammar")),
                "Different model inputs")
    return original_grade({k: v for k, v in row.items() if k != "projection"}, task, native)


base.worker, base.configuration, base.summarize, base.grade = worker, configuration, summarize, grade
if __name__ == "__main__":
    try:
        print(json.dumps(base.main(), sort_keys=True))
    except Exception as error:
        raise SystemExit("Sandboxed decision study stopped (" + type(error).__name__ + ").") from None
