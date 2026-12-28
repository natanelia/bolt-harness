"""Diagnose the launchers only on the public example. This isn't a graded sample."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent/"full-view")]
import fixture
import compare_reads as run
import choice
import materialize

DIRECT = ("1addd85ba3a3f8527cd9f8302939b0d3bc7d27f113383752c5da30b1e649dc27",
          "fa73e250f967127b6afac80eb3b68f664b0800d7483be01c68ad4658dbd22adc")


def register():
    run.PINS["direct"] = DIRECT
    run.ARMS["direct-reuse"] = ("direct", True)


def environment():
    run.require(sys.flags.isolated and sys.dont_write_bytecode and __debug__
                and sorted(os.sched_getaffinity(0)) == [0, 1] and ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0,
                "Use isolated Python on CPUs 0 and 1")
    os.umask(0o077)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--direct", required=True, type=Path)
    parser.add_argument("--standard", type=Path)
    parser.add_argument("--gguf", required=True, type=Path)
    parser.add_argument("--capture", required=True, type=Path)
    args = parser.parse_args()
    environment()
    register()
    roots = {"direct": args.direct}
    if args.standard:
        roots["standard"] = args.standard
    run.check_installs(roots)
    target = args.direct/"integrations/local/chat.py"
    run.require(target.read_bytes() == materialize.create(materialize.load("chat.py")), "Different research adapter")
    case = dict(id="welcome", files={"options.py": fixture.BODY, "preview.py": "WEEKLY_DAY = 'Sunday'\n"},
                path="options.py", line=2, expected="Thursday", question=fixture.MESSAGE)
    with args.capture.open("xb") as stream:
        for label, folder in roots.items():
            facts = run.run(label + "-reuse", folder, args.gguf, case["id"], case["files"], case["question"])
            score = run.original.check(facts, case)
            stream.write(run.wire(facts))
            stream.flush()
            print(label, facts["status"], facts["wall_us"], score, facts["calls"],
                  "declined", facts["answer"] == run.sha(choice.NO_VALUE.encode()), flush=True)


if __name__ == "__main__":
    main()
