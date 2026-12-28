#!/usr/bin/env python3
"""Cancel a live chat while PTY output is paused and recover the editable prompt."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import secrets
import select
import subprocess
import sys
import tempfile
import termios
import time
from types import SimpleNamespace

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))  # The isolated fixture starts with Python -I.
import bench_peer as lab
from check_chat import PROMPT, receive, terminal
from check_evidence import digest
from compare import distribution, require

SCHEMA = "bolt.chat-flow/1"
PACK = HERE.parents[1] / "examples/addons/source.json"
ADVICE = b"---\nname: advice\ndescription: Local example.\n---\nPrivateAdvice\n"
GOAL = b"Locate label"
EMPTY = b"\r\x1b[3C"
RESTORED = b"\r\x1b[15C"
SELECTION = (b"read       label.ts", b"Skills     advisory", b"Extensions read-only", b"Code Mode  read-only")
FORBIDDEN = (b"PrivateAdvice", b"ExcludedSource", b"\x1b[?1049", b"\x1b[?1047", b"\x1b[?47h",
             b"\x1b[?100", b"\x1b[2J", b"\x1b[3J", b"\x1b]52;")
P95_NS = dict(cooked_echo=50_000_000, stop_to_disconnect=500_000_000,
              resume_to_prompt=500_000_000, raw_edit=50_000_000)
QUIET_NS = 25_000_000
EXPECTED = dict(status="cancelled", exit=130, requests=1, decisions=1, edits=0, checks=0,
                host_changes=False, unresolved=0)


def worker(directory):
    """Accept one authenticated fixture request at a time. Never propose an action."""
    sys.path.insert(0, str(lab.PEER.parent))
    import peer

    def observe(_request, check):
        print("ready", flush=True)
        deadline = time.monotonic() + 5
        try:
            while time.monotonic() < deadline:
                check()
                time.sleep(.001)
        except EOFError:
            print("disconnected", flush=True)
            raise
        raise TimeoutError("No cancellation")

    peer.decide_fixture = observe
    sys.argv[1:] = [directory, "--memory-mib", "128", "--fixture"]
    peer.main()


def event(peer, wanted):
    require(select.select([peer.stdout], [], [], 3)[0] and peer.stdout.readline().strip() == wanted,
            f"Missing local fixture event {wanted}")


def check_output(data, key):
    require(not any(s in data for s in (*FORBIDDEN, key.encode())),
            "Sensitive content or terminal control affecting scrollback or selection")


def check_times(sample):
    require(set(sample) == {*P95_NS, "before_stop", "after_disconnect", "paused"}
            and all(type(n) is int and n > 0 for n in sample.values())
            and min(sample["before_stop"], sample["after_disconnect"]) >= QUIET_NS
            and sample["paused"] == sample["before_stop"] + sample["stop_to_disconnect"] + sample["after_disconnect"],
            "Incomplete or inconsistent paused output interval")


def exercise(exe, home, env, peer, profile):
    args = ["chat", "--state", home / "state", "--provider", "local", "--local-profile", profile,
            "--read", lab.PATH, "--code-mode", "--skill", home / "advice/SKILL.md",
            "--extension", PACK]
    key = env["BOLT_LOCAL_SECRET"]
    with terminal(exe, home, args, BOLT_LOCAL_SECRET=key) as (_, fd, _):
        def send(data):
            require(os.write(fd, data) == len(data), "Short terminal write")

        def read(marker):
            try:
                result = receive(fd, marker, timeout=3)
            except TimeoutError:
                raise TimeoutError("No terminal response") from None
            check_output(result, key)
            return result

        welcome = read(EMPTY)
        require(all(v in welcome for v in SELECTION), "Missing startup selections")
        send(GOAL + b"\r")
        event(peer, "ready")
        flags, _, _, local, _, _, chars = termios.tcgetattr(fd)
        require(flags & termios.IXON and not flags & termios.IXANY
                and local & termios.ECHO and local & termios.ICANON
                and chars[termios.VSTOP] == b"\x13" and chars[termios.VSTART] == b"\x11"
                and chars[termios.VKILL] == b"\x15", "This PTY needs standard cooked XON/XOFF and Ctrl+U")

        start = time.monotonic_ns()
        send(b"~")
        read(b"~")
        cooked = time.monotonic_ns() - start

        # XOFF pauses output from the slave. Confirm that even an echo is
        # withheld. The ongoing request must stop before the display resumes.
        paused = time.monotonic_ns()
        send(b"\x13!")
        try:
            require(not select.select([fd], [], [], QUIET_NS/1e9)[0], "Output did not pause")
            stopped = time.monotonic_ns()
            send(b"\x15/stop\r/clear\r/exit\r")
            event(peer, "disconnected")
            disconnected = time.monotonic_ns()
            require(not select.select([fd], [], [], QUIET_NS/1e9)[0], "Output resumed before XON")
        finally:
            released = time.monotonic_ns()
            send(b"\x11")
        outcome = read(RESTORED)
        resumed = time.monotonic_ns() - released
        require(GOAL in outcome.partition(PROMPT)[2] and b"Cancelled" in outcome and b"0 edits" in outcome and b"Answered" not in outcome,
                "Missing cancellation or draft")
        require(not termios.tcgetattr(fd)[3] & (termios.ECHO | termios.ICANON), "Editor lost raw mode")

        start = time.monotonic_ns()
        send(b"X")
        read(b"X")
        raw = time.monotonic_ns() - start
        send(b"\x03")
        require(b"Cleared." in read(EMPTY), "Ctrl+C did not clear the edited draft")
        send(b"/show\r")
        selection = read(EMPTY)
        require(all(v in selection for v in SELECTION), "Queued input changed the selection")
        send(b"/view excluded.ts\r")
        require(b"approved" in read(EMPTY), "Unexpected expansion of source rights")
        send(b"/view label.ts\r")
        view = read(EMPTY)
        require(b"live, rechecked" in view and b"export const color" in view, "Read failed after cancellation")
        send(b"/exit\r")

    sample = dict(cooked_echo=cooked, stop_to_disconnect=disconnected-stopped,
                  resume_to_prompt=resumed, raw_edit=raw, before_stop=stopped-paused,
                  after_disconnect=released-disconnected, paused=released-paused)
    check_times(sample)
    return sample


def setup():
    # Bind the exact read-only working bytes, file mode and both external inputs.
    body = lab.SOURCE.encode()
    content = digest("bolt.file/1", body)
    revision = digest("bolt.working/1", lab.PATH.encode(), b"file", (0o600).to_bytes(4, "big"), content.encode())
    manifest = dict(present=True, path=lab.PATH, bytes=len(body), mode=0o600, content=content, revision=revision)
    base = digest("bolt.project/1", json.dumps([[manifest, False]], separators=(",", ":")).encode())
    pack = PACK.read_bytes()
    addons = dict(code_mode=True,
                  skills=[dict(name="advice", bytes=len(ADVICE), id=digest("bolt.skill/1", ADVICE))],
                  extensions=[dict(name="source", bytes=len(pack), id=digest("bolt.extension/1", pack))])
    return dict(base=base, addons=addons, scope=[dict(path=lab.PATH, bytes=len(body), editable=False, create=False)],
                provider="local", model=lab.FIXTURE, tty=[24, 90], quiet_ns=QUIET_NS, p95_ns=P95_NS)


def run(exe, home, controls):
    project = home / "project"
    project.mkdir()
    (project / lab.PATH).write_bytes(lab.SOURCE.encode())
    (project / lab.PATH).chmod(0o600)
    (project / "excluded.ts").write_text("// ExcludedSource\n")
    (home / "advice").mkdir()
    (home / "advice/SKILL.md").write_bytes(ADVICE)
    key = secrets.token_hex(32)
    env = dict(HOME=str(home), PATH="", BOLT_LOCAL_SECRET=key)
    settings = SimpleNamespace(python=Path(sys.executable), fixture=True, threads=1,
                               batch_tokens=512, sha256=lab.FIXTURE)
    with lab.session(settings, home, env, service=("-B", HERE, "--peer")) as (peer, profile, _):
        sample = exercise(exe, home, env, peer, profile)
        require(peer.poll() is None and not select.select([peer.stdout], [], [], 0)[0], "Extra request or peer failure")
    journal, = (home / "state").glob("*.bolt")
    events = lab.invoke(exe, project, env, ["explain", journal.stem])
    end = events[-1]
    r = end["receipt"]
    usage = r["usage"]
    outcome = dict(status=r["status"], exit=r["exit"], requests=usage["local_requests"],
                   decisions=usage["decisions"], edits=usage["edits"], checks=usage["checks"],
                   host_changes=r["host_changes"], unresolved=len(r["unresolved_effects"]))
    require(outcome == EXPECTED and end["exit"] == r["exit"] and end["status"] == r["status"]
            and r["task"] == journal.stem and r["local"]["model"] == controls["model"]
            and all(r[k] == controls[k] for k in ("scope", "base", "provider", "addons"))
            and not r["candidate"] and not r["answer"],
            "Unexpected effect or receipt after interruption")
    require({f.name: f.read_text() for f in project.iterdir()} ==
            {lab.PATH: lab.SOURCE, "excluded.ts": "// ExcludedSource\n"}, "Changed project")
    check_output(journal.read_bytes(), key)
    return dict(ns=sample, outcome=outcome, task_sha256=hashlib.sha256(r["task"].encode()).hexdigest())


def summary(samples):
    result = {}
    for name in P95_NS:
        values = [s["ns"][name] for s in samples]
        result[name] = dict(**distribution(values), maximum=max(values))
    return result


def check_limits(stats):
    for name, limit in P95_NS.items():
        p95 = stats[name]["p95"]
        require(p95 < limit, f"{name} p95 was {p95} ns, target below {limit} ns")


def encode(row):
    return json.dumps(row, separators=(",", ":"), sort_keys=True, allow_nan=False).encode() + b"\n"


def sources():
    paths = [HERE, lab.PEER, HERE.with_name("bench_peer.py"), HERE.with_name("check_chat.py"),
             HERE.with_name("check_evidence.py"), HERE.with_name("compare.py")]
    return {path.name: lab.sha(path) for path in paths}


def capture(exe, count, stream):
    controls = setup()
    identity = lab.sha(exe)
    with tempfile.TemporaryDirectory(prefix="bh-ver-") as d:
        version = subprocess.check_output([exe, "--version"], cwd=d, env=dict(HOME=d, PATH=""),
                                          stdin=subprocess.DEVNULL, timeout=5).decode().strip()
    require(re.fullmatch(r"bh [a-zA-Z0-9.+-]{1,64}", version), "Unexpected binary version")
    header = dict(schema=SCHEMA, binary=identity, version=version, samples=count,
                  host=[platform.system(), platform.release(), platform.machine(), platform.python_version()],
                  drivers=sources(), setup=controls)
    checksum = hashlib.sha256()

    def append(row):
        data = encode(row)
        require(len(data) <= 8192, "Record too large")
        checksum.update(data)
        if stream:
            stream.write(data)
            stream.flush()

    append(header)
    samples = []
    for i in range(1, count+1):
        with tempfile.TemporaryDirectory(prefix="bh-flow-") as folder:
            sample = run(exe, Path(folder).resolve(), controls)
        append(dict(sample=i, **sample))
        samples.append(sample)
    require(len({s["task_sha256"] for s in samples}) == count, "Repeated cancellation receipt")
    require(identity == lab.sha(exe) and controls == setup() and header["drivers"] == sources(),
            "Binary, input or fixture changed during the trial")
    stats = summary(samples)
    append(dict(summary_ns=stats, sha256=checksum.hexdigest()))
    return stats


def audit(path, binary=None, *, historical=False):
    drivers = sources()
    if historical:
        from recorded_drivers import archived_map
        drivers = archived_map(drivers)
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        def take():
            raw = stream.readline(8192)
            require(raw.endswith(b"\n"), "Truncated or oversized record")
            row = json.loads(raw)
            require(isinstance(row, dict) and raw == encode(row), "Expected canonical JSON Lines")
            checksum.update(raw)
            return row

        header = take()
        count = header.get("samples")
        require(set(header) == {"schema", "binary", "version", "samples", "host", "drivers", "setup"}
                and header["schema"] == SCHEMA and header["drivers"] == drivers
                and type(count) is int and 1 <= count <= 1000
                and re.fullmatch(r"bh [a-zA-Z0-9.+-]{1,64}", header["version"])
                and re.fullmatch("[a-f0-9]{64}", header["binary"])
                and (binary is None or lab.sha(binary) == header["binary"])
                and encode(header["setup"]) == encode(setup())
                and isinstance(header["host"], list) and len(header["host"]) == 4
                and all(isinstance(s, str) and s for s in header["host"]),
                "Different binary, driver, fixture or sampling method")
        samples, seen = [], set()
        for i in range(1, count+1):
            row = take()
            require(set(row) == {"sample", "task_sha256", "outcome", "ns"}
                    and type(row["sample"]) is int and row["sample"] == i
                    and re.fullmatch("[a-f0-9]{64}", row["task_sha256"]) and row["task_sha256"] not in seen
                    and encode(row["outcome"]) == encode(EXPECTED), "Invalid sample or cancellation outcome")
            check_times(row["ns"])
            seen.add(row["task_sha256"])
            samples.append(row)
        stats = summary(samples)
        expected = dict(summary_ns=stats, sha256=checksum.hexdigest())
        require(encode(take()) == encode(expected) and not stream.read(1), "Wrong checksum, summary or trailer")
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?", help="Optional with --audit to verify binary identity")
    parser.add_argument("--samples", type=int, help="Fresh sessions including the first, default 1")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--out", type=Path)
    mode.add_argument("--audit", type=Path)
    args = parser.parse_args()
    if args.audit:
        if args.samples is not None:
            parser.error("--audit uses the recorded number of samples")
        stats = audit(args.audit, args.binary)
    else:
        count = args.samples if args.samples is not None else 1
        if not args.binary or not 1 <= count <= 1000:
            parser.error("Supply a binary and 1–1000 samples")
        binary = args.binary.resolve(strict=True)
        if args.out:
            with args.out.open("xb") as stream:
                capture(binary, count, stream)
            stats = audit(args.out, binary)
        else:
            stats = capture(binary, count, None)
    print("Paused PTY cancellation and draft recovery", stats, "ns")
    check_limits(stats)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--peer"]:
        worker(sys.argv[2])
    else:
        main()
