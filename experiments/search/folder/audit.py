"""Cross-check independent watch counts and scripted behavior on both measured controllers."""
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from paired import TAGS, SCRIPTS, audit, require


def load(stem, tag, binary):
    row = json.loads((HERE / f"{stem}-{tag}.json").read_bytes())
    driver = SCRIPTS / f"check_sandbox_{stem}.py"
    require(row["driver"] == sha256(driver.read_bytes()).hexdigest() and row["binary"] == binary
            and row["host"] == "Linux" and row["machine"] == "x86_64" and row["inference"] is False,
            "Capture uses a different controller or driver")
    return row


def main():
    data = audit(HERE/"results.jsonl")
    require(data["n"] == 100 and len(set(data["binaries"].values())) == 2, "Wrong trial")
    baseline = None
    commands = None
    for suffix, tag in zip("ab", TAGS, strict=True):
        binary = data["binaries"][tag]
        tests = load("folders", suffix, binary)
        tests.pop("binary")
        require(tests["local"] == 18 and tests["decisions"] == 20
                and [r["exit"] for r in tests["tasks"]] == [0, 5, 5, 0, 5, 5]
                and all(not r["host_changes"] and not r["guest_runs"] for r in tests["tasks"])
                and (baseline is None or tests == baseline), "Changed behavior")
        baseline = tests
        records = load("walks", suffix, binary)
        before = suffix == "a"
        require(records["control"] is before and records["decisions"] == 0, "Unexpected watch recording")
        actions = [row["command"] for row in records["searches"]]
        require(commands is None or commands == actions, "Changed sequences")
        commands = actions
        opens = [2, 1, 1, 2, 1, 2, 2, 1, 0, 2, 0, 2, 0, 2, 1, 2, 1]
        if before:
            opens = [2 if n else 0 for n in opens]
        require([row["opens"] for row in records["searches"]]
                == [{".env": 0, "note.js": n, "rate.py": n} for n in opens], "Unexpected file open")
        print(tag, len(actions), "commands,", 2*sum(opens), "source opens, 0 excluded opens")


if __name__ == "__main__":
    main()
