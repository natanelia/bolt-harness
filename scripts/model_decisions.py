#!/usr/bin/env python3
"""Compare durable BoltRepair decisions with Rust. No model or guest service is used.

Generate with --tlc-jar and --out. Inspect a recording with --check using only
Python. The latter checks consistency of recorded facts, never authorship.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import ci_check as ci
import report

ROOT = report.ROOT
FORMAL = ROOT/"formal"
DRIVER = ROOT/"lab/decisions/decisions.rs"
sys.path.insert(0, str(FORMAL))
import check as models

FACTS = ("route", "stops", "base", "change", "observation", "guests", "calls", "pending")
FIELDS = set(FACTS) | {"pc", "stopMark", "durable", "verdict", "freshAtDelivery"}
SCHEMA = "bolt.decision-comparison/1"
require = report.require


def encode(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False)


def digest(rows):
    return hashlib.sha256("".join(encode(r)+"\n" for r in rows).encode("ascii")).hexdigest()


def states(text):
    """Parse only the flat typed records in the pinned one-variable model."""
    parts = re.split(r"(?m)^State (\d+):\s*", text)
    require(not parts[0].strip() and len(parts) > 1, "Missing state dump")
    rx = re.compile(r'(\w+)\s*\|->\s*("[a-zA-Z]+"|\d+|TRUE|FALSE|\{[^{}]*\})')
    graph = []
    for number, body in zip(parts[1::2], parts[2::2]):
        record = re.fullmatch(r"\s*(?:/\\\s*)?state\s*=\s*\[(.*)]\s*", body, re.S)
        require(record is not None, f"Malformed state {number}")
        data = {}
        position = 0
        for match in rx.finditer(record[1]):
            name, token = match.groups()
            require(name not in data and record[1][position:match.start()].strip() == ("," if data else ""),
                    f"Duplicate key or extra material in state {number}")
            position = match.end()
            if token.startswith("{"):
                value = json.loads("["+token[1:-1]+"]")
                require(name == "stops" and len(set(value)) == len(value)
                        and set(value) <= {"exhausted", "stale", "cancelled", "revoked"}, "Invalid stop set")
                value.sort()
            else:
                value = json.loads(token.lower() if token in ("TRUE", "FALSE") else token)
            data[name] = value
        require(set(data) == FIELDS and not record[1][position:].strip(), f"Incomplete state {number}")
        graph.append(data)
    require(len(graph) == len({encode(s) for s in graph}) == models.COVERAGE["BoltRepair"][1],
            "State dump is incomplete or duplicated")
    return sorted(graph, key=encode)


def explore(directory, jar):
    graphs = []
    for engine, command, _ in models.engines(jar):
        work = directory/engine
        work.mkdir()
        for name in ("BoltRepair.tla", "BoltRepair.cfg"):
            shutil.copyfile(FORMAL/name, work/name)
        models.exercise(engine, command+["-dump", "graph"], work, "BoltRepair", models.COVERAGE["BoltRepair"])
        path = work/"graph.dump"
        if not path.exists():
            path = work/"graph"
        require(path.stat().st_size < 8*1024*1024, "Oversized dump")
        graphs.append(states(path.read_text(encoding="utf-8")))
    require(len(graphs) == 2 and ci.same(*graphs), "Reachable states differ between tla-ts and TLC")
    return graphs[0]


def facts(state):
    # A stop in review can block export without retroactively changing a
    # successful delivery. freshAtDelivery tells which stops had arrived.
    row = {key: state[key] for key in FACTS}
    if state["freshAtDelivery"]:
        row["stops"] = []
    return row


def rust(directory, terminal):
    # Keep the installed sources, Cargo.toml and lock file byte-for-byte
    # intact. The only addition is one integration test in a disposable copy.
    work = directory/"rust"
    (work/"tests").mkdir(parents=True)
    for name in ("src", "examples"):
        shutil.copytree(ROOT/name, work/name)
    for name in ("Cargo.lock", "Cargo.toml"):
        shutil.copyfile(ROOT/name, work/name)
    shutil.copyfile(DRIVER, work/"tests/decisions.rs")
    inputs = "".join(encode(facts(s))+"\n" for s in terminal)
    (work/"inputs.jsonl").write_bytes(inputs.encode("ascii"))
    env = os.environ.copy()
    env.pop("BOLT_TRUSTED_GUEST", None)
    subprocess.run(["cargo", "test", "--offline", "--locked", "--test", "decisions", "--",
                    "--exact", "replay_decisions", "--test-threads=1"], check=True, env=env,
                   cwd=work, timeout=300, stdin=subprocess.DEVNULL)
    lines = (work/"observed.jsonl").read_bytes().splitlines()
    meta, *results = [json.loads(line) for line in lines]
    require(meta == {"contract": ci.CONTRACT, "runner": ci.IMAGE}
            and report.frozen_contract(ci.IMAGE, work) == ci.CONTRACT, "Rust contract drift")
    require(len(results) == len(terminal), "Missing Rust result")
    for index, (state, result) in enumerate(zip(terminal, results)):
        require(result["id"] == index, "Rust record order changed")
        yield {"state": state, "cases": result["cases"]}


def reasons(row):
    """Causes independent of precedence. The model supplies the expected exit."""
    causes = {"blocked" if stop == "revoked" else stop for stop in row["stops"]}
    if row["pending"]:
        causes.add("unresolved")
    if row["route"] in ("editedTests", "noIsolation"):
        causes.add("blocked")
    if row["route"] == "changedDiff" or row["observation"] == "oldRevision":
        causes.add("stale")
    if (row["base"] in ("wrongFailure", "noBaseline")
            or row["observation"] in ("truncated", "changedInventory", "missing")):
        causes.add("partial")
    if (row["observation"] == "mutatedInput" or
            (row["observation"] == "complete" and row["change"] != "correct")):
        causes.add("failed")
    return causes


def splits(row):
    """Delivery allows a source recheck and one clock result."""
    stops = row["stops"]
    for mask in range(1 << len(stops)):
        late = {s for i, s in enumerate(stops) if mask & (1 << i)}
        if "revoked" in late or {"cancelled", "exhausted"} <= late:
            continue
        if (len(late) == len(stops) and late and row["observation"] == "none"
                and not reasons({**row, "stops": []})):
            # A run stopping before it had any result cannot have first
            # discovered *all* its stop reasons after preparation.
            continue
        yield mask


def validate(rows):
    outcomes = Counter()
    ties = 0
    example = None
    for group in rows:
        state = group["state"]
        require(set(state) == FIELDS and state["pc"] == "done" and state["durable"] is True,
                "Expected a durable end state")
        row = facts(state)
        causes = reasons(row)
        verdict = state["verdict"]
        require([r["late"] for r in group["cases"]] == list(splits(row)), "Missing delivery split")
        for case in group["cases"]:
            result = case["outcome"]
            code, status = result["exit"], result["status"]
            require(ci.integer(code) and ci.CODES[verdict] == ci.CODES[status] == code,
                    f"Exit differs from BoltRepair at {encode(state)}")
            require(set(result["reasons"]) == causes, f"Lost or unexpected reason at {encode(state)}")
            require((verdict == "verified") == (not causes), "Evidence-free acceptance")
            if status != verdict:
                # Report, never hide, the two captions for the same PRD exit.
                require({verdict, status} == {"partial", "stale"} <= causes and code == 5,
                        "Unexpected difference in verdicts")
                ties += 1
                if example is None:
                    example = {"input": row, "model": verdict, "rust": result}
            outcomes[status] += 1
    return dict(terminal_states=len(rows), comparisons=sum(outcomes.values()), outcomes=dict(outcomes),
                label_differences=ties, example=example, records_sha256=digest(rows))


def sources():
    return {p.relative_to(ROOT).as_posix(): models.digest(p) for p in [
        Path(__file__).resolve(), DRIVER, FORMAL/"BoltRepair.tla", FORMAL/"BoltRepair.cfg", FORMAL/"check.py",
        ROOT/"scripts/ci_check.py", ROOT/"scripts/report.py",
    ]}


def recording(path):
    header, *rows, summary = [json.loads(line) for line in path.read_bytes().splitlines()]
    require(header["schema"] == SCHEMA and header["inputs"] == sources()
            and header["tlc_sha256"] == models.TLC_SHA256
            and header["contract"] == report.frozen_contract(ci.IMAGE) == ci.CONTRACT
            and header["distinct"] == models.COVERAGE["BoltRepair"][1]
            and header["engines"] == {"tla-ts": "0.0.24", "tlc": "1.8.0"},
            "Decision model inputs have changed")
    terminal = [r["state"] for r in rows]
    require(terminal == sorted(terminal, key=encode) and len({encode(r) for r in terminal}) == len(rows)
            and len(rows) == header["durable"] > 0 and digest(terminal) == header["terminal_sha256"],
            "Decision coverage changed")
    require(ci.same(validate(rows), summary), "Decision comparison summary changed")
    return summary


def explorer(path):
    """Extract actual early-stop decisions for a small, complete 6 × 16 view."""
    summary = recording(path)
    data = {key: [None]*16 for key in ("correct", "clearAll", "mutatedInput", "oldRevision", "truncated", "pending")}
    signals = ["cancelled", "exhausted", "revoked", "stale"]
    for line in path.read_bytes().splitlines()[1:-1]:
        row = json.loads(line)
        state = row["state"]
        if state["route"] != "external" or state["guests"] != 2:
            continue
        if state["stops"] and state["freshAtDelivery"]:
            continue  # a source change after a successful review belongs to the export path
        key = state["observation"]
        if key == "complete":
            key = state["change"]
        elif state["change"] != "correct":
            continue
        elif state["pending"]:
            key = "pending"
        if key not in data:
            continue
        mask = sum(1 << signals.index(stop) for stop in state["stops"])
        require(data[key][mask] is None, "Ambiguous decision example")
        check = row["cases"][0]
        require(check["late"] == 0, "Missing simultaneous stop inputs")
        data[key][mask] = {"model": state["verdict"], **check["outcome"]}
    require(all(all(items) for items in data.values()), "Decision examples incomplete")
    return {"summary": summary, "choices": data, "signals": signals}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", type=Path, help="Validate a saved recording with Python only")
    mode.add_argument("--out", type=Path, help="Fresh output file for a new comparison")
    parser.add_argument("--tlc-jar", type=Path, help="Pinned official TLC jar required for a new comparison")
    args = parser.parse_args()
    if args.check:
        print(encode(recording(args.check)))
        return
    if args.out.exists() or not args.tlc_jar:
        parser.error("Supply --tlc-jar and a fresh output path.")
    with tempfile.TemporaryDirectory(prefix="bolt-decisions-") as folder:
        work = Path(folder)
        graph = explore(work, args.tlc_jar)
        terminal = [s for s in graph if s["pc"] == "done" and s["durable"]]
        header = dict(schema=SCHEMA, contract=ci.CONTRACT, inputs=sources(),
                      engines={"tla-ts": "0.0.24", "tlc": "1.8.0"}, tlc_sha256=models.TLC_SHA256,
                      distinct=len(graph), durable=len(terminal), graph_sha256=digest(graph),
                      terminal_sha256=digest(terminal))
        rows = list(rust(work, terminal))
        summary = validate(rows)
        with args.out.open("xb") as dest:
            for item in [header, *rows, summary]:
                dest.write((encode(item)+"\n").encode("ascii"))
        print(encode(recording(args.out)))


if __name__ == "__main__":
    main()
