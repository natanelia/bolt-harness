#!/usr/bin/env python3
"""Offline Linux paired first-page interruption. Run with Python -ISB from the repository root."""
import argparse
import array
from collections import Counter
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import select
import signal
import subprocess
import sys
import tempfile
import termios
import time

sys.path.insert(0, str(Path("scripts").resolve(strict=True)))
import check_client_output as lab
from bench_cli import host
from check_evidence import digest
from compare import distribution, environment

require = lab.require
clock = time.monotonic_ns
ARMS = ("control", "candidate")
SEED = 250618
PIPE = 4096
WAIT = lab.WATCHDOG
ARGS = ["ask", "Where is Grey?", "--provider", "session", "--read", lab.FILE]
SCHEMA = "bolt.cancel-pipe/1"
SCOPE = [dict(path=lab.FILE, bytes=len(lab.BODY), editable=False, create=False)]
COUNTERS = ("decisions", "checks", "edits", "guest_attempts", "codex_invocations", "chatgpt_requests",
            "api_key_calls", "local_requests", "mcp_requests", "invalid_actions")


def compact(data, *, sorted_keys=False):
    return json.dumps(data, separators=(",", ":"), sort_keys=sorted_keys, allow_nan=False).encode("ascii")


def encode(data):
    return compact(data, sorted_keys=True) + b"\n"


def base():
    content = digest("bolt.file/1", lab.BODY)
    revision = digest("bolt.working/1", lab.FILE.encode(), b"file", (0o600).to_bytes(4, "big"), content.encode())
    record = dict(present=True, path=lab.FILE, bytes=len(lab.BODY), mode=0o600, content=content, revision=revision)
    return digest("bolt.project/1", compact([[record, False]]))


def prefix(task):
    # Reconstruct the exact first 4096 bytes independently of the reader.
    file = dict(path=lab.FILE, span="s1", bytes=len(lab.BODY), offset=0, text=lab.BODY[:PIPE].decode())
    page = dict(bytes=len(lab.BODY), part=0, more=True, files=[file])
    return compact(dict(schema="bolt.event/1", event="observation", op="inspect",
                        task=task, seq=3, base="r0", result=page))[:PIPE]


def configuration():
    return dict(schema=SCHEMA, warmups=1, seed=SEED, case="interrupt-pages",
                signal="SIGINT", clock="monotonic_ns", exit_event="pidfd/POLLIN", watchdog_s=WAIT,
                pipe_bytes=PIPE, arguments=ARGS, input=[lab.READ, lab.FINISH],
                source=sha256(lab.BODY).hexdigest(), base=base(), scope=SCOPE,
                drivers=dict(study=lab.sha(Path(__file__)), fixture=lab.sha(Path(lab.__file__))))


