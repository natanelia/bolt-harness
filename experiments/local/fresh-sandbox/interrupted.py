"""Audit the original 13 receipts and the final two, charging the lost attempt as a failure."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run
from run import require, wire

PREFIX = "0e2b75e9021c39f189b2f047866ff648c94d44e39dd805f0411c47c1943e3250"
TAIL = "7c74b7dfbebcb7a1f06fee3d6b710e3b383a4d733fb14057f91969dc830cb721"
ADAPTER = "fdd980e4abe375efb9d16edbba501d197f7120d779be124ae1563f5c160e229c"


def locked(path, rows, digest):
    run.pin(path, digest, 2 << 20)
    entries = path.read_bytes().splitlines(keepends=True)
    result = [json.loads(b) for b in entries]
    require(len(entries) == rows and list(map(wire, result)) == entries, "Malformed observation")
    return result


def replay(header, rows, preflight, openings):
    config = run.configuration([2, 3], preflight, ADAPTER)
    require(wire(config) == wire(header) and len(rows) == len(config["order"]) == 16, "Different trial")
    seen = set()
    results = {}
    status = {}
    for i, ((case, arm), row) in enumerate(zip(config["order"], rows, strict=True), start=1):
        key = (case, arm)
        require(key not in status, "Duplicate task")
        if i == 14:
            require(wire(row) == wire(dict(case=case, arm=arm, incident="peer_terminated_early", delivered=False)),
                    "Missing attempt must stay a failure with unknown cost")
            status[key] = "lost"
            continue
        require(row["task"] not in seen, "Repeated receipt")
        seen.add(row["task"])
        grade = run.grade(row, case, arm, openings[case])
        results.setdefault(arm, []).append((row, grade))
        status[key] = ("delivered" if grade["delivered"] else "unfinished" if grade["exact_patch"]
                       else "wrong_draft" if row["usage"]["edits"] else "miss")
    grades = {}
    for arm, pairs in results.items():
        report = run.counts(pairs)
        attempts = {name: state for (name, group), state in status.items() if group == arm}
        memory = [s["result"]["peak_rss_kib"] for r, _ in pairs for s in r["steps"] if "result" in s]
        controllers = [r["peak_pss_kib"] for r, _ in pairs if r["peak_pss_kib"]]
        report.update(attempts=len(attempts), cases=attempts, missing=attempts_count(attempts, "lost"),
                      peak_peer_rss_kib=max(memory, default=None), peak_controller_pss_kib=max(controllers, default=None),
                      complete=(len(attempts) == len(pairs) and report["unknown_decodes"] == 0))
        grades[arm] = report
    return grades


def attempts_count(attempts, state):
    return sum(entry == state for entry in attempts.values())


def load():
    head, *prefix = locked(HERE / "blind-sandbox.jsonl", 14, PREFIX)
    info, *tail = locked(HERE / "blind-tail.jsonl", 4, TAIL)
    require(info == dict(schema="bolt.sandbox.tail/1", prefix=PREFIX,
                         driver=run.file_sha(HERE / "tail_fresh.py.txt")), "Different tail driver")
    run.pin(HERE.parent / "named-file/adapter.py", ADAPTER, 256 << 10)
    return (head, prefix + tail, *run.load_script(HERE / "scripted.jsonl"))


if __name__ == "__main__":
    print(json.dumps(replay(*load()), sort_keys=True, indent=2))
