#!/usr/bin/env python3
"""Linux PTY contention with the real chat editor and a local scripted peer."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import secrets
import select
import sys
import tempfile
import termios
import threading
from time import monotonic_ns as clock, sleep
from types import SimpleNamespace

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import bench_peer as lab
from bench_churn import ambient, child_snapshot
from check_churn import COUNTERS, processes
from check_chat import PROMPT, receive, terminal
from check_chat_flow import EMPTY, GOAL, RESTORED, QUIET_NS, check_output
from check_evidence import digest
from compare import distribution, require
from check_streams import rss
from repeated_flood import encode


SCHEMA = "bolt.chat-flood/2"
MIB = 1024 * 1024
# The Linux PTY line discipline can insert its own echo within a larger
# write. Keep small frames and still reject every split or displaced byte.
# scripts/probe_pty_echo.py reproduces the issue without the product.
BLOCK = 2 * 1024
SETTLE_NS = 1_000_000
PER_MIB = MIB // BLOCK
HEADER = b"\x1b7\x1b[1;1H"
TRAILER = b"\x1b8"
# Repaint one line, never scroll the screen or overwrite the lower composer.
PAYLOAD = (b"." * 63 + b"\r") * (BLOCK // 64)
PAD = PAYLOAD[:BLOCK - len(HEADER) - 9 - len(TRAILER)]
PROFILE = {"full": (100, 500), "smoke": (2, 32)}
ASK = b"Find shade"
ANSWER = b"The color is Grey."
KEY = b"\x1b[0mz\x1b[K"
PAUSE_LIMIT = 500_000_000


def frame(index):
    return HEADER + f"{index:08d}".encode() + b"\r" + PAD + TRAILER


class Pressure:
    """One contiguous, numbered write per redraw to the chat's actual slave."""

    def __init__(self, pid, frames):
        self.fd = os.open(f"/proc/{pid}/fd/1", os.O_WRONLY | os.O_NOCTTY | os.O_CLOEXEC)
        self.frames = frames
        self.cancel = threading.Event()
        self.park = threading.Event()
        self.parked = threading.Event()
        self.go = threading.Event()
        self.written = self.attempt = self.unblocked = 0
        self.thread = threading.Thread(target=self.produce, daemon=True)
        self.thread.start()

    def produce(self):
        try:
            for i in range(1, self.frames + 1):
                if self.cancel.is_set():
                    return
                if self.park.is_set() and not self.parked.is_set():
                    self.parked.set()
                    if not self.go.wait(5) or self.cancel.is_set():
                        return
                    self.attempt = clock()
                if os.write(self.fd, frame(i)) != BLOCK:
                    return
                if self.attempt and not self.unblocked:
                    self.unblocked = clock()
                self.written = i
        except OSError:
            return
        finally:
            os.close(self.fd)

    def close(self, master):
        self.cancel.set()
        self.go.set()
        if self.thread.is_alive():
            os.write(master, b"\x11")
            until = clock() + 2_000_000_000
            while self.thread.is_alive() and clock() < until:
                if select.select([master], [], [], .005)[0]:
                    os.read(master, 65536)
        self.thread.join(.1)
        require(not self.thread.is_alive(), "Stalled pressure writer")


class Frames:
    """Check flood bytes online. Only bounded ordinary terminal text survives."""

    def __init__(self):
        self.pending = bytearray()
        self.text = bytearray()
        self.total = 0
        self.received = 0
        self.marks = []
        self.last_boundary = 0

    def feed(self, data, at):
        self.received += len(data)
        self.pending.extend(data)
        while self.pending:
            i = self.pending.find(HEADER[:2])
            if i < 0:
                i = len(self.pending) - int(self.pending.endswith(b"\x1b"))
                self.text.extend(self.pending[:i])
                del self.pending[:i]
                break
            if i:
                self.text.extend(self.pending[:i])
                del self.pending[:i]
            if len(self.pending) < BLOCK:
                break
            require(self.pending[:BLOCK] == frame(self.total + 1), "Corrupt or interleaved terminal redraw")
            # A pressure frame inserted halfway through a UTF-8 character
            # or an escape would not preserve the visible command line.
            if len(self.text) != self.last_boundary:
                tail = self.text[self.last_boundary:]
                tail.decode("utf-8")
                require(not re.search(rb"\x1b(?:\[[0-9;?]*)?\Z", tail), "Split terminal instruction")
                self.last_boundary = len(self.text)
            del self.pending[:BLOCK]
            self.total += 1
            if self.total % PER_MIB == 0:
                self.marks.append(at)
        require(len(self.text) <= 128 * 1024, "Unexpected chat volume")


