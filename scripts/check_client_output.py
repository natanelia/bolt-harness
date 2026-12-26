#!/usr/bin/env python3
"""Check loss of an attached JSON output reader before and after receipt commit."""
import argparse
import array
import fcntl
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
import termios
import time

FILE = "label.ts"
BODY = b'export const label = "Grey";\n' + b"// keep\n" * 12288
ANSWER = "The label is Grey."
READ = {"op": "inspect", "files": [FILE]}
FINISH = {"op": "finish", "refs": ["s1"], "answer": ANSWER}
CASES = {  # expected CLI exit, saved task status, completed decisions
    "delivered": (0, "answered", 2),
    "closed-final": (5, "answered", 2),
    "closed-pages": (5, "partial", 1),
    "paused-pages": (5, "partial", 1),
    "interrupt-input": (130, "cancelled", 0),
    "interrupt-pages": (130, "cancelled", 1),
}
CODE = {"answered": 0, "partial": 5, "cancelled": 130}
CAP = 512 * 1024
WATCHDOG = 5


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class Reader:
    def __init__(self, pipe):
        self.pipe = pipe
        self.buf = b""
        self.rows = []

    def next(self, expected, deadline):
        while b"\n" not in self.buf:
            left = deadline - time.monotonic()
            require(left > 0 and select.select([self.pipe], [], [], left)[0], "Output deadline reached")
            chunk = os.read(self.pipe.fileno(), 16384)
            require(chunk and len(self.buf) + len(chunk) <= CAP, "Missing or oversized frame")
            self.buf += chunk
        line, _, self.buf = self.buf.partition(b"\n")
        row = json.loads(line)
        require(row["schema"] == "bolt.event/1" and row["event"] == expected
                and row["seq"] == len(self.rows)+1
                and (not self.rows or row["task"] == self.rows[0]["task"]), "Unexpected event order")
        self.rows.append(row)
        return row

    def read_all_pages(self, deadline):
        output = bytearray()
        for part in range(8):
            frame = self.next("observation", deadline)
            page = frame["result"]
            entry, = page["files"]
            require(frame["op"] == "inspect" and frame["base"] == "r0" and page["part"] == part
                    and page["bytes"] == len(BODY) and entry["path"] == FILE and entry["span"] == "s1"
                    and entry["offset"] == len(output) and entry["bytes"] == len(BODY), "Page order changed")
            output.extend(entry["text"].encode())
            if not page["more"]:
                break
        require(output == BODY and not page["more"], "Incomplete source")
        self.next("decision_required", deadline)
        require(not self.buf, "Unexpected output before final action")