def schedule(pairs):
    require(type(pairs) is int and 2 <= pairs <= 500 and not pairs % 2, "Use 2 to 500 even pairs")
    order = sorted(range(1, pairs + 1), key=lambda i: sha256(f"{SEED}/{i}".encode()).digest())
    reverse = set(order[:pairs // 2])
    for pair in range(pairs + 1):
        for pos, arm in enumerate(ARMS[::-1] if pair in reverse else ARMS):
            yield dict(pair=pair, position=pos, arm=arm)


def pick(data, keys):
    return {k: data[k] for k in keys.split()}


def observe(binary, home, record):
    project, state = home / "project", home / "state"
    project.mkdir()
    path = project / lab.FILE
    path.write_bytes(lab.BODY)
    path.chmod(0o600)
    before = path.stat()
    command = [binary, "--state", state, "--json"]
    options = dict(cwd=project, env=dict(HOME=str(home), TMPDIR=str(home), PATH="", LANG="C", NO_COLOR="1"))
    record["stage"] = "launch"
    with tempfile.TemporaryFile() as err, subprocess.Popen(
            [*command, *ARGS], **options, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=err, bufsize=0, pipesize=PIPE) as proc:
        fd = None
        try:
            fd = os.pidfd_open(proc.pid)
            watcher = select.poll()
            watcher.register(fd, select.POLLIN)
            stream = lab.Reader(proc.stdout)
            record["capacity"] = fcntl.fcntl(proc.stdout, fcntl.F_GETPIPE_SZ)
            require(record["capacity"] == PIPE, "Expected a single-page pipe")
            deadline = time.monotonic() + WAIT
            plan = stream.next("plan", deadline)
            prompt = stream.next("decision_required", deadline)
            require(not stream.buf, "Unexpected extra output")
            task = plan["task"]
            record["plan"] = pick(plan, "task base checker selection host_apply")
            record["prompt"] = pick(prompt, "turn revision")
            record["stage"] = "pages"
            lab.send(proc, lab.READ, lab.FINISH)
            require(select.select([proc.stdout], [], [], WAIT)[0], "Missing page")
            size = array.array("i", [0])
            fcntl.ioctl(proc.stdout, termios.FIONREAD, size, True)
            record["pending"] = size[0]
            require(size[0] == PIPE and not watcher.poll(0), "Reader was not stalled")
            # Neither pipe is touched during the measured interval. wait() only reaps afterward.
            record["stage"] = "signal"
            sent = clock()
            signal.pidfd_send_signal(fd, signal.SIGINT)
            ready = watcher.poll(WAIT * 1000)
            observed = clock()
            record.update(sent_ns=sent, observed_ns=observed)
            require(len(ready) == 1 and ready[0][0] == fd and ready[0][1] & select.POLLIN,
                    "Kernel did not report exit within the watchdog")
            record["exit"] = proc.wait(timeout=WAIT)
            record["stderr"] = err.tell()
            tail = proc.stdout.read(PIPE + 1)
            record.update(tail_bytes=len(tail), tail_sha256=sha256(tail).hexdigest(), terminal=b'\n' in tail)
        finally:
            if fd is not None:
                os.close(fd)
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=WAIT)
    record["stage"] = "review"
    journal, = state.glob("*.bolt")
    require(journal.stem == task, "Unexpected task")
    record["journal"] = lab.sha(journal)
    review = lab.replay(command, task, "review", 130, options)
    receipt = review["receipt"]
    record["review"] = pick(review, "task status exit")
    record["receipt"] = pick(receipt, "schema task history provider intent base checker scope status exit "
                                      "host_changes candidate unresolved_effects answer references")
    record["receipt"]["reasons"] = [p["status"] for p in receipt["reasons"]]
    usage = receipt["usage"]
    record["receipt"]["usage"] = {k: usage.get(k, 0) if k in ("mcp_requests", "local_requests") else usage[k]
                                  for k in COUNTERS}
    record["stage"] = "recover"
    record["recovery"] = lab.replay(command, task, "recover", 0, options)["result"]
    record["journal_after"] = lab.sha(journal)
    require(list(state.glob("*.bolt")) == [journal], "Unexpected task on recovery")
    after = path.stat()
    record["intact"] = (list(project.iterdir()) == [path] and os.path.samestat(before, after)
                        and before.st_mode == after.st_mode and before.st_mtime_ns == after.st_mtime_ns
                        and path.read_bytes() == lab.BODY)
    del record["stage"]


def checked(row, expected, seen, checkers):
    task = row["plan"]["task"]
    arm = expected["arm"]
    require(re.fullmatch("[0-9a-f]{32}", task) and task not in seen, "Missing or repeated task")
    seen.add(task)
    checker = checkers.setdefault(arm, row["plan"]["checker"])
    require(re.fullmatch("[0-9a-f]{64}", checker), "Invalid checker")
    start, stop, code = (row[k] for k in ("sent_ns", "observed_ns", "exit"))
    require(type(start) is type(stop) is type(code) is int and 0 < start < stop <= start + WAIT * 10**9
            and -64 <= code <= 255, "Invalid exit or watchdog interval")
    problems = row["receipt"]["reasons"]
    require(isinstance(problems, list) and "cancelled" in problems and len(set(problems)) == len(problems)
            and set(problems) <= {"partial", "cancelled"}, "Unexpected receipt reasons")
    revision = base()
    common = dict(task=task, status="cancelled", exit=130)
    receipt = dict(**common, schema="bolt.receipt/1", history="journal", provider="session", intent="ask",
                   checker=checker, base=revision, scope=SCOPE, host_changes=False, candidate=None,
                   unresolved_effects=[], answer="", references=[], reasons=problems,
                   usage={k: int(k == "decisions") for k in COUNTERS})
    events = [dict(kind=k, sequence=i, revision=revision)
              for i, k in enumerate(("start", "prepared", "delivery"), 1)]
    recovery = dict(schema="bolt.recovery/1", task=task, state="complete", recorded="cancelled", watermark=3,
                    through=3, more=False, revision=revision, events=events, pending=None, launcher=None,
                    grants_restored=0, effects_replayed=0, current=False)
    require(re.fullmatch("[0-9a-f]{64}", row["journal"]), "Missing journal")
    target = dict(**expected, sent_ns=start, observed_ns=stop, exit=code,
                  capacity=PIPE, pending=PIPE, stderr=0, terminal=False, tail_bytes=PIPE, tail_sha256=sha256(prefix(task)).hexdigest(),
                  plan=dict(task=task, base=revision, checker=checker, selection=SCOPE, host_apply=False),
                  prompt=dict(turn=1, revision=revision), review=common, receipt=receipt, recovery=recovery,
                  journal=row["journal"], journal_after=row["journal"], intact=True)
    require(encode(row) == encode(target), f"Changed scope, interruption or recovery in {expected}")
    return stop - start


def summarize(rows):
    def arm_report(key):
        group = [r[key] for r in rows]
        return dict(wait_ns=distribution(t for t, _ in group),
                    exits=dict(Counter(str(c) for _, c in group)),
                    wrong_exits=sum(c != 130 for _, c in group))
    deltas = [r["candidate"][0] - r["control"][0] for r in rows]
    return dict(control=arm_report("control"), candidate=arm_report("candidate"),
                candidate_minus_control_ns=distribution(deltas),
                earlier_candidate=sum(d < 0 for d in deltas))


def identities(paths):
    return {k: dict(bytes=p.stat().st_size, sha256=lab.sha(p)) for k, p in paths.items()}


def audit(path, pins=None):
    series = sha256()
    with path.open("rb") as stream:
        def get(include=True):
            raw = stream.readline(lab.CAP + 1)
            require(0 < len(raw) <= lab.CAP and raw.endswith(b"\n"), "Incomplete or oversized record")
            obj = json.loads(raw)
            require(type(obj) is dict and encode(obj) == raw, "Malformed row")
            if include:
                series.update(raw)
            return obj

        head = get()
        require(set(head) == {"configuration", "binaries", "host", "start", "pairs"}
                and encode(head["configuration"]) == encode(configuration()), "Different driver or fixture")
        h = head["host"]
        require(h["os"] == "Linux" and h["machine"] and h["kernel"] and h["cpu"]
                and h["affinity"] and sorted(set(h["affinity"])) == h["affinity"], "Unexpected host")
        binaries = head["binaries"]
        require(set(binaries) == set(ARMS) and all(set(b) == {"bytes", "sha256"}
                and type(b["bytes"]) is int and b["bytes"] > 0 and re.fullmatch("[a-f0-9]{64}", b["sha256"])
                for b in binaries.values()) and binaries["control"]["sha256"] != binaries["candidate"]["sha256"],
                "Missing, malformed or identical binary identities")
        if pins:
            require(identities(pins) == binaries, "Unexpected local binaries")
        seen, checkers, last = set(), {}, 0
        groups = {}
        for expected in schedule(head["pairs"]):
            row = get()
            require("failure" not in row, f"Incomplete trial {expected}")
            ns = checked(row, expected, seen, checkers)
            require(row["sent_ns"] > last, "Overlapping trials")
            last = row["observed_ns"]
            groups.setdefault(expected["pair"], {})[expected["arm"]] = (ns, row["exit"])
        result = dict(warmup=summarize([groups.pop(0)]), measured=summarize(list(groups.values())))
        end = get(False)
        require(set(end) == {"end", "host", "binaries", "records_sha256"}
                and end["records_sha256"] == series.hexdigest() and end["host"] == h
                and end["binaries"] == binaries and end["end"]["time_ns"] > head["start"]["time_ns"]
                and end["end"]["memory_limit"] == head["start"]["memory_limit"] and not stream.read(1),
                "Changed host, binaries or records")
    return dict(**result, host=h, binaries=binaries, checkers=checkers, pairs=head["pairs"],
                records_sha256=series.hexdigest())


def record(path, pairs, paths):
    require(sys.platform == "linux" and "BOLT_MANAGED_POLICY" not in os.environ, "Requires unmanaged Linux")
    require(hasattr(os, "pidfd_open") and hasattr(signal, "pidfd_send_signal"), "pidfd support required")
    tools = identities(paths)
    require(tools["candidate"]["sha256"] != tools["control"]["sha256"], "Identical executables")
    order = list(schedule(pairs))
    series = sha256()
    seen, checkers = set(), {}
    with path.open("xb") as stream:
        def write(obj):
            raw = encode(obj)
            require(len(raw) <= lab.CAP and stream.write(raw) == len(raw), "Invalid write")
            stream.flush()
            series.update(raw)

        write(dict(configuration=configuration(), binaries=tools, host=host(), start=environment(), pairs=pairs))
        for expected in order:
            row = expected.copy()
            try:
                with tempfile.TemporaryDirectory(prefix="bh-slow-client-") as tmp:
                    observe(paths[row["arm"]], Path(tmp), row)
                checked(row, expected, seen, checkers)
            except Exception as exc:
                # A failed condition ends the run. Preserve every attempted trial.
                row["failure"] = type(exc).__name__
                write(row)
                raise
            write(row)
        write(dict(end=environment(), host=host(), binaries=identities(paths), records_sha256=series.hexdigest()))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--control", type=Path)
    ap.add_argument("--candidate", type=Path)
    ap.add_argument("--pairs", type=int, default=100)
    action = ap.add_mutually_exclusive_group(required=True)
    action.add_argument("--out", type=Path)
    action.add_argument("--audit", type=Path)
    args = ap.parse_args()
    if bool(args.control) != bool(args.candidate) or (args.out and not args.control):
        ap.error("Supply --control and --candidate for recording or optional audit pins")
    paths = {k: getattr(args, k).resolve(strict=True) for k in ARMS} if args.control else {}
    if args.out:
        os.umask(0o077)
        record(args.out, args.pairs, paths)
    result = audit(args.out or args.audit, paths)
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    # Known wrong exits on the old controller remain part of the comparison.
    if any(result[part]["candidate"]["wrong_exits"] for part in ("warmup", "measured")):
        raise SystemExit("Candidate failed to signal cancellation")


if __name__ == "__main__":
    main()