def worker():
    """One fully observed answer followed by an unanswered, cancellable task."""
    sys.path.insert(0, str(lab.PEER.parent))
    import peer

    handle = peer.handle

    class Timed:
        def __init__(self, conn):
            self.conn = conn

        def __getattr__(self, key):
            return getattr(self.conn, key)

        def sendall(self, data):
            # Timestamp before the only frame containing the actual answer.
            # Both ends use the same Linux monotonic clock.
            stamp = clock() if len(data) > 64 and ANSWER in data else None
            self.conn.sendall(data)
            if stamp is not None:
                print("answer", stamp, flush=True)

    phase = 0

    def decide(request, check):
        nonlocal phase
        state = json.loads(request["prompt"].strip().splitlines()[-1])
        expected = GOAL if phase == 2 else ASK
        require(state["mode"] == "ask" and state["goal"] == expected.decode(), "Unexpected fixture goal")
        if phase == 2:
            require(state["recent"] == [], "Unexpected pending task")
            print("ready", clock(), flush=True)
            try:
                deadline = clock() + 5_000_000_000
                while clock() < deadline:
                    check()
                    sleep(.0005)
            except EOFError:
                phase = 0
                print("gone", clock(), flush=True)
                raise
            raise TimeoutError
        if phase == 0:
            require(state["recent"] == [], "Unexpected starting evidence")
            action = dict(op="inspect", path=lab.PATH, start=1, end=0, query="")
        else:
            observation, = state["recent"]
            view = observation["result"]
            require(view["path"] == lab.PATH and view["text"] == lab.SOURCE and view["editable"] is False
                    and observation["op"] == "inspect" and view["more"] is False, "Changed source")
            action = dict(op="finish", answer=ANSWER.decode(), refs=[view["span"]])
        phase += 1
        return dict(action=action, input_tokens=0, output_tokens=0)

    peer.handle = lambda conn, *args: handle(Timed(conn), *args)
    peer.decide_fixture = decide
    sys.argv.remove("--peer")
    peer.main()


def raw(fd):
    return termios.tcgetattr(fd)[3] & (termios.ECHO | termios.ICANON) == 0


def write(fd, data):
    require(os.write(fd, data) == len(data), "Short PTY input")


