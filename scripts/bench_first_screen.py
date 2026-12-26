#!/usr/bin/env python3
"""Linux fresh-profile CLI comparison at an observable, signed-out UI milestone.

A PTY reader runs inside an empty bench_cli sandbox. Wall time starts before
fork and ends immediately after the first PTY read containing the chosen
visible-screen markers. It includes exec, initialization and terminal queries.
It excludes sandbox/PTY creation, handling of that final chunk, painting a
display, sign-in, a model turn, stopping and cleanup. A setup screen cannot
establish readiness for a coding task. The Claude Code offline diagnostic
has its own metric. No interactive measurement is inferred.

Only fixed CSI device, keyboard, cursor and mode replies are allowed. OSC
palette queries receive no reply, so a tool's own fallback wait is included.

Use --pss for a separate Linux memory run. The reader samples the CLI and
helpers after recognizing each screen. Missing samples remain in the record.
"""
import argparse
import codecs
import hashlib
import json
import os
from pathlib import Path
import random
import re
import selectors
import struct
import subprocess
import tempfile
import time
import unicodedata

import bench_cli as cli
from compare import distribution, environment, require

WIDTH, HEIGHT = 120, 40
SOURCE = Path(__file__).with_name("measure_screen.cpp")
PSS_HEADER = SOURCE.with_name("screen_pss.h")
REPLIES = {"c": b"A\0\0", "0c": b"A\0\0", ">c": b"B\0\0", ">0c": b"B\0\0", "?u": b"K\0\0",
           "?1007$p": b"D\0\0", "?2026$p": b"S\0\0", "?2027$p": b"U\0\0"}


