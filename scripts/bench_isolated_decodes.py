#!/usr/bin/env python3
"""Paired offline chat experiment with one fresh local peer and checkout per task.

Every task gets the same approved goal, budget and guided opening with or
without the one-decision change filter. Only a complete validated pair can
be summarized. Failed tasks, unknown usage and process startup stay charged.
"""
import argparse
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time
from types import SimpleNamespace

HERE = Path(__file__).resolve()
REFERENCE = HERE.with_name("bench_after_edit.py")
spec = spec_from_file_location("independent_choices", REFERENCE)
candidate = module_from_spec(spec)
spec.loader.exec_module(candidate)
trial = candidate.trial
lab, project = trial.lab, trial.project
require, wire = trial.require, trial.wire
FILTER = "194a3ead5de027c7a13e01c698e93be6eabc6b08920b10a94307da28117b51a0"
ARMS = ("usual", "inspect_again")
# Each arm goes first on three questions and three repairs.
ORDER = tuple((name, task, arm)
              for index, (name, task) in enumerate(trial.TRIALS)
              for arm in (ARMS if index % 2 == 0 else ARMS[::-1]))


def config(scripted):
    require(lab.sha(REFERENCE) == FILTER, "Changed filtering experiment")
    details = trial.config("scripted" if scripted else "choices")
    for key in ("schema", "order", "inspect_again", "arm"):
        details.pop(key)
    return dict(details, schema="bolt.isolated-decisions/1", script=lab.sha(HERE),
                order=ORDER, fresh_peer=True, scripted=scripted, filter=FILTER)


def observe(binary, settings, name, task, arm):
    # A long evaluation which misses its deadline must not carry over into
    # the next task. Close the model process and its socket on every path.
    start = lab.now()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        key = secrets.token_hex(32)
        env = dict(HOME=tmp, PATH="", TMPDIR=tmp, OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1",
                   BOLT_LOCAL_SECRET=key)
        peer_arm = "scripted" if settings.fixture else arm
        with lab.session(settings, root, env, service=("-B", HERE, "--serve", peer_arm)) as (p, profile, launch):
            row = project.trial(binary, root/"case", p, profile, key, name, task)
    return dict(arm=arm, peer_launch_us=launch, total_us=lab.now()-start, observation=row)


def check(record, scheduled, scripted):
    name, task, arm = scheduled
    require(set(record) == {"arm", "peer_launch_us", "total_us", "observation"}
            and record["arm"] == arm and type(record["peer_launch_us"]) is int
            and type(record["total_us"]) is int and record["peer_launch_us"] > 0, "Invalid setup")
    row = record["observation"]
    require((row["case"], row["task"]) == (name, task)
            and record["total_us"] >= record["peer_launch_us"]+row["setup_us"]+row["wall_us"],
            "Wrong task or missing setup time")
    trial.check(row, "scripted" if scripted else "choices")


def summary(rows):
    by_arm = {a: [r["observation"] for r in rows if r["arm"] == a] for a in ARMS}
    trial.compare(*by_arm.values())
    require(len(rows) == len(ORDER) == len({r["observation"]["id"] for r in rows}), "Incomplete or repeated run")
    totals = {}
    for arm, group in by_arm.items():
        peers = [r for r in rows if r["arm"] == arm]
        totals[arm] = dict(trial.summary(group), total_us=sum(r["total_us"] for r in peers),
                           peer_launch_us=sum(r["peer_launch_us"] for r in peers),
                           exact_candidates=sum(r["grade"]["exact_patch"] for r in group))
    return totals


def capture(binary, model, path):
    binary = binary.resolve(strict=True)
    scripted = model is None
    cfg = config(scripted)
    require(sorted(os.sched_getaffinity(0)) == trial.CPUS and lab.sha(binary) == cfg["binary"]
            and lab.sha(lab.PEER) == cfg["peer"] and (scripted or lab.sha(model) == cfg["model"]),
            "Wrong executable, CPUs, peer or model")
    settings = SimpleNamespace(python=Path(sys.executable), gguf=model, fixture=scripted, memory_mib=cfg["memory_mib"],
                               batch_tokens=cfg["batch_tokens"], threads=cfg["threads"], sha256=cfg["model"],
                               operation_first=cfg["operation_first"])
    project.task_command = lambda state, profile: [*trial.raw_command(state, profile), "--help-level", "guided"]
    with path.open("xb") as stream:
        digest = hashlib.sha256()

        def emit(row):
            data = wire(row)
            require(stream.write(data) == len(data), "Short write")
            stream.flush()
            os.fsync(stream.fileno())
            digest.update(data)

        emit(dict(config=cfg, started_ns=time.time_ns()))
        rows = []
        for step in ORDER:
            record = observe(binary, settings, *step)
            emit(record)
            check(record, step, scripted)
            rows.append(record)
            row = record["observation"]
            print(*step, row["status"], row["grade"]["delivered"], round(record["total_us"]/1e6, 2),
                  [a.get("op") for a in row["actions"]], flush=True)
        require(config(scripted) == cfg and lab.sha(binary) == cfg["binary"] and lab.sha(lab.PEER) == cfg["peer"]
                and (scripted or lab.sha(model) == cfg["model"]), "Input drift")
        emit(dict(finished_ns=time.time_ns(), digest=digest.hexdigest(), summary=summary(rows)))

def audit(path, expected=None):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        def take(last=False):
            data = stream.readline(65537)
            require(0 < len(data) <= 65536, "Missing or oversized decision record")
            obj = json.loads(data)
            require(wire(obj) == data, "Ambiguous record")
            if not last:
                digest.update(data)
            return obj

        header = take()
        scripted = header["config"]["scripted"]
        require(type(scripted) is bool and (expected is None or scripted is expected)
                and header["started_ns"] > 0 and wire(config(scripted)) == wire(header["config"]),
                "Changed experiment identity")
        rows = []
        for step in ORDER:
            record = take()
            check(record, step, scripted)
            rows.append(record)
        end = take(True)
        require(not stream.read(1) and end["digest"] == digest.hexdigest()
                and end["finished_ns"] > header["started_ns"] and wire(end["summary"]) == wire(summary(rows)),
                "Missing or changed result")
        return rows


def main():
    if sys.argv[1:2] == ["--serve"]:
        arm = sys.argv[2]
        require(arm in (*ARMS, "scripted"), "Unexpected peer configuration")
        if arm == "inspect_again":
            candidate.arm()
        trial.serve("scripted" if arm == "scripted" else "choices")
        return
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", type=Path)
    mode.add_argument("--capture", type=Path)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--gguf", type=Path)
    parser.add_argument("--scripted", type=Path)
    args = parser.parse_args()
    if args.capture:
        require(args.binary is not None and bool(args.gguf) == bool(args.scripted),
                "Select the pinned executable and supply --scripted with --gguf")
        if args.scripted:
            audit(args.scripted, True)
        os.umask(0o077)
        capture(args.binary, args.gguf, args.capture)
    rows = audit(args.audit or args.capture)
    print(json.dumps(summary(rows), sort_keys=True))


if __name__ == "__main__":
    main()
