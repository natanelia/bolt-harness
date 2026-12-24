#!/usr/bin/env python3
"""Interrupt genuine guest-checked repairs while the launcher is stopped.

Linux only. Use private copies of the public defect. No account, paid model,
checkout change, untrusted host execution or Docker administration required.
"""
import argparse
import json
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
import time

import check_dedent as demo
from compare import ROOT, require, sha, terminal, tree
from compare_task_launchers import arguments, check_trace


def first_decision(child, limit):
    prefix = bytearray()
    while len(prefix) <= 256*1024:
        left = limit - time.monotonic()
        require(left > 0 and select.select([child.stdout], [], [], left)[0],
                "Decision prompt timed out")
        chunk = os.read(child.stdout.fileno(), 8192)
        require(chunk, "Exited before the expected decision prompt")
        prefix.extend(chunk)
        if prefix.endswith(b"\n") and json.loads(prefix.splitlines()[-1])["event"] == "decision_required":
            return bytes(prefix)
    raise ValueError("Decision prompt is oversized")


def exercise(binary, out, case):
    out.mkdir(mode=0o700)
    project = out/"copy"
    (project/"Lib").mkdir(parents=True)
    shutil.copyfile(demo.FIXTURE/demo.ENTRY, project/demo.ENTRY)
    args, _ = arguments("repair", "per_task")
    args[args.index(demo.FIXTURE)] = project
    cmd = [binary, "--json", "--state", out/"private"]
    env = dict(PATH=os.defpath, HOME=str(out), NO_COLOR="1")
    child = subprocess.Popen([*cmd, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, cwd=out, env=env, bufsize=0)
    try:
        before = first_decision(child, time.monotonic() + 120)
        data = None
        signal_ns = time.monotonic_ns()
        if case == "cancel":
            child.send_signal(signal.SIGINT)
            # Keep stdin open. Delivery must not wait for another client action.
            require(select.select([child.stdout], [], [], 50)[0], "Cancellation did not wake the controller")
        elif case == "changed":
            with (project/demo.ENTRY).open("ab") as f:
                f.write(b"\n# developer change\n")
            data = json.dumps(demo.actions()[0]).encode() + b"\n"
        elif case != "disconnect":
            raise ValueError("Invalid case")
        rest, err = child.communicate(data, timeout=60)
        elapsed = (time.monotonic_ns() - signal_ns)//1000
    finally:
        if child.poll() is None:
            child.send_signal(signal.SIGINT)
            child.communicate(timeout=90)
    (out/"run.jsonl").write_bytes(before + rest)
    rows = terminal(before + rest)
    r = rows[-1]["receipt"]
    status, code = {"cancel": ("cancelled", 130), "disconnect": ("partial", 5), "changed": ("stale", 5)}[case]
    require(not err and r["status"] == rows[-1]["status"] == status
            and child.returncode == rows[-1]["exit"] == code
            and r["usage"]["guest_attempts"] == r["usage"]["checks"] == 1
            and not r["usage"]["edits"] and not r["host_changes"] and not r["unresolved_effects"]
            and r["first_eligible_us"] is None and r["candidate"] is None
            and not any(e["event"] == "observation" for e in rows), "Incorrect interrupted outcome")
    expected = (demo.FIXTURE/demo.ENTRY).read_bytes()
    if case == "changed":
        expected += b"\n# developer change\n"
    require((project/demo.ENTRY).read_bytes() == expected, "Overwrote developer work")

    def load(cmd_name):
        proc = subprocess.run([*cmd, cmd_name, r["task"]], cwd=out, env=env, input=b"",
                              capture_output=True, timeout=15)
        (out/(cmd_name+".jsonl")).write_bytes(proc.stdout)
        stream = terminal(proc.stdout)
        require(not proc.stderr and proc.returncode == stream[-1]["exit"], "Incomplete recovery")
        return stream

    recovery = load("recover")
    history = recovery[-1]["result"]
    require(history["state"] == "complete" and history["recorded"] == status
            and history["pending"] is history["launcher"] is None and not history["more"]
            and history["grants_restored"] == history["effects_replayed"] == 0, "Lost or replayed state")
    records = [e["kind"] for e in history["events"]]
    require(records == ["start", "launcher", "intent", "settled", "check", "retired", "prepared", "delivery"],
            "Changes or unmatched cleanup in interrupted task")
    if case != "changed":
        check_trace(r, load("explain"), recovery, "per_task", [r["before"]])
    return dict(case=case, status=status, exit=code, task=r["task"], records=records,
                after_intervention_us=elapsed, guest_attempts=1, unresolved=r["unresolved_effects"],
                unchanged_project=True, binary=sha(binary), receipt=sha(out/"run.jsonl"))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary", type=Path)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    demo.inputs()
    source = tree(demo.FIXTURE)
    binary, folder = args.binary.resolve(strict=True), args.out.resolve()
    require(not folder.is_relative_to(ROOT.resolve()), "Keep private test data outside the checkout")
    folder.mkdir(mode=0o700, exist_ok=False)
    for name in ["cancel", "changed", "disconnect"]:
        row = exercise(binary, folder/name, name)
        require(tree(demo.FIXTURE) == source, "Fixture changed")
        with (folder/"outcomes.jsonl").open("a") as sink:
            print(json.dumps(row, sort_keys=True), file=sink)
        print(name, row["status"], row["after_intervention_us"], "us including teardown", flush=True)
