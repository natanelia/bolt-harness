#!/usr/bin/env python3
"""Run the packaged Linux checker as a fail-closed, offline CI change job.

Keep this file and the binary in a trusted location outside the project.
Invoke via python3 -I. No patches are published. No event file or stdin can
substitute for the fresh child process started here.
"""
import argparse
import hashlib
import itertools
import json
import os
from pathlib import Path
import platform
import re
import signal
import stat
import struct
import subprocess
import sys
import time


EXECUTABLE = "248c1687c2b768576251d5da571c3caf1f4ce44d5303aa34e1e2a8ec58dad85c"
IMAGE = "sha256:4b06583614ff0d7874c89f3b8d01cec9bf01d8eb1341153ebf0e12562601ce75"
CONTRACT = "3bd70b471a219e668f7e74121ca833e40631ed9c5b537c45edd2fb5ea94463be"
POLICY = "bolt.local-fixture/1"
PROFILE = "linux-amd64/qemu-tcg/2"
FILES = {"python": "graph.py", "javascript": "graph.js", "typescript": "graph.ts"}
CODES = {"verified": 0, "failed": 1, "blocked": 2, "exhausted": 3, "provider": 4, "partial": 5,
         "stale": 5, "unresolved": 6, "cancelled": 130}
MAX_STREAM = 256*1024
MAX_EVENT = 96*1024
PHASES = ("setup", "import", "isolation", "baseline", "external_diff", "seal", "candidate", "acceptance")


class Unknown(Exception):
    pass


def require(ok):
    if not ok:
        raise Unknown()


def same(a, b):
    """Use JSON equality with strict booleans and integer representation."""
    return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(b, sort_keys=True, allow_nan=False)


def integer(n):
    return type(n) is int and 0 <= n < 2**64


def hex_id(s, size=64):
    return isinstance(s, str) and re.fullmatch("[0-9a-f]{"+str(size)+"}", s) is not None


def digest(*parts):
    h = hashlib.sha256()
    for part in parts:
        h.update(struct.pack("<Q", len(part)))
        h.update(part)
    return h.hexdigest()


def cases():
    """Independent description of the 44 fixed development inputs."""
    report = "AB AC BA"
    yield from [(report, "B"), (report, ""), ("", ""), ("", "B"), (report, "Z"), ("BB AA AA CB", "B"),
                ("CA AB CA BA AC", "BB"), ("BC DE EA AD CC DE", "AC")]
    for a, b in itertools.product("ABC", repeat=2):
        for gone in ("A", "B", "C", "ABC"):
            yield f"{a}{b} {b}{a} DE {a}{b}", gone


def expected(phase):
    rows = []
    passed = 0
    for i, (graph, removed) in enumerate(cases()):
        links = [list(edge) for edge in graph.split()]
        valid = [pair for pair in links if set(pair).isdisjoint(removed)]
        output = [pair for pair in links if pair[0] not in removed] if phase == "baseline" else valid
        passed += int(output == valid)
        rows.append({"id": i, "output": output, "previous": links})
    observed = json.dumps(rows, separators=(",", ":")).encode("ascii")
    require(len(rows) == 44)
    return {"digest": digest(b"bolt.observations/1", observed), "passed": passed, "failed": 44-passed,
            "phase": phase, "inventory": 44, "skips": 0, "previous_unchanged": True,
            "witness": rows[0], "boundary": rows[1], "reproduced": phase == "baseline",
            "regressions_passed": passed - int(phase == "candidate")}


def decode(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result)
            result[key] = value
        return result

    def invalid(_):
        raise Unknown()

    require(0 < len(data) <= MAX_STREAM and data.endswith(b"\n"))
    lines = data[:-1].split(b"\n")
    require(1 <= len(lines) <= 32)
    events = []
    for number, line in enumerate(lines, 1):
        require(0 < len(line) <= MAX_EVENT)
        item = json.loads(line.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid, parse_float=invalid)
        require(item["schema"] == "bolt.event/1" and integer(item["seq"]) and item["seq"] == number)
        require((item["event"] == "terminal") == (number == len(lines)))
        events.append(item)
    return events


def check_manifest(entry, lang):
    require(entry["path"] == FILES[lang] and integer(entry["mode"]) and entry["mode"] <= 0o777)
    require(integer(entry["bytes"]) and 0 < entry["bytes"] <= 2048 and hex_id(entry["content"]))
    expected_id = digest(b"bolt.working/1", entry["path"].encode(), b"file",
                         struct.pack(">I", entry["mode"]), entry["content"].encode())
    require(entry["revision"] == expected_id)


