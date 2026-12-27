#!/usr/bin/env python3
"""Recheck five alpha.9 terminal captures, historical navigation and recovery without executing Bolt."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import audit_sessions8 as history
import audit_tty8 as tty
from audit_platforms import read, unique
import bench_session_window9 as paired
from check_evidence import require
from report_prompt9 import current, releases

FILES = ("chat.json", "flow.jsonl", "streams.json", "churn.jsonl", "flood.jsonl", "session.json", "window.json")


def captures(folder):
    return {name: sha256(read(folder / name, limit=1024 * 1024)).hexdigest() for name in FILES}


def replay(folder, pins):
    """The session window compares one native command in each release, without a freshness review."""
    expected = {arm: dict(version="bh " + pins[k]["version"], sha256=pins[k]["sha256"])
                for arm, k in (("control", "control"), ("candidate", "trial"))}
    require(expected == paired.TOOLS, "Unexpected terminal study releases")
    before = captures(folder)
    trial = pins["trial"]
    binary = trial["sha256"]
    # The original churn reader predates duplicate-field checks in recorded trials.
    with (folder / "churn.jsonl").open("rb") as rows:
        for line in rows:
            row = json.loads(line, object_pairs_hook=unique)
            require(all(type(row[k]) is int for k in ("sessions", "round", "at_ns", "elapsed_ns", "duration_ns")
                        if k in row), "Invalid churn timing or count")
    streams, header = tty.observations(folder, binary, trial["version"])
    nav = paired.window.read_report(folder / "window.json")
    result = paired.audit(nav, 10000, history.resume.COUNT)
    recover = history.resume.load(folder / "session.json")
    drivers = paired.window.drivers()
    for name in ("bench_session.py", "measure_child.cpp", "bench_journal.py", "check_chat.py"):
        drivers[name] = history.resume.sha(history.resume.SCRIPTS / name)
    require(paired.digest(drivers) == history.DRIVERS, "Changed archived session drivers")
    session = history.checkpoint(recover, binary, drivers["measure_child.cpp"])
    host = nav["host"]
    require(history.machine(host, True) == history.machine(recover["host"], False)
            == (header["cpu"], header["affinity"], header["kernel"], host["quota"])
            and host["python"] == header["python"]
            and nav["before"]["memory_limit"] == recover["before"]["memory_limit"]
            == header["initial"]["memory_limit"], "Different terminal and session host profiles")
    require(before == captures(folder), "Changed terminal evidence during replay")
    return dict(schema="bolt.terminal-replay/1", tools=expected, captures=before, terminal=streams,
                sessions=dict(host=host, memory_limit=nav["before"]["memory_limit"], window=result,
                              session=session, window_setup_ns=nav["setup_ns"], session_setup_ns=recover["setup_ns"],
                              workers=nav["workers"], sessions=nav["sessions"], page=nav["page"],
                              turns=recover["turns"], history_bytes=recover["history_bytes"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=current.LAB / "terminal")
    args = parser.parse_args()
    try:
        print(json.dumps(replay(args.folder, releases()), indent=2, sort_keys=True, allow_nan=False))
    except (ValueError, OSError, TypeError, AttributeError, KeyError, IndexError,
            OverflowError, StopIteration, RecursionError) as err:
        parser.error("Terminal report withheld. " + str(err))