class Trial:
    def __init__(self, controller, fd, peer, mib):
        self.master = fd
        self.peer = peer
        self.wire = Frames()
        self.n = mib * PER_MIB
        self.events = {}
        self.start = clock()
        self.writer = Pressure(controller.pid, self.n)

    def now(self):
        return clock() - self.start

    def record(self, name, stamp=None):
        self.events[name] = [self.now() if stamp is None else stamp, self.wire.total]

    def step(self, limit, pulse=False, capacity=65536):
        remaining = (limit - self.now()) / 1e9
        sources = [self.master, self.peer.stdout] if pulse else [self.master]
        require(remaining > 0, "Terminal deadline")
        ready = select.select(sources, [], [], remaining)[0]
        require(ready, "Stalled terminal")
        if pulse and self.peer.stdout in ready:
            return True
        chunk = os.read(self.master, capacity)
        at = self.now()
        require(chunk, "Lost terminal")
        self.wire.feed(chunk, at)
        self.last = at
        return False

    def until(self, count):
        limit = self.now() + 60_000_000_000
        while self.wire.total < count:
            self.step(limit)

    def in_flight(self):
        # Select a key time during a partially received redraw. If the CLI
        # output interrupts it, feed() rejects the malformed terminal stream.
        limit = self.now() + 4_000_000_000
        while not self.wire.pending.startswith(HEADER[:2]):
            # Observe a real partial frame even if the kernel would return
            # several whole frames at once. Normal drains remain 64 KiB.
            self.step(limit, capacity=BLOCK // 2)
        require(self.writer.written < self.n, "Writer finished before probe")

    def message(self, label):
        limit = self.now() + 4_000_000_000
        while not self.step(limit, pulse=True):
            pass
        kind, stamp = self.peer.stdout.readline().split()
        require(kind == label, "Unexpected fixture event")
        self.events[label] = [int(stamp) - self.start, None]

    def expect(self, start, token, name):
        limit = self.now() + 4_000_000_000
        while self.wire.text.find(token, start) < 0:
            self.step(limit)
        self.record(name, self.last)
        return self.wire.text[start:]

    def input(self, name, data):
        self.record(name)
        write(self.master, data)
        return len(self.wire.text)

    def pause(self):
        fd = self.master
        flags, out, _, local, _, _, chars = termios.tcgetattr(fd)
        require(flags & termios.IXON and not flags & termios.IXANY
                and local & termios.ECHO and local & termios.ICANON
                and chars[termios.VSTOP] == b"\x13" and chars[termios.VSTART] == b"\x11",
                "Expected canonical flow control")
        # Start XOFF at a frame boundary. Then attempt the next actual write
        # while output is paused, before sending any cancellation input.
        self.writer.park.set()
        limit = self.now() + 3_000_000_000
        while not self.writer.parked.is_set() or self.wire.total != self.writer.written:
            if not select.select([fd], [], [], .002)[0]:
                require(self.now() < limit, "Did not reach pause boundary")
                continue
            self.step(limit)
        require(not self.wire.pending and self.wire.total < self.n, "No active pressure at pause")
        frozen = self.wire.received
        self.input("xoff", b"\x13!")
        require(not select.select([fd], [], [], SETTLE_NS/1e9)[0], "Unexpected output before redraw")
        self.writer.go.set()
        try:
            require(not select.select([fd], [], [], QUIET_NS/1e9)[0] and self.writer.attempt,
                    "XOFF did not block the next redraw")
            self.input("stop", b"\x15/stop\r")
            self.message("gone")
            require(not select.select([fd], [], [], QUIET_NS/1e9)[0] and self.wire.received == frozen,
                    "Output resumed before XON")
        finally:
            self.input("xon", b"\x11")

    def run(self, child):
        fd = self.master
        self.until(self.n // 8)
        self.in_flight()
        require(raw(fd), "No raw editor under pressure")
        offset = self.input("key", b"z")
        draft = self.expect(offset, b"\r\x1b[4C", "echo")
        require(KEY in draft, "Missing editor glyph")
        offset = self.input("clear", b"\x15")
        require(b"Ask Bolt" in self.expect(offset, EMPTY, "empty"), "Draft not cleared")

        self.until(self.n // 4)
        self.in_flight()
        offset = self.input("submit", ASK + b"\r")
        self.expect(offset, ANSWER, "visible")
        result = self.expect(offset, EMPTY, "returned")
        require(PROMPT in result and b"Answered" in result and raw(fd), "No checked answer")
        self.message("answer")

        self.until(self.n // 2)
        offset = self.input("submit_stop", GOAL + b"\r")
        self.message("ready")
        active = child_snapshot(child)
        self.pause()
        response = self.expect(offset, RESTORED, "restored")
        require(GOAL in response.partition(PROMPT)[2] and b"Cancelled" in response
                and b"0 edits" in response and b"Answered" not in response and raw(fd),
                "Missing cancellation or draft")
        self.in_flight()
        offset = self.input("edit", b"z")
        require(self.expect(offset, b"z", "edited").endswith(b"z"), "Restored draft did not accept edits")
        offset = self.input("discard", b"\x03")
        require(b"Cleared." in self.expect(offset, EMPTY, "cleared") and raw(fd), "Lost editor after stop")
        self.until(self.n)
        self.writer.thread.join(1)
        require(not self.writer.thread.is_alive() and self.writer.written == self.n and not self.wire.pending,
                "Incomplete pressure stream")
        return dict(events=self.events, marks=self.wire.marks, frames=self.writer.written, active=active,
                    blocked=self.writer.attempt - self.start, unblocked=self.writer.unblocked - self.start,
                    chat_bytes=len(self.wire.text), received_bytes=self.wire.received)

if __name__ == "__main__" and "--peer" in sys.argv:
    worker()
    raise SystemExit


# Both clocks are CLOCK_MONOTONIC on the same host. Peer events have no
# master byte position, since they arrive on the independent control pipe.
ORDER = ("key", "echo", "clear", "empty", "submit", "answer", "visible", "returned",
         "submit_stop", "ready", "xoff", "stop", "gone", "xon", "restored", "edit",
         "edited", "discard", "cleared")
REMOTE = {"answer", "ready", "gone"}
INTERVALS = dict(key_to_echo=("key", "echo"), send_to_answer=("answer", "visible"),
                 submit_to_answer=("submit", "visible"), stop_to_disconnect=("stop", "gone"),
                 resume_to_draft=("xon", "restored"), restored_edit=("edit", "edited"),
                 paused=("xoff", "xon"))
TARGETS = dict(key_to_echo=50_000_000, restored_edit=50_000_000, send_to_answer=30_000_000,
               stop_to_disconnect=PAUSE_LIMIT, resume_to_draft=PAUSE_LIMIT)


def sha(value):
    return hashlib.sha256(value).hexdigest()


def controls():
    raw = lab.SOURCE.encode()
    content = digest("bolt.file/1", raw)
    revision = digest("bolt.working/1", lab.PATH.encode(), b"file", (0o600).to_bytes(4, "big"), content.encode())
    manifest = dict(present=True, path=lab.PATH, bytes=len(raw), mode=0o600, content=content, revision=revision)
    base = digest("bolt.project/1", json.dumps([[manifest, False]], separators=(",", ":")).encode())
    return dict(tty=[24, 90], block=BLOCK, settle_ns=SETTLE_NS, quiet_ns=QUIET_NS, p95_below_ns=TARGETS, base=base,
                scope=[dict(path=lab.PATH, editable=False, create=False, bytes=len(raw))],
                model=lab.FIXTURE, first_frame=sha(frame(1)))


def expected(name):
    require(name in ("answered", "cancelled"), "Unknown outcome")
    control = controls()
    answered = name == "answered"
    refs = [{"path": lab.PATH, "revision": control["base"], "line": 1, "from": 0,
             "to": len(lab.SOURCE.encode()), "content": digest("bolt.span/1", lab.SOURCE.encode())}]
    return dict(status=name, exit=0 if answered else 130, requests=2 if answered else 1,
                decisions=2 if answered else 1, edits=0, checks=0, host_changes=False,
                unresolved=0, base=control["base"], answer_sha256=sha(ANSWER if answered else b""),
                references=refs if answered else [])


def receipts(binary, root, env, journals):
    fresh = set((root / "state").glob("*.bolt")) - journals
    require(len(fresh) == 2, "Missing or additional task")
    journals.update(fresh)
    observed = {}
    for path in fresh:
        check_output(path.read_bytes(), env["BOLT_LOCAL_SECRET"])
        events = lab.invoke(binary, root / "project", env, ["explain", path.stem])
        end = events[-1]
        r = end["receipt"]
        usage = r["usage"]
        require(r["task"] == path.stem and r["provider"] == "local" and r["local"]["fixture"] is True
                and r["local"]["model"] == lab.FIXTURE and not r["candidate"]
                and r["scope"] == controls()["scope"] and end["status"] == r["status"]
                and end["exit"] == r["exit"] and all(not usage.get(k) for k in (
                    "api_key_calls", "codex_invocations", "chatgpt_requests", "bedrock_requests", "guest_attempts")),
                "Unexpected provider, authority or result")
        observed[r["status"]] = dict(task=sha(path.stem.encode()), status=r["status"], exit=r["exit"],
                requests=usage["local_requests"], decisions=usage["decisions"], edits=usage["edits"],
                checks=usage["checks"], host_changes=r["host_changes"], unresolved=len(r["unresolved_effects"]),
                base=r["base"], answer_sha256=sha(r["answer"].encode()), references=r["references"])
    return observed


def check_row(row, index, mib, tasks):
    """Reconstruct coverage and intervals from the saved marker positions."""
    fields = {"index", "frames", "chat_bytes", "received_bytes", "blocked", "unblocked",
              "peer_pss_kib", "driver_pss_kib"}
    require(set(row) == fields | {"events", "marks", "active", "idle", "receipts"}
            and all(type(row[k]) is int and row[k] >= 0 for k in fields)
            and row["index"] == index and row["frames"] == mib * PER_MIB
            and row["received_bytes"] == mib * MIB + row["chat_bytes"]
            and 0 < row["chat_bytes"] <= 128 * 1024
            and min(row["peer_pss_kib"], row["driver_pss_kib"]) > 0, "Invalid flood or memory counts")
    marks = row["marks"]
    require(type(marks) is list and len(marks) == mib
            and all(type(t) is int and t > 0 for t in marks)
            and all(a < b for a, b in zip(marks, marks[1:])), "Lost pressure milestones")
    events = row["events"]
    require(set(events) == set(ORDER), "Incomplete event trace")
    previous, progress = 0, 0
    for name in ORDER:
        require(type(events[name]) is list and len(events[name]) == 2, "Invalid event record")
        stamp, position = events[name]
        require(type(stamp) is int and 0 < stamp < marks[-1] and previous <= stamp,
                "Invalid event chronology")
        previous = stamp
        if name in REMOTE:
            require(position is None, "Unknown remote byte position")
            continue
        require(type(position) is int and progress <= position < row["frames"], "Reversed or late output")
        chunk = position // PER_MIB
        require(chunk and marks[chunk - 1] <= stamp <= marks[chunk], "Event outside pressure window")
        progress = position

    def at(name):
        return events[name][0]

    def count(name):
        return events[name][1]

    require(count("key") >= row["frames"] // 8 and count("submit") >= row["frames"] // 4
            and count("submit_stop") >= row["frames"] // 2
            and all(count(a) < count(b) for a, b in (("key", "echo"), ("submit", "visible"), ("edit", "edited")))
            and count("xoff") == count("stop") == count("xon") < count("restored")
            and at("xoff") + SETTLE_NS <= row["blocked"] < at("stop") < at("gone") < at("xon")
            <= row["unblocked"] <= marks[-1] and at("stop") - at("xoff") >= QUIET_NS + SETTLE_NS
            and at("xon") - at("gone") >= QUIET_NS, "No overlap, blocked write or paused cancellation")
    for key in ("active", "idle"):
        require(set(row[key]) == set(COUNTERS), "Unexpected process counter")
        processes([row[key]], 1)
    require(set(row["receipts"]) == {"answered", "cancelled"}, "Missing terminal state")
    for name, proof in row["receipts"].items():
        task = proof.get("task")
        require(type(task) is str and re.fullmatch("[0-9a-f]{64}", task) and task not in tasks
                and encode(proof) == encode(dict(expected(name), task=task)), "Duplicate or incorrect evidence")
        tasks.add(task)

    metrics = {name: at(end) - at(start) for name, (start, end) in INTERVALS.items()}
    require(min(metrics.values()) > 0, "Missing measured interval")
    # Account for the deliberate flow-control pause only in the crossing
    # interval. A delayed producer or slow reader is otherwise charged.
    metrics["slowest_mib"] = max(b - a - max(0, min(b, at("xon")) - max(a, at("xoff")))
                                 for a, b in zip([0] + marks, marks))
    metrics["flood"] = marks[-1]
    metrics["blocked_write"] = row["unblocked"] - row["blocked"]
    return metrics


def summary(rows, cycles):
    warm, *measured = rows
    require(len(measured) == cycles, "Incomplete trial count")
    dist = {}
    for key in warm[1]:
        samples = [item[key] for _, item in measured]
        dist[key] = dict(**distribution(samples), maximum=max(samples))
    stats = [row for row, _ in measured]
    last = stats[-1]
    growth = {k: last["idle"][k] - warm[0]["idle"][k] for k in ("Pss", "Pss_Anon", "Rss", "fds", "threads")}
    misses = [name for name, target in TARGETS.items() if dist[name]["p95"] >= target]
    if dist["slowest_mib"]["maximum"] >= PAUSE_LIMIT:
        misses.append("pressure_stall")
    if growth["Pss"] >= 2048:
        misses.append("retained_pss")
    if growth["fds"] > 0:
        misses.append("retained_descriptors")
    if max(row["active"]["Pss"] for row in stats) > 32768:
        misses.append("active_pss")
    if max(row["idle"]["Pss"] for row in stats) > 8192:
        misses.append("idle_pss")
    overlap = {label: min(row["events"][end][1] - row["events"][begin][1] for row in stats)
               for label, begin, end in (("key", "key", "echo"), ("answer", "submit", "visible"),
                                         ("edit", "edit", "edited"))}
    return dict(samples=cycles, intervals_ns=dist, flags=misses, retained_delta=growth,
                minimum_interleaved_frames=overlap,
                active_pss_kib=distribution(row["active"]["Pss"] for row in stats),
                max_hwm_kib=max(row["idle"]["approx_hwm_kib"] for row in stats),
                max_peer_pss_kib=max(row["peer_pss_kib"] for row in stats),
                max_driver_pss_kib=max(row["driver_pss_kib"] for row in stats))


def drivers():
    names = ("bench_peer.py", "bench_churn.py", "bench_residency.py", "check_churn.py",
             "check_chat.py", "check_chat_flow.py", "check_evidence.py", "check_streams.py",
             "repeated_flood.py", "compare.py", "measure_cli.py")
    return {p.name: lab.sha(p) for p in (HERE, lab.PEER, *(HERE.with_name(n) for n in names))}


def machine():
    data = ambient()
    for key in ("io", "pressure"):
        data.pop(key, None)
    return data


def check_ambient(snapshot):
    keys = {"cpu", "memory_events", "memory_limit", "load", "time_ns",
            "memory.current", "memory.peak", "memory.swap.current", "memory.pressure"}
    require(set(snapshot) == keys and type(snapshot["time_ns"]) is int and snapshot["time_ns"] > 0
            and len(snapshot["load"]) == 3
            and all(type(v) in (int, float) and v >= 0 for v in snapshot["load"])
            and all(snapshot[k] is None or isinstance(snapshot[k], str) for k in keys - {"load", "time_ns"}),
            "Missing machine counters")


def observe(binary, root, env, child, fd, peer, mib, index, journals):
    sample = Trial(child, fd, peer, mib)
    try:
        row = sample.run(child)
        check_output(bytes(sample.wire.text), env["BOLT_LOCAL_SECRET"])
        require(TRAILER not in sample.wire.text, "Unexpected cursor restore")
    finally:
        sample.writer.close(fd)
    require(peer.poll() is None and not select.select([fd, peer.stdout], [], [], QUIET_NS/1e9)[0],
            "Unexpected activity after flood")
    row.update(index=index, idle=child_snapshot(child), peer_pss_kib=rss(peer.pid),
               driver_pss_kib=rss(os.getpid()), receipts=receipts(binary, root, env, journals))
    project = root / "project"
    require(list(project.iterdir()) == [project / lab.PATH] and (project / lab.PATH).read_text() == lab.SOURCE,
            "Source changed")
    return row


def failure(error):
    # Preserve the failed measurement site without terminal, peer or path data.
    trace, line = error.__traceback__, None
    while trace is not None:
        if trace.tb_frame.f_code.co_filename == __file__:
            line = trace.tb_lineno
        trace = trace.tb_next
    return dict(kind=type(error).__name__, line=line)


def capture(binary, profile, stream):
    cycles, mib = PROFILE[profile]
    chain = hashlib.sha256()
    identity = dict(binary=lab.sha(binary), drivers=drivers())

    def emit(row):
        data = encode(row)
        stream.write(data)
        stream.flush()
        chain.update(data)

    results, tasks, journals = [], set(), set()
    index = None
    try:
        with tempfile.TemporaryDirectory(prefix="bolt-pty-") as scratch:
            root = Path(scratch)
            project = root / "project"
            project.mkdir()
            source = project / lab.PATH
            source.write_text(lab.SOURCE)
            source.chmod(0o600)
            key = secrets.token_hex(32)
            env = dict(HOME=scratch, PATH="", BOLT_LOCAL_SECRET=key)
            settings = SimpleNamespace(python=Path(sys.executable), fixture=True, threads=1,
                                       batch_tokens=512, sha256=lab.FIXTURE)
            with lab.session(settings, root, env, service=("-B", HERE, "--peer")) as (peer, where, _):
                args = ["chat", "--state", root / "state", "--provider", "local", "--local-profile", where,
                        "--read", lab.PATH]
                with terminal(binary, root, args, BOLT_LOCAL_SECRET=key) as (child, fd, launched):
                    greeting = receive(fd, EMPTY)
                    prompt_ns = clock() - launched
                    check_output(greeting, key)
                    require(PROMPT in greeting and raw(fd), "No editable composer")
                    cpu = next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                               if line.startswith("model name"))
                    emit(dict(schema=SCHEMA, **identity, profile=profile, cycles=cycles, mib=mib, warmups=1,
                              host=platform.system(), kernel=platform.release(), machine=platform.machine(), cpu=cpu,
                              affinity=sorted(os.sched_getaffinity(0)), python=platform.python_version(),
                              controls=controls(), first_prompt_ns=prompt_ns, initial=machine()))
                    for index in range(cycles + 1):
                        row = observe(binary, root, env, child, fd, peer, mib, index, journals)
                        metrics = check_row(row, index, mib, tasks)
                        emit(row)
                        results.append((row, metrics))
                        if index and not index % 10:
                            print(f"Completed {index}/{cycles} measured floods", flush=True)
                    write(fd, b"/exit\r")
        require(identity == dict(binary=lab.sha(binary), drivers=drivers()), "Build or drivers changed")
        result = summary(results, cycles)
        emit(dict(digest=chain.hexdigest(), final=machine(), summary=result))
        return result
    except BaseException as error:
        emit(dict(failed=index, **failure(error), digest=chain.hexdigest(), completed=len(results)))
        raise


def audit(path, binary=None, profile="full"):
    chain = hashlib.sha256()
    cycles, mib = PROFILE[profile]
    with path.open("rb") as source:
        def record(last=False):
            data = source.readline(32769)
            require(0 < len(data) <= 32768 and data.endswith(b"\n"), "Truncated or oversized event")
            row = json.loads(data)
            require(type(row) is dict and encode(row) == data, "Non-canonical or duplicated field")
            if not last:
                chain.update(data)
            return row

        header = record()
        require(set(header) == {"schema", "binary", "drivers", "profile", "cycles", "mib", "warmups",
                                "host", "kernel", "machine", "cpu", "affinity", "python", "controls",
                                "first_prompt_ns", "initial"}
                and header["schema"] == SCHEMA and header["host"] == "Linux"
                and header["profile"] == profile and header["drivers"] == drivers()
                and encode(header["controls"]) == encode(controls())
                and all(type(header[k]) is int and header[k] > 0 for k in ("cycles", "mib", "warmups", "first_prompt_ns"))
                and (header["cycles"], header["mib"], header["warmups"]) == (cycles, mib, 1)
                and all(type(header[k]) is str and header[k] for k in ("cpu", "kernel", "machine", "python"))
                and type(header["affinity"]) is list and header["affinity"]
                and all(type(i) is int and i >= 0 for i in header["affinity"])
                and header["affinity"] == sorted(set(header["affinity"]))
                and re.fullmatch("[0-9a-f]{64}", header["binary"])
                and (not binary or header["binary"] == lab.sha(binary)), "Wrong trial or build")
        check_ambient(header["initial"])
        results, tasks = [], set()
        for index in range(cycles + 1):
            row = record()
            results.append((row, check_row(row, index, mib, tasks)))
        result = summary(results, cycles)
        tail = record(True)
        require(set(tail) == {"digest", "final", "summary"}, "Missing completed run")
        check_ambient(tail["final"])
        require(tail["digest"] == chain.hexdigest()
                and encode(tail["summary"]) == encode(result)
                and tail["final"]["time_ns"] >= header["initial"]["time_ns"] and not source.read(1),
                "Changed summary, missing terminal proof or trailing data")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, help="Trusted Bolt binary. Optional for offline replay.")
    parser.add_argument("--smoke", action="store_true", help="Two 32 MiB trials after one excluded warm-up.")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--out", type=Path, help="New private JSONL file for capture.")
    action.add_argument("--audit", type=Path, help="Recompute a capture without launching Bolt.")
    args = parser.parse_args()
    profile = "smoke" if args.smoke else "full"
    if args.out:
        if not __debug__ or not args.binary or sys.platform != "linux":
            parser.error("Enable assertions and select a trusted Linux --binary for capture.")
        os.umask(0o077)
        with args.out.open("xb") as stream:
            report = capture(args.binary.resolve(strict=True), profile, stream)
    else:
        report = audit(args.audit, args.binary, profile)
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        info = failure(error)
        raise SystemExit(f"Flood measurement incomplete ({info['kind']}, driver line {info['line']}).") from None