def check_claims(r, lang, budget, memory):
    env = r["environment"]
    require(env["runner"] == IMAGE and env["profile"] == PROFILE and env["network"] == "off"
            and env["storage"] == "ephemeral" and env["language"] == lang and env["host"] == "linux-x86_64")
    require(r["schema"] == "bolt.receipt/1" and r["status"] == "verified" and r["policy"] == POLICY
            and r["route"] == "external" and integer(r["exit"]) and r["exit"] == 0)
    require(r["contract"]["digest"] == CONTRACT and r["contract"]["required"] == 44
            and r["contract"]["id"] == "stale-link/1")
    require(r["unresolved_effects"] == r["host_changes"] == r["reasons"] == [])
    require(same(r["limits"], {"max_changes": 1, "max_guest_runs": 2, "max_model_calls": 1,
                               "memory_mib": memory, "seconds": budget, "spend_ceiling_microusd": 0}))
    require(memory >= 768 and budget > 0)
    for name in ["amount_microusd", "model_calls", "metered_calls", "outstanding_microusd", "guest_attempts"]:
        count = r["usage"][name]
        require(integer(count) and count == (2 if name == "guest_attempts" else 0))
    for key, phase, revision in [("before", "baseline", r["base"]), ("after", "candidate", r["candidate"])]:
        check_manifest(revision, lang)
        check = r[key]
        for k, value in expected(phase).items():
            require(same(check[k], value))
        require(check["revision"] == revision["revision"])
    require(r["before"]["first_failure"]["id"] == 0 and r["before"]["first_failure"]["expected"] == [["A", "C"]])
    require(r["before"]["first_failure"]["actual"] == r["before"]["witness"]["output"])
    require(r["before"]["first_failure"]["links"] == r["before"]["witness"]["previous"] and
            r["before"]["first_failure"]["removed"] == ["B"])
    require(r["after"]["first_failure"] is None and r["base"]["mode"] == r["candidate"]["mode"]
            and r["base"]["revision"] != r["candidate"]["revision"])
    require([o["id"] for o in r["obligations"]] == ["repro", "survivor", "previous", "boundary", "required"])
    for obligation in r["obligations"]:
        check = r["before"] if obligation["id"] == "repro" else r["after"]
        require(obligation["state"] == "supported" and obligation["inputs"] == [CONTRACT, check["revision"]])
        require(obligation["evidence_refs"] == [check["digest"]] and obligation["scope"] == FILES[lang]
                and obligation["verifier"] == "stale-link/1")
    require(r["review"] == {"decision": "pending", "review_ms": None})


def check_stream(events, r):
    task = r["task"]
    require(hex_id(task, 32) and all(e["task"] == task for e in events))
    plan = events[0]
    require(plan["event"] == "plan" and plan["route"] == "external" and plan["host_publication"] is False
            and plan["scope"] == "stale-link/1" and plan["checks"] == 44 and plan["guest"] == IMAGE
            and plan["profile"] == PROFILE and same(plan["base"], r["base"]) and same(plan["limits"], r["limits"]))
    trace = r["trace"]
    require([s["operation"] for s in trace["spans"]] == list(PHASES))
    cursor = 1
    previous = 0
    effect_ids = set()
    for i, span in enumerate(trace["spans"]):
        op = span["operation"]
        rev = ("working" if not i else r["candidate" if op in ("candidate", "acceptance") else "base"]["revision"])
        require(span["task"] == task and span["seq"] == i+1 and span["revision"] == rev
                and same(span["parents"], [i] if i else []) and span["outcome"] == "complete")
        require(all(integer(span[k]) for k in ("queue_us", "start_us", "finish_us", "decision_gap_us", "charge_microusd")))
        require(span["queue_us"] == previous <= span["start_us"] <= span["finish_us"] <= r["elapsed_us"])
        require(span["decision_gap_us"] == span["start_us"]-previous and span["charge_microusd"] == 0)
        previous = span["finish_us"]
        if i:
            start = events[cursor]
            require(start["event"] == "start" and start["operation"] == op and start["revision"] == rev)
            cursor += 1
        m = span["metrics"]
        require(m["truncated"] is False)
        if op in ("baseline", "candidate"):
            guest = events[cursor]
            require(guest["event"] == "guest_created" and guest["phase"] == op and hex_id(guest["effect"], 32))
            effect_ids.add(guest["effect"])
            cursor += 1
            require(all(integer(m[k]) and m[k] > 0 for k in ("bytes_in", "bytes_out", "qemu_elapsed_us",
                                                            "guest_driver_us", "qemu_rss_kib", "worker_rss_kib")))
            require(same(m["command_exit"], 0) and same(m["driver_exit"], 0))
            require(span["start_us"] <= m["first_byte_us"] <= span["finish_us"])
        event = events[cursor]
        require(event["event"] == "span" and same(event["span"], span))
        cursor += 1
        if op in ("baseline", "candidate"):
            observation = events[cursor]
            phase = r["before" if op == "baseline" else "after"]
            require(observation["event"] == "observation" and observation["phase"] == op
                    and observation["revision"] == rev and observation["inventory"] == 44
                    and same(observation["witness"], phase["witness"]))
            cursor += 1
    require(cursor == len(events)-1 and len(effect_ids) == 2)
    final = trace["spans"][-1]
    require(final["start_us"] <= trace["first_valid_candidate_us"] <= final["finish_us"])


