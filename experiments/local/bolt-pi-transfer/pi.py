#!/usr/bin/env python3
"""Run the staged native Pi CLI with the original offline Messages worker."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import transfer_pins as pins

INPUTS = "86a1639d85efad1c65ba85a9bbc270d508f560761380d08ab0380c3ea0e8fbf4"
pi = pins.load("local_pi_transfer.py")
# validate() looks up the local peer digest on its own bolt module.
# Leave scripts/local_transfer.py and every other import of it untouched.
pi.bolt = pins.load("local_transfer.py")
pi.bolt.PEER = pins.PEER
require = pi.require
base_identity, base_capture, base_validate = pi.identity, pi.capture, pi.validate_row
base_stage, base_audit = pi.validate, pi.audit
RUNTIME = tuple(path for path in pi.release.read.runtime() if path.name != "cat")


def identity(form):
    pins.check(pi.bolt)
    cfg = base_identity(form)
    require(form in pi.FORMS and pi.pilot.PIN == pins.MODEL
            and Path(pi.pilot.peer.__file__).resolve() == pi.bolt.lab.PEER
            and pi.bolt.sha(pi.bolt.wire(cfg["inputs"])) == INPUTS, "Changed Pi protocol")
    drivers = pi.release.header("read-task")["drivers"]
    require(cfg["bwrap"] == drivers["bwrap"], "Changed sandbox")
    return dict(cfg, schema="bolt.pi-transfer10/1", adapter=pins.digest(HERE), pins=pins.digest(pins.HERE),
                peer=pins.PEER, order=pi.bolt.TRIALS, edits=2, paid_api_limit_microusd=0,
                libraries=drivers["libraries"], worker_runtime={str(p): drivers["runtime"][str(p)] for p in RUNTIME},
                runtime="scripted" if form == "scripted" else cfg["runtime"],
                tokenizer_threads=1 if form == "tokenize" else None,
                interrupt_eval=form == "inference", batch_tokens=512)


def validate(stage, cfg):
    require({str(p): pi.cli.pinned(p) for p in RUNTIME} == cfg["worker_runtime"],
            "Different namespace interpreter or libraries")
    return base_stage(stage, cfg)


def capture(stage, model, form, out):
    pins.capture_host()
    require((form == "scripted") == (model is None), "Only native trials require the pinned GGUF")
    base_capture(stage, model, form, out)


def validate_row(row, form):
    require(form in pi.FORMS, "Unknown Pi form")
    keys = {"case", "task", "status", "elapsed_us", "turns", "grade"}
    if "project" in row:
        keys.update(("answer", "refs", "exit", "auxiliary", "project", "seen", "calls", "stdout_bytes",
                     "stderr_bytes", "child_rss_kib", "wall_us"))
        require(row["auxiliary"] == 0 and 0 < row["wall_us"] <= row["elapsed_us"],
                "Unexpected endpoint or missing CLI time")
    require(set(row) == keys and type(row["elapsed_us"]) is int, "Unexpected Pi result")
    turns, calls = row["turns"], row.get("calls", [])
    require(len(calls) <= len(turns) and sum(t["elapsed_us"] for t in turns) <= row["elapsed_us"],
            "Incomplete Pi accounting")
    for index, turn in enumerate(turns):
        fields = {"elapsed_us", "prompt_bytes"}
        if "operation" in turn:
            fields.add("operation")
            if form == "tokenize":
                fields.add("prompt_tokens")
            if form == "inference":
                fields.update(("input_tokens", "output_tokens"))
        else:
            require(index == len(turns)-1, "Missing operation before a later turn")
        require(set(turn) == fields and all(type(turn[k]) is int for k in fields - {"operation"}),
                "Unexpected usage report")
        if "input_tokens" in fields:
            require(turn["input_tokens"] + turn["output_tokens"] <= 16384, "Invalid context size")
    base_validate(row, form)
    case = pi.bolt.CASES[row["case"]]
    if form != "inference":
        expected = ["ls", "read"] + (["edit"] if row["task"] == "fix" else []) + ["finish"]
        require([c["op"] for c in calls] == expected, "Wrong Pi control")
    seen, edits = set(), 0
    for index, call in enumerate(calls):
        op = call["op"]
        path = call.get("path")
        require(op in ("ls", "read", "edit", "finish", "withheld") and type(call["ack"]) is bool
                and (index == len(calls)-1 or call["ack"]) and type(call["request_bytes"]) is int
                and 0 < call["request_bytes"] <= pi.worker.messages.MAX_BODY
                and (row["status"] in ("outside_scope", "deadline", "worker_failed") if op == "withheld"
                     else op == turns[index].get("operation"))
                and (op not in ("finish", "withheld") or index == len(calls)-1 and not call["ack"])
                and set(call) == ({"op", "ack", "request_bytes", "path"} if op in ("read", "edit")
                                  else {"op", "ack", "request_bytes"}), "Unexpected Pi call")
        if op in ("read", "edit"):
            require(path in case["files"], "Wrong workspace")
        if op == "read" and call["ack"]:
            seen.add(path)
        if op == "edit":
            require(row["task"] == "fix" and path in seen and edits < 2, "Unapproved edit")
            edits += 1
            if call["ack"]:
                seen.remove(path)
    if "project" in row:
        require(row["seen"] == sorted(seen) and (edits or row["project"] == pi.worker.project(case["files"])),
                "Unaccounted Pi change or confirmation")
    else:
        require(row["status"] in ("deadline", "worker_failed", "backend_error") and not calls,
                "Missing worker result")


def audit(path, expected=None):
    try:
        return base_audit(pi.release.regular(path), expected)
    except (TypeError, AttributeError, KeyError, IndexError):
        raise ValueError("Wrong or incomplete Pi transcript") from None


pi.identity, pi.capture, pi.validate, pi.validate_row, pi.audit = identity, capture, validate, validate_row, audit

if __name__ == "__main__":
    pi.main()
