#!/usr/bin/env python3
"""Linux PTYs. One cooked echo midway through each synthetic stderr flood,
then one editor echo at the returned prompt. Neither measures display paint.
Run from a trusted Bolt source root. No sign-in, real service or project code.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import sys
import termios
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import check_streams as streams
from check_chat import PROMPT, receive, terminal
from compare import distribution, environment, require


SCHEMA = "bolt.repeated-flood/1"
PROMPT_READY = PROMPT + "› \r\x1b[6C".encode()
PROFILE = {"full": (100, 500), "smoke": (2, 16)}
METRICS = ("setup_ns", "prompt_ns", "command_ns", "cooked_echo_ns", "editor_echo_ns", "whole_ns",
           "receipt_us", "mid_pss_kib", "sampled_pss_peak_kib")
CLOCK = time.monotonic_ns


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def inputs(binary=None):
    # Also verify the local measurement drivers when auditing without a copy of bh.
    ident = streams.identity(binary or HERE)
    scripts = Path(streams.__file__).parent
    for filename, path in (("repeated_flood.py", HERE), ("compare.py", scripts / "compare.py"),
                           ("measure_cli.py", scripts / "measure_cli.py")):
        ident["drivers"][filename] = hashlib.sha256(path.read_bytes()).hexdigest()
    return ident


def safe_read(fd, marker, timeout=5):
    output = receive(fd, marker, timeout=timeout)
    require(not any(key in output for key in streams.PRIVATE), "Unexpected diagnostic disclosure")
    return output


def echo(fd, cooked):
    mask = termios.ICANON | termios.ECHO
    require(termios.tcgetattr(fd)[3] & mask == (mask if cooked else 0), "Wrong terminal mode")
    key = b"~" if cooked else b"Q"
    begin = CLOCK()
    require(os.write(fd, key) == 1, "Incomplete probe")
    data = receive(fd, key)
    duration = CLOCK() - begin
    require(data.count(key) == 1 and not any(key in data for key in streams.PRIVATE), "Ambiguous echo")
    return duration


def trial(binary, mib, index):
    start = CLOCK()
    with streams.scope("stream", mib) as (root, args, pulse):
        with terminal(binary, root, ["--state", root / "state", "chat", *args]) as (child, fd, launched):
            safe_read(fd, PROMPT_READY)
            ready = CLOCK()
            os.write(fd, b"Find label\r")
            while not pulse.exists() or pulse.stat().st_size < mib // 2:
                require(CLOCK() - ready < 150_000_000_000 and child.poll() is None, "Peer stopped or timed out")
                time.sleep(.0005)
            before = pulse.stat().st_size
            cooked = echo(fd, True)
            after = pulse.stat().st_size
            require(before <= after < mib, "Cooked echo missed the flood")
            os.write(fd, b"\x15")  # Clear the canonical line without submitting it.
            pss = streams.rss(child.pid)
            midpoint = pulse.stat().st_size
            require(midpoint < mib, "PSS sample missed the flood")
            response = safe_read(fd, PROMPT_READY, 150)
            returned = CLOCK()
            require(b"Look at label." in response and pulse.stat().st_size == mib, "No complete response")
            editor = echo(fd, False)
            os.write(fd, b"\x15/exit\r")
        proof = streams.evidence(binary, root, mib, False)
        metric = proof["metrics"]
        peak = proof["memory"]["controller_pss_peak_sample_kib"]
    return dict(index=index, pid=child.pid, effect=metric["effect_id"], before_mib=before, after_mib=after,
                sampled_mib=midpoint, setup_ns=ready-start, prompt_ns=ready-launched, command_ns=returned-ready,
                cooked_echo_ns=cooked, editor_echo_ns=editor, whole_ns=CLOCK()-start,
                receipt_us=proof["elapsed_us"], mid_pss_kib=pss, sampled_pss_peak_kib=peak,
                status=proof["status"], err_bytes=metric["bytes_err"], out_bytes=metric["bytes_out"],
                truncated=metric["truncated"], diagnostics=metric["diagnostics"])


def validate(row, mib, index):
    n = mib * streams.MIB
    start = n // 2 - 4096
    expected = dict(index=index, status="answered", err_bytes=n, out_bytes=381, truncated=True, diagnostics=dict(
        category=None, focus=[start, start+16384], head_end=4096, invalid_utf8_at=None,
        lost=[[4096, start], [start+16384, n-32768]], tail_start=n-32768, withheld=True))
    numbers = (*METRICS, "before_mib", "after_mib", "sampled_mib", "pid")
    require(set(row) == set(expected) | set(numbers) | {"effect"} and
            all(type(row[k]) is int and row[k] > 0 for k in numbers) and
            re.fullmatch("[0-9a-f]{32}", row["effect"]) and
            encode({k: row[k] for k in expected}) == encode(expected), "Incomplete or changed trial")
    require(mib // 2 <= row["before_mib"] <= row["after_mib"] <= row["sampled_mib"] < mib
            and row["prompt_ns"] <= row["setup_ns"]
            and row["receipt_us"] * 1000 <= row["command_ns"]
            and row["cooked_echo_ns"] < row["command_ns"]
            and row["setup_ns"] + row["command_ns"] + row["editor_echo_ns"] <= row["whole_ns"],
            "Invalid timing or probe location")


def summary(rows):
    require(len({r["effect"] for r in rows}) == len({r["pid"] for r in rows}) == len(rows), "Repeated process")
    return {k: dict(**distribution(r[k] for r in rows[1:]), maximum=max(r[k] for r in rows[1:])) for k in METRICS}


def capture(binary, out, profile):
    require(sys.platform == "linux" and __debug__, "Use Linux with Python assertions enabled")
    require("BOLT_MANAGED_POLICY" not in os.environ, "Use an isolated test environment without an ambient policy")
    cycles, mib = PROFILE[profile]
    baseline = inputs(binary)
    with open("/proc/cpuinfo") as file:
        cpu = next((s.split(":", 1)[1].strip() for s in file if s.startswith("model name")), "unknown")
    digest = hashlib.sha256()
    with out.open("xb") as stream:
        def emit(value):
            data = encode(value)
            stream.write(data)
            stream.flush()
            digest.update(data)
        emit(dict(schema=SCHEMA, **baseline, platform=platform.system(), kernel=platform.release(),
                  machine=platform.machine(), python=platform.python_version(), affinity=sorted(os.sched_getaffinity(0)),
                  cpu=cpu, initial=environment(), profile=profile, cycles=cycles, mib=mib, warmup=1, threshold_mib=mib // 2))
        rows = []
        index = 0
        try:
            for index in range(cycles + 1):
                row = trial(binary, mib, index)
                validate(row, mib, index)
                emit(row)
                rows.append(row)
                if index and index % 10 == 0:
                    print(f"Completed {index}/{cycles} independent floods", flush=True)
            require(inputs(binary) == baseline, "Build or drivers changed during measurement")
            emit(dict(sha256=digest.hexdigest(), summary=summary(rows), final=environment()))
        except BaseException as exc:
            emit(dict(failed=index, kind=type(exc).__name__, sha256=digest.hexdigest(), completed=len(rows)))
            raise SystemExit(f"Stopped on trial {index}, {type(exc).__name__}. Incomplete record retained.") from None


def audit(path, binary, profile, *, historical=False):
    cycles, mib = PROFILE[profile]
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        def read(hashed=True):
            data = stream.readline(16385)
            require(0 < len(data) <= 16384 and data.endswith(b"\n"), "Missing or incomplete record")
            row = json.loads(data)
            require(encode(row) == data, "Changed encoding or duplicate key")
            if hashed:
                digest.update(data)
            return row
        header = read()
        want = inputs(binary)
        if historical:
            from recorded_drivers import archived_map
            want["drivers"] = archived_map(want["drivers"])
        require(set(header) == {"schema", "platform", "kernel", "machine", "python", "affinity", "cpu",
                                "drivers", "binary", "initial", "profile", "cycles", "mib", "warmup", "threshold_mib"}
                and all(type(header[k]) is str and header[k] for k in ("kernel", "machine", "python", "cpu"))
                and header["affinity"] and all(type(n) is int and n >= 0 for n in header["affinity"])
                and all(type(header[k]) is int for k in ("cycles", "mib", "warmup", "threshold_mib"))
                and header["schema"] == SCHEMA and header["platform"] == "Linux" and header["drivers"] == want["drivers"]
                and re.fullmatch("[0-9a-f]{64}", header["binary"]) and (not binary or header["binary"] == want["binary"])
                and header["profile"] == profile and header["mib"] == mib and header["cycles"] == cycles
                and header["warmup"] == 1 and header["threshold_mib"] == mib // 2, "Wrong run or provenance")
        rows = []
        for index in range(cycles + 1):
            row = read()
            validate(row, mib, index)
            rows.append(row)
        tail = read(False)
        result = summary(rows)
        require(set(tail) == {"summary", "sha256", "final"} and tail["sha256"] == digest.hexdigest()
                and encode(tail["summary"]) == encode(result) and tail["final"]["time_ns"] >= header["initial"]["time_ns"]
                and not stream.read(1), "Invalid digest, summary or terminal record")
    print(json.dumps(result, sort_keys=True))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--binary", type=Path, help="Absolute path to trusted bh, optional on audit")
    cli.add_argument("--smoke", action="store_true", help="Two small trials, excluded from the full study")
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--audit", type=Path)
    args = cli.parse_args()
    profile = "smoke" if args.smoke else "full"
    binary = args.binary.resolve(strict=True) if args.binary else None
    if args.out:
        require(binary is not None, "Specify --binary for capture")
        capture(binary, args.out, profile)
    audit(args.out or args.audit, binary, profile)


if __name__ == "__main__":
    main()