def assess(raw, exit_code, lang, budget, memory, started_ms, finished_ms, wall_us, candidate=None):
    """Validate a fresh process. No task bytes are copied to diagnostics on failure."""
    try:
        events = decode(raw)
        terminal = events[-1]
        require(integer(exit_code) and integer(terminal["exit"])
                and CODES[terminal["status"]] == terminal["exit"] == exit_code)
        if exit_code:
            return terminal["status"], {}
        r = terminal["receipt"]
        check_claims(r, lang, budget, memory)
        check_stream(events, r)
        require(integer(r["started_ms"]) and integer(r["valid_until_ms"]) and integer(terminal["delivery_us"]))
        require(started_ms <= r["started_ms"] <= finished_ms < r["valid_until_ms"]
                and r["valid_until_ms"]-r["started_ms"] == 7*86400*1000)
        require(integer(r["elapsed_us"]) and r["elapsed_us"] <= terminal["delivery_us"] <= wall_us)
        if wall_us > budget * 1_000_000:
            return "exhausted", {}
        if candidate is not None and candidate != r["candidate"]["revision"]:
            return "stale", {}
        return "verified", dict(contract="stale-link/1", task=r["task"], base=r["base"]["revision"],
                                candidate=r["candidate"]["revision"], passed=44, skipped=0,
                                wall_us=wall_us, metered_calls=0, human_review="pending")
    except (KeyError, Unknown, TypeError, ValueError, OverflowError, RecursionError, IndexError, AttributeError):
        return "unresolved", {}


def run(args):
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        return "blocked", {}
    path = args.binary.absolute()
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > 8*1024*1024:
        return "blocked", {}
    if hashlib.sha256(path.read_bytes()).hexdigest() != EXECUTABLE:
        return "blocked", {}
    command = [path, "--bare", "--json", "--state", args.state.absolute(), "--timeout", str(args.timeout),
               "--memory-mib", str(args.memory_mib), "--max-spend", "0", "check", "--contract", "stale-link",
               "--language", args.language, "--base", args.base.absolute(), "--patch", args.patch.absolute()]
    if args.expected_revision is not None:
        command.extend(["--expected-revision", args.expected_revision])
    # Both script and executable must stay outside the candidate's write scope.
    # The child owns guest cancellation, teardown and durable receipts.
    events = bytearray()
    total = 0
    before = time.time_ns()//1_000_000
    start = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    with subprocess.Popen(command, env={"NO_COLOR": "1", "PATH": "/usr/bin:/bin"}, cwd="/",
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as p:
        def interrupt(signum, _):
            if p.poll() is None:
                p.send_signal(signum)
        old_handlers = {sig: signal.signal(sig, interrupt) for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
        try:
            while chunk := p.stdout.read(16384):
                total += len(chunk)
                if total <= MAX_STREAM:
                    events.extend(chunk)
            code = p.wait()
        finally:
            for sig, old in old_handlers.items():
                signal.signal(sig, old)
    wall_us = (time.clock_gettime_ns(time.CLOCK_BOOTTIME)-start)//1000
    after = time.time_ns()//1_000_000
    if total != len(events):
        return "unresolved", {}
    return assess(bytes(events), code, args.language, args.timeout, args.memory_mib,
                  before, after, wall_us, args.expected_revision)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("binary", "base", "patch", "state"):
        p.add_argument("--"+name, type=Path, required=True)
    p.add_argument("--language", choices=tuple(FILES), required=True)
    p.add_argument("--timeout", type=int, default=120)
    p.add_argument("--memory-mib", type=int, default=1024)
    p.add_argument("--expected-revision", help="Require this full candidate revision from prior review")
    args = p.parse_args()
    if args.expected_revision is not None and not hex_id(args.expected_revision):
        p.error("Use the complete lowercase candidate revision.")
    try:
        status, details = run(args)
    except OSError:
        status, details = "unresolved", {}
    result = dict(schema="bolt.ci/1", status=status, exit=CODES[status], **details)
    print(json.dumps(result, separators=(",", ":")))
    return result["exit"]


if __name__ == "__main__":
    sys.exit(main())
