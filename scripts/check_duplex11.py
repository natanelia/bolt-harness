#!/usr/bin/env python3
"""Observe both legacy adapter pipes on an explicit read-only task. No accounts."""
import argparse
import json
import os
from pathlib import Path
import platform
import select
import sys
import termios
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import check_streams as lab
from compare import distribution, require
from release_bundle import exact, parse, read, sha
from check_release11 import EXECUTABLE

MIB = 1024 * 1024
SCOPE = "Local compatibility fixture. PTY echo while a read-only task runs. Memory excludes producer and kernel."


def drivers():
    return {p.name: sha(read(p)) for p in (HERE, Path(lab.__file__), HERE.with_name("check_chat.py"), lab.CLIENT)}


def collect(fd, marker, deadline, pending):
    while marker not in pending:
        after = deadline - time.monotonic()
        require(after > 0 and select.select([fd], [], [], after)[0], "Terminal did not reach the expected state")
        chunk = os.read(fd, 8192)
        require(chunk and len(pending) + len(chunk) <= MIB, "Terminal disconnected or excessive response")
        pending.extend(chunk)
    return pending


def interactive(binary, mib, count):
    with lab.scope("stream", mib) as (root, args, progress):
        with lab.terminal(binary, root, ["--state", root/"state", "chat", *args]) as (child, fd, _):
            lab.receive(fd, lab.PROMPT)
            start = time.monotonic_ns()
            # Ordinary unified chat is allowed to propose changes. This fixture
            # must finish with a reference and exactly two decisions.
            os.write(fd, b"/ask Find label\r")
            marks, data = [], bytearray()
            stop = time.monotonic() + 90
            for i in range(count):
                target = 1 + i*(mib-2)//count
                while not progress.exists() or progress.stat().st_size < target:
                    require(time.monotonic() < stop and child.poll() is None, "Producer did not finish")
                    if select.select([fd], [], [], 0.0005)[0]:
                        chunk = os.read(fd, 8192)
                        require(chunk and len(data) + len(chunk) <= MIB, "Excess terminal output")
                        data.extend(chunk)
                        require(lab.PROMPT not in data and b"Recovery required" not in data,
                                "Unexpected return before stream completed")
                before = progress.stat().st_size
                require(before < mib, "Outside flood")
                local = termios.tcgetattr(fd)[3]
                require(local & termios.ICANON and local & termios.ECHO, "Expected cooked foreground PTY echo")
                mark = time.monotonic_ns()
                os.write(fd, b"~")
                chunk = collect(fd, b"~", stop, bytearray())
                after = time.monotonic_ns()
                data.extend(chunk)
                require(data.count(b"~") == i+1 and len(data) <= MIB and progress.stat().st_size < mib,
                        "Invalid echo observation")
                marks.append(dict(at_mib=before, echo_us=(after-mark)//1000, pss_kib=lab.rss(child.pid)))
            os.write(fd, b"\x15")
            collect(fd, lab.PROMPT, stop, data)
            require(not any(b in data for b in lab.PRIVATE) and b"Look at label." in data,
                    "Missing answer or unsafe display")
            elapsed = (time.monotonic_ns() - start)//1000
            os.write(fd, b"/exit\r")
        require(progress.stat().st_size == mib, "Incomplete producer")
        return dict(echo=marks, command_us=elapsed, **lab.evidence(binary, root, mib, False))


def audit(report, mib=500, count=100):
    size = mib * MIB
    focus = (mib//2)*MIB - 4096
    host = {k: v for k, v in report.items() if k not in ("interactive", "duplex")}
    exact(host, dict(schema="bolt.duplex/1", scope=SCOPE, binary=EXECUTABLE, drivers=drivers(),
                     mib=mib, count=count, os="Linux", machine="x86_64", kernel=report["kernel"]),
          "duplex study identity")
    require(isinstance(report["kernel"], str) and report["kernel"], "Missing kernel")
    summary = {}
    ids = set()
    for name, status in (("interactive", "answered"), ("duplex", "unresolved")):
        record = report[name]
        require(record["status"] == status and type(record["elapsed_us"]) is type(record["command_us"]) is int
                and 0 < record["elapsed_us"] <= record["command_us"], "Inconsistent terminal status")
        pss = record["memory"]["controller_pss_peak_sample_kib"]
        require(type(pss) is int and pss > 0, "Expected a controller PSS sample")
        m = record["metrics"]
        require(m["truncated"] is True and type(m["command_exit"]) is int and m["command_exit"] == 0
                and type(m["decision"]) is int and m["decision"] == 1
                and m["response_clock"] == "cli_stdout" and type(m["bytes_err"]) is int and m["bytes_err"] == size
                and type(m["bytes_out"]) is int and m["bytes_out"] > 0, "Incomplete pipe counts")
        exact(m["diagnostics"], dict(head_end=4096, tail_start=size-32768, focus=[focus, focus+16384],
                                      lost=[[4096, focus], [focus+16384, size-32768]], withheld=True,
                                      invalid_utf8_at=None, category=None), "withheld diagnostics")
        ids.add(m["effect_id"])
        summary[name] = dict(status=status, controller_pss_kib=pss, command_us=record["command_us"])
    a, b = report["interactive"]["metrics"], report["duplex"]["metrics"]
    require(len(ids) == 2 and not a.get("stdout_lost") and a["bytes_out"] < 4096
            and b["bytes_out"] == size + a["bytes_out"]
            and b["stdout_lost"] == [98387, b["bytes_out"]], "Missing or invalid required stream loss")
    events = report["interactive"]["echo"]
    require(len(events) == count, "Missing echo observations")
    last = 0
    for i, row in enumerate(events):
        require(set(row) == {"at_mib", "echo_us", "pss_kib"} and all(type(v) is int for v in row.values())
                and max(last, 1+i*(mib-2)//count) <= row["at_mib"] < mib
                and row["pss_kib"] > 0 and row["echo_us"] >= 0, "Invalid echo observation")
        last = row["at_mib"]
    return dict(summary, echo_us=distribution(r["echo_us"] for r in events),
                pss_kib=distribution(r["pss_kib"] for r in events))


def capture(binary, mib, count):
    before = drivers()
    require(sha(read(binary, 16*MIB)) == EXECUTABLE and 8 <= mib <= 500 and 1 <= count <= min(100, mib-2)
            and __debug__, "Use the release binary, enable assertions and leave two MiB of headroom")
    record = dict(schema="bolt.duplex/1", scope=SCOPE, machine=platform.machine(), kernel=platform.release(),
                  os=platform.system(), binary=EXECUTABLE, drivers=before, mib=mib, count=count,
                  interactive=interactive(binary, mib, count), duplex=lab.dual(binary, mib))
    require(before == drivers() and sha(read(binary, 16*MIB)) == EXECUTABLE, "Capture inputs changed")
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?")
    parser.add_argument("--audit", type=Path, help="Replay one full 500 MiB observation offline")
    parser.add_argument("--mib", type=int, default=500)
    parser.add_argument("--samples", type=int, default=100)
    parser.add_argument("--out", type=Path)
    opts = parser.parse_args()
    if opts.audit:
        if opts.binary or opts.out or (opts.mib, opts.samples) != (500, 100):
            parser.error("Audit takes only a full record")
        print(json.dumps(audit(parse(read(opts.audit))), sort_keys=True))
        raise SystemExit()
    if not opts.binary or not opts.out:
        parser.error("Capture needs a binary and a fresh --out file")
    body = capture(opts.binary.resolve(strict=True), opts.mib, opts.samples)
    summary = audit(body, opts.mib, opts.samples)
    with opts.out.open("x") as output:
        print(json.dumps(body, indent=2, sort_keys=True), file=output)
    print(json.dumps(summary, sort_keys=True))
