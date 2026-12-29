#!/usr/bin/env python3
"""Clock the alpha.11 and alpha.12 terminals through one checked local read on Linux. Pin capture to one CPU."""
from hashlib import sha256
import json
import os
from pathlib import Path
import stat

import bench_welcome10 as editor
import bench_welcome11 as previous
from bench_typing10 import distribution
import check_release11 as control
import check_release12 as trial
from compare import require

HERE = Path(__file__).resolve()
SCHEMA, CONTINUOUS = "bolt.welcome/9", "bolt.welcome/10"
RELEASES = dict(control=control.VERSION, trial=trial.VERSION)
BINARIES = dict(control=control.EXECUTABLE, trial=trial.EXECUTABLE)
TOOLS = ("bench_welcome11", "bench_layout", "bench_residency", "bench_churn", "bench_tree",
         "check_port_safety", "bench_typing10", "compare")
PROTOCOL = dict(previous.PROTOCOL, script=sha256(HERE.read_bytes()).hexdigest(),
                tools={name: sha256(HERE.with_name(name + ".py").read_bytes()).hexdigest() for name in TOOLS},
                releases=RELEASES, binaries=BINARIES, controllers=dict(control=control.CONTROLLER,
                                                                    trial=trial.CONTROLLER))
require(PROTOCOL["tools"]["bench_welcome11"] == "dbd6743dda8747e3e6d34ec82b64a6be624e5889fd6c6e6d66966f53fbee11e7"
        and len(control.VERSION) == len(trial.VERSION), "Review the reference editor and release width")

# Keep both earlier readers and their frame expectations intact.
_driver = editor.driver("12")
FORMS = _driver.FORMS


def expected(revision, release):
    require(release in RELEASES.values(), "Unknown editor release")
    banner, grant, result = previous.expected(revision, control.VERSION)
    marker = ("v" + control.VERSION).encode()
    require(banner.count(marker) == 1, "Expected one version label")
    return banner.replace(marker, ("v" + release).encode()), grant, result


def check_start(greeting, revision):
    for release in RELEASES.values():
        wanted = expected(revision, release)
        if greeting == wanted[0]:
            return release, wanted
    raise ValueError("Unexpected initial editor frame")


def wire(row):
    return json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def check(row):
    if "schema" in row:
        cpu = row.get("cpus")
        require(set(row) == {*PROTOCOL, "schema", "seed", "cpu", "cpus", "quota", "platform", "cycles", "copies",
                             "forms", "fixture", "units", "before", "revision"}
                and row["schema"] in (SCHEMA, CONTINUOUS) and all(row.get(k) == v for k, v in PROTOCOL.items())
                and type(cpu) is list and len(cpu) == 1 and type(cpu[0]) is int and cpu[0] >= 0,
                "Unexpected welcome protocol, CPU set, release or driver")
    if "arm" in row:
        require(row["arm"] in RELEASES and row.get("release") == RELEASES[row["arm"]],
                "Release does not match arm")


def record(sink, row):
    if "schema" in row:
        require(row["script"] == editor.DRIVER_SHA and row["binaries"] == BINARIES,
                "Wrong welcome binaries or driver")
        row = dict(row, cpus=sorted(os.sched_getaffinity(0)), **PROTOCOL)
        sink.chain = sha256()
    check(row)
    raw = wire(row)
    sink.chain.update(raw)
    if "after" in row:
        raw = wire(dict(row, sha256=sink.chain.hexdigest()))
    require(len(raw) <= _driver.MAX_RECORD and sink.write(raw) == len(raw), "Failed to record welcome trial")
    sink.flush()


def take(source):
    raw = source.readline(_driver.MAX_RECORD)
    require(raw.endswith(b"\n"), "Missing, truncated or oversized record")
    row = json.loads(raw)
    require(type(row) is dict and raw == wire(row), "Wrong record encoding")
    check(row)
    if "schema" in row:
        require(not hasattr(source, "chain"), "Duplicate terminal protocol")
        source.chain = sha256()
        source.begin_ns = row["before"]["time_ns"]
    require(hasattr(source, "chain"), "Missing terminal protocol")
    if "after" in row:
        seal = row.pop("sha256", None)
        source.chain.update(wire(row))
        require(seal == source.chain.hexdigest() and row["after"]["time_ns"] > source.begin_ns,
                "Damaged welcome measurements")
    else:
        source.chain.update(raw)
    return row


_driver.SCHEMA, _driver.CONTINUOUS = SCHEMA, CONTINUOUS
_driver.READY, _driver.check_start = editor.READY, check_start
_driver.expected, _driver.record, _driver.take = expected, record, take
_driver.__doc__ = __doc__
audit = _driver.audit


def summary(path, continuous):
    """Require the precise clock form and all pairs before reporting."""
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= 2 * 1024 * 1024, "Wrong welcome file")
    with path.open("rb") as stream:
        head = take(stream)
    require(head["platform"][2] == "x86_64" and head["cycles"] == 100 and head["copies"] == 8
            and head["schema"] == (CONTINUOUS if continuous else SCHEMA), "Unexpected Linux launch profile")
    groups = audit(path, require_continuous=continuous)
    metric = "elapsed_ns" if continuous else "start_ns"

    def arm(name):
        return {k: distribution(r[metric] for r in groups[k, name]) for k in FORMS}

    return dict(pairs_per_form=head["cycles"], copies=head["copies"], metric=metric,
                control=arm("control"), candidate=arm("trial"))


if __name__ == "__main__":
    _driver.main()
