#!/usr/bin/env python3
"""Verify the two Linux alpha.8 session benchmarks offline.

The navigation control also checks freshness. Its timings and the full journal
replay timings are separate conditions. No executable, account or model is used.
"""
import argparse
from contextlib import redirect_stdout
import io
import json
import math
from pathlib import Path
import stat
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import audit_platforms8 as platforms
import audit_resume as resume
import bench_session_window as window
from check_evidence import require
from recorded_drivers import archived_map

LAB = platforms.LAB / "terminal"
DRIVERS = "4ccbb0df3a1e095ae89593936ecaeb3ea3dd05f902c58789b8bbfa27fde9d561"


def fields(row, keys):
    require(type(row) is dict and set(row) == set(keys.split()), "Unexpected report fields")


def machine(host, page):
    if page:
        fields(host, "cpus kernel machine model python quota")
        arch, cpus, model = host["machine"], host["cpus"], host["model"]
        require(type(host["python"]) is str and host["python"], "Missing runtime version")
    else:
        fields(host, "arch kernel affinity cpu quota")
        arch, cpus, model = host["arch"], host["affinity"], host["cpu"]
    require(arch == "x86_64" and cpus and all(type(n) is int and n >= 0 for n in cpus)
            and cpus == sorted(set(cpus)) and all(type(s) is str and s for s in
            (model, host["kernel"], host["quota"])), "Incomplete Linux host record")
    return model, cpus, host["kernel"], host["quota"]


def observations(r, *names):
    resume.windows(r, *names)
    for name in names:
        row = r[name]
        fields(row, "pressure cpu memory_events memory_limit io load time_ns")
        require(type(row["pressure"]) is dict and row["pressure"].keys() <= {"cpu", "memory", "io"}
                and all(type(x) is str and x for x in row["pressure"].values())
                and all(type(row[k]) is str and row[k] for k in ("cpu", "memory_limit", "memory_events"))
                and (row["io"] is None or type(row["io"]) is str)
                and len(row["load"]) == 3 and all(type(n) in (int, float) and math.isfinite(n)
                                                    and n >= 0 for n in row["load"]),
                "Incomplete Linux environment")


def navigation(r, expected):
    fields(r, "after before controls cycles drivers expected final host initial mtime page "
              "samples schema seed sessions setup_ns summary tools warmup workers")
    fields(r["tools"], "control candidate")
    for tool in r["tools"].values():
        fields(tool, "sha256 version")
    require(r["tools"]["candidate"]["sha256"] == expected and
            all(resume.positive(r[k]) for k in ("cycles", "page", "seed", "sessions", "setup_ns", "workers"))
            and all(resume.positive(x["turns"]) for x in r["expected"]), "Wrong release or navigation scope")
    observations(r, "before", "after")
    for k in ("initial", "final"):
        fields(r[k], "bytes files project_empty sha256 source_sha256")
        require(resume.positive(r[k]["files"]) and resume.positive(r[k]["bytes"]), "Wrong store counts")
    fields(r["mtime"], "first_ns order step_ns")
    require(resume.positive(r["mtime"]["first_ns"]) and resume.positive(r["mtime"]["step_ns"]),
            "Invalid rank spacing")
    for trial in [r["warmup"], *r["samples"]]:
        fields(trial, "arms order trial")
        require(type(trial["trial"]) is int, "Invalid trial number")
        for row in trial["arms"].values():
            fields(row, "launches wall_ns tasks_ns stale_reviews stdout_bytes user_us system_us cpu_us result_sha256")
            require(type(row["launches"]) is type(row["stale_reviews"]) is int and
                    (row["tasks_ns"] is None or resume.positive(row["tasks_ns"])), "Invalid navigation counters")
    opts = argparse.Namespace(sessions=10000, cycles=resume.COUNT, control=None, candidate=None)
    # The standalone checker also prints the summary. Emit only our combined result.
    with redirect_stdout(io.StringIO()):
        window.audit(r, opts)
    return r["summary"]


def checkpoint(r, expected, launcher):
    fields(r, "schema script launcher binary turns history_bytes setup_ns append_command_ns "
              "samples before host after audit_before audit audit_after audit_summary rejected summary")
    require(all(resume.positive(r[k]) for k in ("turns", "history_bytes", "setup_ns")),
            "Invalid checkpoint counts")
    observations(r, "before", "after", "audit_before", "audit_after")
    result = resume.session(r, expected, launcher)
    for name in ("summary", "audit_summary"):
        require(all(type(v) is int for stat in r[name].values() for v in stat.values()),
                "Invalid recovery statistics")
    return result


def recorded_benchmarks():
    drivers = window.drivers()
    for name in ("bench_session.py", "measure_child.cpp", "bench_journal.py", "check_chat.py"):
        drivers[name] = resume.sha(resume.SCRIPTS / name)
    pinned = archived_map(drivers)
    require(window.digest(pinned) == DRIVERS, "Changed archived session drivers")
    return pinned


def audit(window_path=LAB / "window.json", session_path=LAB / "session.json", binary=None):
    try:
        _, builds = platforms.audit()
        expected = builds["linux-x86_64"]["sha256"]
        require(resume.binary_id(resume.LAB, None) == window.ALPHA7, "Wrong archived navigation control")
        for path in (window_path, session_path):
            require(stat.S_ISREG(path.lstat().st_mode), "Expected a regular benchmark report")
        if binary is not None:
            require(binary.is_file() and resume.sha(binary) == expected, "Expected the alpha.8 Linux release")
        drivers = recorded_benchmarks()
        nav, recover = window.read_report(window_path), resume.load(session_path)
        require(machine(nav["host"], True) == machine(recover["host"], False)
                and nav["before"]["memory_limit"] == recover["before"]["memory_limit"],
                "Different host profiles")
        return dict(binary=expected, control=window.ALPHA7, window=navigation(nav, expected),
                    session=checkpoint(recover, expected, drivers["measure_child.cpp"]))
    except (OSError, KeyError, TypeError, OverflowError, AttributeError, RecursionError) as exc:
        raise ValueError("Missing or malformed session evidence") from exc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--window", type=Path, default=LAB / "window.json")
    parser.add_argument("--session", type=Path, default=LAB / "session.json")
    parser.add_argument("--binary", type=Path, help="Also hash the actual Linux x86-64 release")
    opts = parser.parse_args()
    try:
        print(json.dumps(audit(opts.window, opts.session, opts.binary), sort_keys=True))
    except ValueError as exc:
        parser.error(str(exc))