def replay(command, task, phase, code, options):
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        proc = subprocess.run([*command, phase, task], **options, timeout=WATCHDOG,
                              stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        require(proc.returncode == code and not err.tell() and 0 < out.tell() <= CAP,
                "Unexpected " + phase + " exit or output")
        out.seek(0)
        rows = [json.loads(line) for line in out]
    require(rows and all(row["schema"] == "bolt.event/1" and row["task"] == task and row["seq"] == i
                         and (row["event"] == "terminal") == (i == len(rows))
                         for i, row in enumerate(rows, 1)) and rows[-1]["exit"] == code,
            "Missing or reordered replay output")
    return rows[-1]


def verify_receipt(command, task, options, state, status, decisions, plan, live_end):
    journal, = state.glob("*.bolt")
    require(journal.stem == task, "Task journal mismatch")
    frozen = sha(journal)
    reviewed = replay(command, task, "review", CODE[status], options)
    receipt = reviewed["receipt"]
    recovered = replay(command, task, "recover", 0, options)["result"]
    require(sha(journal) == frozen and list(state.glob("*.bolt")) == [journal], "Review changed history")
    require(receipt["schema"] == "bolt.receipt/1" and receipt["task"] == task
            and receipt["base"] == plan["base"] and receipt["provider"] == "session"
            and receipt["status"] == reviewed["status"] == status and receipt["exit"] == CODE[status]
            and not receipt["host_changes"] and not receipt["candidate"] and not receipt["unresolved_effects"],
            "Incorrect saved result")
    usage = receipt["usage"]
    require(usage["decisions"] == decisions and all(not usage.get(k, 0) for k in (
        "guest_attempts", "checks", "edits", "api_key_calls", "codex_invocations", "chatgpt_requests",
        "local_requests", "mcp_requests", "invalid_actions")), "Unexpected follow-up work")
    if status == "answered":
        ref, = receipt["references"]
        require(receipt["answer"] == ANSWER and ref["revision"] == receipt["base"]
                and ref["path"] == FILE and ref["from"] == 0 and ref["to"] == len(BODY)
                and ref["line"] == 1, "Lost answer or citation")
    else:
        require(not receipt["answer"] and not receipt["references"]
                and any(p["status"] == status for p in receipt["reasons"]), "Accepted a partial read")
    if live_end:
        require(live_end["receipt"] == receipt and live_end["status"] == status
                and live_end["exit"] == receipt["exit"], "Replayed receipt differs from delivery")
    require(recovered["schema"] == "bolt.recovery/1" and recovered["task"] == task
            and recovered["state"] == "complete" and recovered["recorded"] == status
            and not recovered["current"] and not recovered["pending"] and not recovered["launcher"]
            and recovered["effects_replayed"] == recovered["grants_restored"] == 0
            and not recovered["more"] and [e["kind"] for e in recovered["events"]] == [
                "start", "prepared", "delivery"], "Recovery changed disposition or restored authority")
    return dict(recorded=status, decisions=decisions, intact=True, refs=len(receipt["references"]),
                reasons=[r["status"] for r in receipt["reasons"]])


def send(proc, *actions):
    wire = b"".join(json.dumps(a).encode() + b"\n" for a in actions)
    require(len(wire) < select.PIPE_BUF and os.write(proc.stdin.fileno(), wire) == len(wire), "Short write")


def run(binary, root, case):
    expected, status, decisions = CASES[case]
    project, state = root / "project", root / "state"
    project.mkdir()
    source = project / FILE
    source.write_bytes(BODY)
    source.chmod(0o600)
    before = source.stat()
    command = [binary, "--state", state, "--json"]
    options = dict(cwd=project, env=dict(HOME=str(root), TMPDIR=str(root), PATH="", LANG="C", NO_COLOR="1"))
    args = [*command, "ask", "Where is Grey?", "--provider", "session", "--read", FILE]
    live_end, pending = None, 0
    with tempfile.TemporaryFile() as err, subprocess.Popen(
        args, **options, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=err, bufsize=0, pipesize=4096
    ) as proc:
        try:
            stream = Reader(proc.stdout)
            capacity = fcntl.fcntl(proc.stdout, fcntl.F_GETPIPE_SZ)
            require(0 < capacity < 40 * 1024, "Pipe must be smaller than one Bolt page")
            deadline = time.monotonic() + WATCHDOG
            plan = stream.next("plan", deadline)
            stream.next("decision_required", deadline)
            require(not stream.buf, "Unexpected output after initial prompt")
            if case in ("delivered", "closed-final"):
                send(proc, READ)
                stream.read_all_pages(deadline)
                if case == "closed-final":
                    proc.stdout.close()
                start = time.monotonic_ns()
                send(proc, FINISH)
                if case == "delivered":
                    live_end = stream.next("terminal", deadline)
            elif case == "interrupt-input":
                start = time.monotonic_ns()
                proc.send_signal(signal.SIGINT)
                live_end = stream.next("terminal", deadline)
            else:
                if case == "closed-pages":
                    proc.stdout.close()
                start = time.monotonic_ns()
                # A prequeued command is intentional. A failed grouped read must never release it.
                send(proc, READ, FINISH)
                if case != "closed-pages":
                    # FIONREAD observes the writer without freeing a single byte.
                    require(select.select([proc.stdout], [], [], WATCHDOG)[0], "No page arrived")
                    count = array.array("i", [0])
                    fcntl.ioctl(proc.stdout, termios.FIONREAD, count, True)
                    pending = count[0]
                    require(0 < pending <= capacity and proc.poll() is None, "No stalled page")
                    if case == "interrupt-pages":
                        start = time.monotonic_ns()
                        proc.send_signal(signal.SIGINT)
            # Never close stdin to wake the controller. Never drain stalled stdout before exit.
            actual = proc.wait(timeout=WATCHDOG)
            elapsed = time.monotonic_ns() - start
            require(not err.tell(), "Unexpected stderr")
            if not proc.stdout.closed:
                tail = stream.buf + proc.stdout.read(capacity + 1)
                if pending:
                    require(pending <= len(tail) <= capacity and b"\n" not in tail
                            and b'"event":"observation"' in tail, "A stalled read released another event")
                else:
                    require(not tail, "Unexpected data after terminal")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=WATCHDOG)
    result = verify_receipt(command, plan["task"], options, state, status, decisions, plan, live_end)
    after = source.stat()
    require(list(project.iterdir()) == [source] and source.read_bytes() == BODY
            and (before.st_dev, before.st_ino, before.st_mode, before.st_mtime_ns)
            == (after.st_dev, after.st_ino, after.st_mode, after.st_mtime_ns), "Working file changed")
    return dict(case=case, expected_exit=expected, actual_exit=actual, client_terminal=live_end is not None,
                pending_bytes=pending, pipe_bytes=capacity, wait_ns=elapsed, **result)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("binary", type=Path)
    ap.add_argument("--case", choices=CASES, action="append")
    args = ap.parse_args()
    require(sys.platform == "linux", "Use Linux")
    require("BOLT_MANAGED_POLICY" not in os.environ, "Managed session unsupported")
    binary = args.binary.resolve(strict=True)
    origin = sha(binary)
    print(json.dumps(dict(schema="bolt.client-output/1", binary=origin, driver=sha(Path(__file__)),
                          source=hashlib.sha256(BODY).hexdigest(), bytes=len(BODY))), flush=True)
    ok = True
    for case in args.case or CASES:
        with tempfile.TemporaryDirectory(prefix="bolt-output-") as tmp:
            row = run(binary, Path(tmp), case)
        print(json.dumps(row, sort_keys=True), flush=True)
        ok &= row["expected_exit"] == row["actual_exit"]
    require(sha(binary) == origin, "Binary changed")
    require(ok, "Process exit differs from the delivery and cancellation contract")


if __name__ == "__main__":
    main()
