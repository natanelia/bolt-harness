"""Classify the stopping point on four exposed cases with the unchanged controller and decoder."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import compare_reads as read

explain = read.original.explain


def extra(binary, home, journal):
    row = explain(binary, home, journal)
    # Only touch a finished journal created by this synthetic trial.
    process = subprocess.run([binary, "--json", "--state", journal.parent, "explain", journal.stem],
                             cwd=home/"project", env=dict(HOME=str(home), PATH=""),
                             stdin=subprocess.DEVNULL, capture_output=True, timeout=12)
    events = [json.loads(raw) for raw in process.stdout.splitlines()]
    last = events[-1]
    read.require(not process.stderr and last["event"] == "terminal" and process.returncode == row["exit"]
                 and last["receipt"]["task"] == journal.stem, "Replay changed")
    r = last["receipt"]
    row["summary"] = {
        "operations": [event["data"]["operation"] for event in events if event.get("operation") == "timing"],
        "counts": {k: v for k, v in r["usage"].items() if type(v) is int and v > 0},
        "reasons": r["reasons"],
    }
    return row


def audit(path):
    inputs = read.suite(False)
    with path.open("rb") as stream:
        rows = [json.loads(raw) for raw in stream]
    read.require([r["case"] for r in rows] == ["q01", "q04", "q11", "q12"], "Wrong observations")
    for row in rows:
        read.original.check(row, inputs[row["case"]])
        obs = row["summary"]
        read.require(obs["counts"]["decisions"] == len(row["calls"]) == obs["operations"].count("local")
                     and obs["counts"]["repeated_reads"] == 2 and row["unchanged"] is True
                     and obs["operations"].count("inspect") == len(row["calls"])
                     and row["status"] == "partial" and row["exit"] == 5 and not row["refs"]
                     and row["answer"] == read.sha(b"")
                     and len(obs["reasons"]) == 1 and obs["reasons"][0]["reason"].startswith("Two decisions"),
                     "Unexpected replay result")
    print(len(rows), "diagnostic sessions,", sum(len(row["calls"]) for row in rows), "decisions")


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--audit":
        return audit(Path(sys.argv[2]))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--standard", type=Path, required=True)
    parser.add_argument("--gguf", type=Path, required=True)
    parser.add_argument("--capture", type=Path, required=True)
    args = parser.parse_args()
    read.require(sys.flags.isolated and sys.dont_write_bytecode and __debug__
                 and sorted(os.sched_getaffinity(0)) == [0, 1] and ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0,
                 "Use isolated Python on CPUs 0 and 1")
    os.umask(0o077)
    inputs = read.suite(False)
    read.check_installs({"standard": args.standard})
    read.original.explain = extra
    with args.capture.open("xb") as stream:
        for name in ["q01", "q04", "q11", "q12"]:
            case = inputs[name]
            row = read.run("standard-reuse", args.standard, args.gguf, name, case["files"], case["question"])
            score = read.original.check(row, case)
            read.require(row["unchanged"], "Unexpected write")
            print(name, row["summary"], score, flush=True)
            stream.write(read.wire(row))
            stream.flush()
    audit(args.capture)


if __name__ == "__main__":
    main()