class Screen:
    """Bounded xterm subset covering the tested startup paths."""

    def __init__(self):
        self.decoder = codecs.getincrementaldecoder("utf-8")()
        self.state = self.csi = ""
        self.synchronized = False
        self.reset()

    def reset(self):
        self.grid = [[" "] * WIDTH for _ in range(HEIGHT)]
        self.x = self.y = 0
        self.saved = (0, 0)
        self.concealed = False

    def text(self):
        return "\n".join("".join(line).rstrip() for line in self.grid).rstrip()

    def down(self):
        if self.y + 1 == HEIGHT:
            self.grid.pop(0)
            self.grid.append([" "] * WIDTH)
        else:
            self.y += 1

    def control(self, seq, replies):
        body, code = seq[:-1], seq[-1]
        if seq in REPLIES:
            replies.append(REPLIES[seq])
        elif seq == "6n":
            replies.append(bytes([ord("P"), self.y + 1, min(self.x + 1, WIDTH)]))
        elif code in "hl" and body.startswith("?"):
            if body == "?2026":
                self.synchronized = code == "h"
            elif body in ("?1049", "?47", "?1047"):
                self.reset()
        elif seq == "r":
            self.x = self.y = 0
        elif code == "m" and re.fullmatch(r"[0-9;]*", body):
            # Do not count deliberately concealed text. Skip extended colors
            # as a group, as a color index can also have the value 8.
            parts = iter(int(n or 0) for n in body.split(";"))
            for attr in parts:
                if attr in (38, 48, 58):
                    for _ in range(3 if next(parts, 0) == 2 else 1):
                        next(parts, None)
                elif attr in (0, 8, 28):
                    self.concealed = attr == 8
        elif code in "mtq" or seq == "?5W" or re.fullmatch(r"[><]\d*u", seq):
            pass  # Appearance and unsupported capability queries
        else:
            require(re.fullmatch(r"[0-9;]*", body), f"Unexpected CSI parameters {seq!r}")
            params = [int(n or 0) for n in body.split(";")]
            count = params[0] or 1
            if code in "Hf":
                self.y = min(HEIGHT, count) - 1
                self.x = min(WIDTH, (params[1] if len(params) > 1 else 1) or 1) - 1
            elif code in "ABCDGdEF":
                if code in "AF":
                    self.y = max(0, self.y-count)
                elif code in "BE":
                    self.y = min(HEIGHT-1, self.y+count)
                elif code == "C":
                    self.x = min(WIDTH-1, self.x+count)
                elif code == "D":
                    self.x = max(0, self.x-count)
                elif code == "G":
                    self.x = min(WIDTH, count)-1
                else:
                    self.y = min(HEIGHT, count)-1
                if code in "EF":
                    self.x = 0
            elif code in "JK":
                mode = params[0]
                require(mode in (0, 1, 2, 3), "Unsupported erase mode")
                if mode == 3:
                    return  # scrollback only
                for row, line in enumerate(self.grid):
                    if code == "K" and row != self.y:
                        continue
                    if (mode == 0 and row < self.y) or (mode == 1 and row > self.y):
                        continue
                    a = self.x if mode == 0 and row == self.y else 0
                    b = min(WIDTH, self.x + 1) if mode == 1 and row == self.y else WIDTH
                    line[a:b] = [" "] * (b-a)
            elif code == "X":
                n = min(count, WIDTH-self.x)
                self.grid[self.y][self.x:self.x+n] = [" "] * n
            elif code == "s":
                self.saved = (self.x, self.y)
            elif code == "u":
                self.x, self.y = self.saved
            else:
                raise ValueError(f"Unsupported CSI {seq!r}")

    def feed(self, data):
        replies = []
        for ch in self.decoder.decode(data):
            if self.state == "string":
                if ch == "\a":
                    self.state = ""
                elif ch == "\x1b":
                    self.state = "end"
            elif self.state == "end":
                self.state = "" if ch == "\\" else "string"
            elif ch == "\x1b":
                self.state = "esc"
            elif self.state == "esc":
                self.state = ""
                if ch == "[":
                    self.state, self.csi = "csi", ""
                elif ch in "]P^_":
                    self.state = "string"
                elif ch == "(":
                    self.state = "charset"
                elif ch == "7":
                    self.saved = (self.x, self.y)
                elif ch == "8":
                    self.x, self.y = self.saved
                elif ch == "c":
                    self.reset()
                else:
                    require(ch in "=><", f"Unsupported escape {ch!r}")
            elif self.state == "charset":
                require(ch == "B", "Unsupported character set")
                self.state = ""
            elif self.state == "csi":
                self.csi += ch
                require(len(self.csi) <= 128, "Oversized CSI")
                if "@" <= ch <= "~":
                    self.control(self.csi, replies)
                    self.state = ""
            elif ch == "\r":
                self.x = 0
            elif ch == "\n":
                self.down()
            elif ch == "\b":
                self.x = max(0, self.x - 1)
            elif ch == "\t":
                self.x = min(WIDTH-1, (self.x // 8 + 1) * 8)
            elif ch.isprintable() and not unicodedata.combining(ch):
                width = 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
                if self.x + width > WIDTH:
                    self.x = 0
                    self.down()
                self.grid[self.y][self.x:self.x+width] = [" " if self.concealed else ch] + [" "] * (width-1)
                self.x += width
        return replies

# Intro is the first recognizable text. Gate is an editor with controls, a
# sign-in selection, or the explicit reason there was no interactive choice.
MARKERS = {
    "bolt": dict(kind="editor", intro=["Bolt", "private patches", "checkout untouched"],
                 gate=["No files selected.", "/help commands", "Enter submit", "ask ›"]),
    "codex": dict(kind="sign-in", intro=["Welcome to Codex"],
                  gate=["Sign in with ChatGPT", "Sign in with Device Code", "Sign in another way",
                        "Press enter to continue"]),
    "agy": dict(kind="sign-in", intro=["Welcome to the Antigravity CLI."],
                gate=["Select login method:", "1. Continue with Google", "2. Use enterprise SSO",
                      "Navigate", "enter Select"]),
    "claude": dict(kind="network-blocked", intro=["Welcome to Claude Code"],
                   gate=["Unable to connect to Anthropic services", "Failed to connect to api.anthropic.com:"]),
    "pi": dict(kind="editor", intro=["/work", "0.0%/0 (auto) unknown"],
               gate=["escape interrupt", "/ commands", "ctrl+o more", "Press ctrl+o to show full startup help"]),
}


def visible(arm, grid):
    if grid.synchronized or grid.state or grid.decoder.getstate()[0]:
        return False, False
    text = " ".join(grid.text().split())
    if arm == "claude":
        require("Choose the text style" not in text, "Claude reached setup. Review the offline marker.")
    intro = all(marker in text for marker in MARKERS[arm]["intro"])
    return intro, intro and all(marker in text for marker in MARKERS[arm]["gate"])


def collect(proc, arm):
    grid = Screen()
    raw = bytearray()
    prefix = hashlib.sha256()
    first = intro = previous = total = replies = frames = 0
    deadline = time.monotonic() + 30
    with selectors.DefaultSelector() as events:
        events.register(proc.stdout, selectors.EVENT_READ)
        while events.select(max(0, deadline - time.monotonic())):
            require(time.monotonic() <= deadline, f"{arm} terminal timeout")
            chunk = os.read(proc.stdout.fileno(), 16384)
            if not chunk:
                break
            raw.extend(chunk)
            while len(raw) >= 12:
                elapsed, length = struct.unpack_from("<QI", raw)
                require(0 < elapsed <= 25*10**9 and previous <= elapsed and 0 < length <= 4096,
                        "Invalid PTY timestamp or size")
                if len(raw) < 12 + length:
                    break
                data = bytes(raw[12:12+length])
                del raw[:12+length]
                first = first or elapsed
                previous = elapsed
                frames += 1
                total += length
                require(frames <= 1024 and total <= cli.LIMIT, "PTY budget exceeded")
                prefix.update(data)
                for command in grid.feed(data):
                    replies += 1
                    require(replies <= 64 and proc.stdin.write(command) == 3, "Terminal query limit or reply failure")
                recognized, complete = visible(arm, grid)
                if recognized and not intro:
                    intro = elapsed
                if not complete:
                    continue
                require(proc.stdin.write(b"X\0\0") == 3, "Lost stop")
                _, err = proc.communicate(timeout=4)
                require(proc.returncode == 0, f"{arm} exited before stop")
                stop = json.loads(err)
                require(stop["replies"] == replies and stop["stop_ns"] >= elapsed and stop["wait4_maxrss_kib"] > 0,
                        "Launcher receipt incomplete")
                kind = MARKERS[arm]["kind"]
                blocked = kind == "network-blocked"
                return dict(first_byte_ns=first, intro_ns=intro, kind=kind, frames=frames, bytes=total,
                            screen_ns=None if blocked else elapsed, diagnostic_ns=elapsed if blocked else None,
                            prefix_sha256=prefix.hexdigest(), **stop)
    raise ValueError(f"{arm} did not reach the specified editor, sign-in or diagnostic screen")


CODEX_PARTS = ("codex-package.json", "bin/codex-exec-server", "bin/codex-code-mode-host",
               "codex-path/rg", "codex-resources/bwrap")


def codex_files(path):
    # The regular Codex TUI starts its bundled service. Mount individual
    # distribution files, never its enclosing directory or host config.
    require(path.parts[-2:] == ("bin", "codex"), "Use the bin/codex package entrypoint")
    parts = {name: path.parents[1]/name for name in CODEX_PARTS}
    require(all(p.is_file() and p.resolve() == p for p in parts.values()), "Incomplete Codex package")
    spec = json.loads(parts["codex-package.json"].read_bytes())
    require(spec.get("layoutVersion") == 1 and spec.get("entrypoint") == "bin/codex"
            and spec.get("execServer") == "bin/codex-exec-server"
            and spec.get("resourcesDir") == "codex-resources" and spec.get("pathDir") == "codex-path",
            "Unsupported Codex package layout")
    return parts


def profile(directory):
    # Only synthetic user records. Use this namespace's numeric mapping so the
    # package can resolve its home without access to a host account database.
    uid, gid = os.getuid(), os.getgid()
    (directory/"passwd").write_text(f"bench:x:{uid}:{gid}:Benchmark:/home/bench:/bin/sh\n")
    (directory/"group").write_text(f"bench:x:{gid}:\n")


def runtime_files(directory):
    # ps is needed by the Codex background service to record its sandbox PID.
    # /proc is the fresh PID namespace from cli.sandbox(), never a host bind.
    paths = {"/etc/passwd": directory/"passwd", "/etc/group": directory/"group",
             "/bin/sh": Path("/bin/dash"), "/usr/bin/env": Path("/usr/bin/env"),
             "/usr/bin/ps": Path("/usr/bin/ps")}
    for name in ("libproc2.so.0", "libsystemd.so.0", "libcap.so.2"):
        path = Path("/lib/x86_64-linux-gnu")/name
        paths[str(path)] = path
    return paths


def terminal_env(arm, runtime=None):
    return {**cli.tool_env(arm, True), "PATH": "/app/bin:/app:/usr/bin:/bin",
            "XDG_RUNTIME_DIR": runtime or f"/run/user/{os.getuid()}"}


def terminal_command(arm, path, node, launcher):
    args = cli.sandbox(arm, path, node=node if arm == "pi" else None, launcher=launcher, tty=True)
    env = terminal_env(arm)
    extras = ["--dir", "/run/user", "--perms", "0700", "--dir", env["XDG_RUNTIME_DIR"],
              "--setenv", "XDG_RUNTIME_DIR", env["XDG_RUNTIME_DIR"], "--setenv", "PATH", env["PATH"]]
    for target, source in runtime_files(launcher.parent).items():
        extras += ["--ro-bind", str(source), target]
    if arm == "codex":
        extras += ["--symlink", "bin/codex", "/app/codex"]
        args = ["/app/bin/codex" if arg == "/app/codex" else arg for arg in args]
        for name, source in codex_files(path).items():
            extras += ["--ro-bind", str(source), "/app/" + name]
    index = args.index("--")
    return args[:index] + extras + args[index:]


def observe(arm, path, node, launcher):
    command = terminal_command(arm, path, node, launcher)
    cli.subreaper()
    try:
        with subprocess.Popen(command, cwd="/", env=cli.HOST_ENV, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0) as proc:
            try:
                return collect(proc, arm)
            finally:
                if proc.poll() is None:
                    proc.kill()
    finally:
        cli.reap()


def order(cycles):
    """Five-treatment Williams design with reversed rows. Every ten rounds
    balance positions and preceding commands. Cycle 0 is a single warm-up."""
    rng = random.Random(cli.SEED)
    arms = list(cli.ARMS)
    yield 0, rng.sample(arms, len(arms))
    for block in range(0, cycles, 10):
        rng.shuffle(arms)
        rows = [[arms[(i+j) % 5] for j in (0, 1, -1, 2, -2)] for i in range(5)]
        rows += [row[::-1] for row in rows]
        rng.shuffle(rows)
        for i, row in enumerate(rows, 1):
            if block+i <= cycles:
                yield block+i, row


SCHEMA = "bolt.first-screen/1"
METRICS = ("first_byte_ns", "intro_ns", "screen_ns", "diagnostic_ns", "wait4_maxrss_kib")
SCOPE = ("Linux x86-64, blank profile, isolated network, 120x40 xterm-256color. "
         "Fork to PTY read containing first recognized UI. No sign-in or prompt. "
         "Child wait4 peak RSS through forced stop. No PSS or total workload measurement.")
PSS_SCHEMA = "bolt.first-screen-pss/1"
PSS_SCOPE = ("Linux x86-64, blank profile, isolated network, 120x40 xterm-256color. "
             "CLI and helper PSS sampled after recognition and before shutdown. "
             "Sequential reads with matching process sets. No peak or lifetime coverage. "
             "Percentiles use sampled rows only. Summed RSS can count shared pages repeatedly.")
PSS_STATUSES = ("sampled", "unavailable", "changed", "scope")
PSS_KIB = ("rss_kib", "pss_kib", "swap_pss_kib")


def pss_sources():
    return dict(script=cli.digest(Path(__file__)), helper=cli.digest(Path(cli.__file__)),
                reader=cli.digest(SOURCE), pss_header=cli.digest(PSS_HEADER))


def identities(paths, node, launcher, pss=False):
    tools, drivers = cli.identities(paths, node, launcher)
    tools["codex"]["package"] = {name: cli.pinned(part) for name, part in codex_files(paths["codex"]).items()}
    drivers["runtime"] = {name: cli.pinned(path) for name, path in runtime_files(launcher.parent).items()}
    del drivers["wait4"]
    drivers.update(helper=drivers["script"], script=cli.digest(Path(__file__)), reader=cli.digest(SOURCE))
    if pss:
        drivers["pss_header"] = cli.digest(PSS_HEADER)
    return tools, drivers


def groups():
    return {arm: [] for arm in cli.ARMS}


def summary(samples):
    return {arm: {key: distribution(row[key] for row in rows) for key in METRICS}
            for arm, rows in samples.items()}


def validate_pss(row, pss):
    require(("pss" in row) == pss, "Memory receipt does not match measurement mode")
    if not pss:
        return
    data = row["pss"]
    # After sending the stop request the controller allows four seconds
    # for the reader to finish sampling and reap the direct child.
    require(isinstance(data, dict) and set(data) == {"status", "processes", "elapsed_ns", *PSS_KIB}
            and data["status"] in PSS_STATUSES
            and type(data["elapsed_ns"]) is int and 0 <= data["elapsed_ns"] <= 4_000_000_000,
            "Malformed memory receipt")
    n = data["processes"]
    # The private reader inventories at most 128 processes. It withholds
    # all counters if it cannot establish the fresh PID namespace first.
    require((n is None or (type(n) is int and 0 <= n <= 128))
            and (data["status"] != "scope" or (n is None and data["elapsed_ns"] == 0))
            and (data["status"] != "changed" or n is not None),
            "Invalid process inventory")
    if data["status"] == "sampled":
        # screen_pss.h rejects per-process values above 2**45 KiB and zero PSS.
        require(n and all(type(data[k]) is int and 0 <= data[k] <= n * (1 << 45) for k in PSS_KIB)
                and n <= data["pss_kib"] <= data["rss_kib"],
                "Incomplete memory sample")
    else:
        require(all(data[k] is None for k in PSS_KIB), "Unavailable memory must be null")


def pss_summary(samples):
    """Summarize measured rounds only. Preserve every missing observation in coverage."""
    result = {}
    for arm, rows in samples.items():
        attempts = [row["pss"] for row in rows]
        counts = {s: sum(r["status"] == s for r in attempts) for s in PSS_STATUSES}
        valid = [r for r in attempts if r["status"] == "sampled"]
        result[arm] = dict(kind=MARKERS[arm]["kind"], counts=counts, sampled=len(valid),
                           missing=len(rows)-len(valid), complete=bool(valid) and len(valid) == len(rows),
                           elapsed_ns=distribution(r["elapsed_ns"] for r in attempts),
                           **{k: distribution(r[k] for r in valid) for k in ("processes", *PSS_KIB)})
    return result


def benchmark(paths, node, cycles, launcher, stream, pss=False):
    tools, drivers = identities(paths, node, launcher, pss)
    versions = {}
    for arm, path in paths.items():
        cli.subreaper()
        argv = cli.sandbox(arm, path, ["--version"], node=node if arm == "pi" else None)
        code, out, err = cli.isolated(argv)
        require(code == 0, f"{arm} version failed")
        versions[arm] = cli.response(arm, "--version", out, err)[1]

    series = hashlib.sha256()

    def save(value):
        raw = cli.encode(value)
        require(stream.write(raw) == len(raw), "Short write")
        stream.flush()
        series.update(raw)

    save(dict(schema=PSS_SCHEMA if pss else SCHEMA, scope=PSS_SCOPE if pss else SCOPE,
              markers=MARKERS, binaries=tools, drivers=drivers,
              versions=versions, host=cli.host(), start=environment(), cycles=cycles, warmups=1,
              seed=cli.SEED, environment={arm: terminal_env(arm) for arm in cli.ARMS}))
    records = groups()
    for cycle, sequence in order(cycles):
        for position, arm in enumerate(sequence):
            sample = observe(arm, paths[arm], node, launcher)
            validate_pss(sample, pss)
            save(dict(cycle=cycle, position=position, arm=arm, **sample))
            if cycle:
                records[arm].append(sample)
        if cycle == 0:
            print("Warm-up complete", flush=True)
        elif cycle % 10 == 0:
            print(f"Completed {cycle}/{cycles} rounds", flush=True)
    end = environment()
    require(identities(paths, node, launcher, pss) == (tools, drivers), "Changed binaries or drivers")
    save(dict(end=end, summary=pss_summary(records) if pss else summary(records), records_sha256=series.hexdigest()))


def validate_inputs(head):
    def identifier(value):
        return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value)

    def artifact(item):
        return type(item["bytes"]) is int and item["bytes"] > 0 and identifier(item["sha256"])

    host = head["host"]
    runtime = head["environment"]["bolt"]["XDG_RUNTIME_DIR"]
    require(host["machine"] == "x86_64" and host["os"] == "Linux" and re.fullmatch(r"/run/user/\d+", runtime)
            and head["environment"] == {arm: terminal_env(arm, runtime) for arm in cli.ARMS},
            "Mismatched platform or terminal environment")
    drivers = head["drivers"]
    require(all(identifier(drivers[key]) for key in ("script", "helper", "bwrap", "reader", "launcher"))
            and set(drivers["libraries"]) == set(cli.LIBRARIES)
            and all(map(identifier, drivers["libraries"].values()))
            and set(drivers["runtime"]) == set(runtime_files(Path(".")))
            and all(map(artifact, drivers["runtime"].values())), "Incomplete launcher or runtime identity")
    binaries = head["binaries"]
    for arm in cli.ARMS:
        require(re.fullmatch(cli.VERSION[arm], head["versions"][arm]) and artifact(binaries[arm]),
                "Invalid CLI identity")
    package = binaries["codex"]["package"]
    require(set(package) == set(CODEX_PARTS) and all(map(artifact, package.values())), "Incomplete Codex package")
    pi = binaries["pi"]
    if "node" in pi or "modules" in pi:
        require(artifact(pi["node"]) and artifact(pi["modules"]) and pi["modules"]["entries"] > 0,
                "Incomplete Pi runtime")


def audit(path):
    """Rebuild order and summaries. Digests identify raw prefixes but cannot prove what was painted."""
    return checked_audit(path, False)


def audit_pss(path):
    """Return the memory capture header and measured coverage and distributions for each CLI."""
    return checked_audit(path, True)


def checked_audit(path, pss):
    try:
        return _audit(path, pss)
    except (KeyError, TypeError, AttributeError, OverflowError, RecursionError) as exc:
        raise ValueError("Malformed first-screen evidence") from exc


def _audit(path, pss):
    samples = groups()
    series = hashlib.sha256()
    with path.open("rb") as stream:
        def read(include=True):
            raw = stream.readline(cli.LIMIT+1)
            require(len(raw) <= cli.LIMIT and raw.endswith(b"\n"), "Lost or oversized record")
            obj = json.loads(raw)
            require(isinstance(obj, dict) and raw == cli.encode(obj), "Unexpected sample format")
            if include:
                series.update(raw)
            return obj

        head = read()
        cycles = head["cycles"]
        require(head["schema"] == (PSS_SCHEMA if pss else SCHEMA)
                and head["scope"] == (PSS_SCOPE if pss else SCOPE) and head["markers"] == MARKERS
                and type(head["warmups"]) is int and head["warmups"] == 1
                and head["seed"] == cli.SEED and cli.valid_cycles(cycles),
                "Invalid screen benchmark configuration")
        validate_inputs(head)
        require(("pss_header" in head["drivers"]) == pss, "Mismatched reader mode")
        if pss:
            require(pss_sources().items() <= head["drivers"].items(), "Changed memory measurement sources")
        for cycle, sequence in order(cycles):
            for position, arm in enumerate(sequence):
                row = read()
                validate_pss(row, pss)
                blocked = MARKERS[arm]["kind"] == "network-blocked"
                final = row["diagnostic_ns" if blocked else "screen_ns"]
                require(row["kind"] == MARKERS[arm]["kind"] and type(final) is int
                        and row["screen_ns" if blocked else "diagnostic_ns"] is None, "Invalid outcome type")
                require((row["cycle"], row["position"], row["arm"]) == (cycle, position, arm)
                        and all(type(row[k]) is int for k in ("cycle", "position", "first_byte_ns", "intro_ns",
                                                             "wait4_maxrss_kib", "stop_ns", "replies",
                                                             "frames", "bytes"))
                        and 0 < row["first_byte_ns"] <= row["intro_ns"] <= final <= row["stop_ns"] <= 25*10**9
                        and row["wait4_maxrss_kib"] > 0 and 0 <= row["replies"] <= 64
                        and 1 <= row["frames"] <= 1024 and row["frames"] <= row["bytes"] <= cli.LIMIT
                        and re.fullmatch("[a-f0-9]{64}", row["prefix_sha256"]), "Invalid or reordered PTY data")
                if cycle:
                    samples[arm].append(row)
        end = read(False)
        rebuilt = pss_summary(samples) if pss else summary(samples)
        require(end["records_sha256"] == series.hexdigest() and cli.encode(end["summary"]) == cli.encode(rebuilt) and
                end["end"]["time_ns"] > head["start"]["time_ns"] and not stream.read(1),
                "Changed records, summary or trailer")
        return head, rebuilt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, help="Check a saved series without launching a CLI")
    parser.add_argument("--pss", action="store_true",
                        help="Measure or audit CLI and helper PSS after screen recognition. Missing coverage exits 5.")
    for arm in cli.ARMS:
        parser.add_argument("--"+arm, type=Path, help="Path to trusted executable or staged Pi entrypoint")
    parser.add_argument("--node", type=Path, help="Node runtime with the staged Pi bundle")
    parser.add_argument("--cycles", "--rounds", type=int, help="Measured rounds, 1–4 for smoke or 10–500 in steps of 10")
    parser.add_argument("--out", type=Path, help="New JSONL file")
    args = parser.parse_args()
    paths = {arm: getattr(args, arm) for arm in cli.ARMS}
    if args.audit:
        if args.out or args.node or args.cycles is not None or any(paths.values()):
            parser.error("Use --audit FILE, optionally with --pss")
    else:
        if not (args.out and all(paths.values()) and cli.valid_cycles(args.cycles)):
            parser.error("Supply all five CLI paths, --cycles and --out FILE")
        require(os.uname().sysname == "Linux" and os.uname().machine == "x86_64", "Linux x86-64 only")
        paths = {arm: path.resolve(strict=True) for arm, path in paths.items()}
        with tempfile.TemporaryDirectory(prefix="bolt-screen-") as temp, args.out.open("xb") as stream:
            launcher = Path(temp)/"measure"
            flags = ["-DBOLT_SCREEN_PSS"] if args.pss else []
            before = pss_sources() if args.pss else None
            subprocess.run(["/usr/bin/g++", "-O2", "-std=c++23", *flags, SOURCE.resolve(), "-o", launcher, "-lutil"],
                           cwd=temp, env=cli.HOST_ENV, check=True, timeout=60)
            if args.pss:
                require(pss_sources() == before, "Changed sources while building the memory reader")
            profile(launcher.parent)
            benchmark(paths, args.node, args.cycles, launcher, stream, args.pss)
    head, results = (audit_pss if args.pss else audit)(args.audit or args.out)
    print(head["scope"])
    if args.pss:
        for arm, row in results.items():
            data = row["pss_kib"]
            measured = (f"PSS p50 / p95 {data['p50']:,} / {data['p95']:,} KiB" if data else "PSS unavailable")
            print(f"{arm:6} {row['kind']:16} {row['sampled']}/{head['cycles']} sampled   {measured}")
            if row["missing"]:
                reasons = [f"{k} {v}" for k, v in row["counts"].items() if v and k != "sampled"]
                print("       Missing " + ", ".join(reasons))
        if not all(row["complete"] for row in results.values()):
            raise SystemExit(5)
        return
    for arm, row in results.items():
        ns = row["screen_ns"] or row["diagnostic_ns"]
        kind = MARKERS[arm]["kind"] if row["screen_ns"] else "UI unavailable, diagnostic"
        print(f"{arm:6} {kind:26} n={ns['n']:3} p50 / p95 {ns['p50']/1e6:.3f} / {ns['p95']/1e6:.3f} ms"
              f"   wait4 RSS p50 {row['wait4_maxrss_kib']['p50']:,} KiB")


if __name__ == "__main__":
    main()
