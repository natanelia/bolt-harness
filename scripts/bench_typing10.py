#!/usr/bin/env python3
"""Paired Linux PTY benchmark. One direct launch per sample. No command is submitted."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import pty
import random
import re
import resource
import select
import subprocess
import sys
import tempfile
import termios
from time import monotonic_ns as now
import unicodedata

HERE = Path(__file__).resolve()
SCHEMA = "bolt.composer-speed/2"
CONTROL_SHA256 = "32743f7a5543e86037a1ee50c8d85c852771524986ae86a5d9d402ec4fc8451c"
ARMS = ("control", "candidate")
SIZES = ("80x24", "120x30", "40x12")
SEED = 952634
PASTE = b"\x1b[?2004h"
END = b"\x1b[?2004l"
PROMPT = PASTE + b"ask "
OLD = PROMPT + "› \r\x1b[6C".encode()
NEW = b"\r\x1b[3C"
PREFIX = dict(control="ask › ", candidate="│  ")
# No Enter or slash commands. Ctrl+D only follows a visibly clean Ctrl+U.
STEPS = (("first", b"Q", "Q"), ("append", b"7", "Q7"), ("backspace", b"\x7f", "Q"),
         ("retype", b"m", "Qm"), ("clear", b"\x15", ""))
IDLE_NS = 3_000_000
MAX_FRAME = 32 * 1024
TIMEOUT_NS = 5_000_000_000
CSI = re.compile(r"\x1b\[([0-9;?]*)([A-Za-z])")
FORBIDDEN = (b"\x1b[?104", b"\x1b[?47", b"\x1b[?100", b"\x1b[2J", b"\x1b[3J", b"\x1b]")
FIELDS = ("first_byte_ns", "ready_ns", "ready_bytes", "pss_ready_kib", "pss_edited_kib",
          "user_us", "system_us", "cpu_us", "observed_lifetime_ns", "memory_probe_ns",
          "idle_check_ns", "exit_ns", "exit_bytes", "edit_bytes", "total_bytes",
          *(name + tail for name, _, _ in STEPS for tail in ("_ns", "_bytes")))


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def safe(data):
    require(not any(marker in data for marker in FORBIDDEN), "Unexpected terminal control")


def image(data, size):
    """Interpret the editable area starting at bracketed paste enable, never the banner."""
    safe(data)
    require(data.count(PASTE) == 1 and END not in data, "Bad editor mode")
    try:
        text = data.partition(PASTE)[2].decode("utf-8")
    except UnicodeDecodeError as e:
        if e.reason == "unexpected end of data":
            return None
        raise ValueError("Invalid terminal encoding") from None
    width, height = map(int, size.split("x"))
    rows = [[" "] * width for _ in range(height)]
    row = col = i = 0
    visible = True
    while i < len(text):
        char = text[i]
        if char == "\x1b":
            token = CSI.match(text, i)
            if not token and re.fullmatch(r"\x1b(?:\[[0-9;?]*)?", text[i:]):
                return None
            require(token, "Unknown editor escape")
            arg, op = token.groups()
            i = token.end()
            if op == "m":
                require("?" not in arg and "8" not in arg.split(";"), "Unsupported text style")
                continue
            if arg == "?25" and op in "hl":
                visible = op == "h"
                continue
            require(not arg or (len(arg) <= 4 and arg.isdigit()), "Bad editor control")
            if op in "KJ":
                require(arg in ("", "0") or (op == "K" and arg == "2"), "Bad erase")
                start = 0 if arg == "2" else col
                rows[row][start:] = [" "] * (width - start)
                if op == "J":
                    for line in rows[row + 1:]:
                        line[:] = [" "] * width
            else:
                require(op in "ABCDG", "Unsupported cursor motion")
                n = int(arg or "1")
                require(n > 0, "Invalid motion")
                if op == "G":
                    col = n - 1
                else:
                    row += (int(op == "B") - int(op == "A")) * n
                    col += (int(op == "C") - int(op == "D")) * n
                require(col < width, "Caret past right edge")
        else:
            i += 1
            if char == "\r":
                col = 0
            elif char == "\n":
                row += 1
            elif char == "\b":
                col -= 1
            else:
                require(char.isprintable() and not unicodedata.combining(char)
                        and unicodedata.east_asian_width(char) not in "WF" and col < width,
                        "Unexpected cell width or wrap")
                rows[row][col] = char
                col += 1
        require(0 <= row < height and 0 <= col <= width, "Cursor escaped composer")
    return tuple("".join(line).rstrip() for line in rows), row, col, visible


def startup(data, arm, size):
    marker = OLD if arm == "control" else NEW
    if PASTE not in data or not data.endswith(marker):
        return None
    view = image(data, size)
    require(view, "Unfinished initial frame")
    rows, row, col, visible = view
    prefix = PREFIX[arm]
    require(visible and col == len(prefix) and rows[row].ljust(col).startswith(prefix),
            "Wrong initial prompt or cursor")
    if arm == "control":
        require(rows[row] == prefix.rstrip(), "Unexpected control draft")
    else:
        # The composer leaves the last screen column unused and caps its
        # outer edge at column 112. Do not count a partial box as ready.
        edge = min(int(size.split("x")[0]) - 1, 112)
        rule = "─" * (edge - 2)
        require(row == 1 and rows[0] == f"╭{rule}╮" and rows[3] == f"╰{rule}╯"
                and all(len(line) == edge and line.startswith(prefix) and line.endswith("│")
                        for line in rows[1:3])
                and rows[1][col:-1].strip() and rows[2][col:-1].strip() and rows[4].strip(),
                "Incomplete desktop composer")
    return view


def edited(data, arm, size, initial, draft):
    view = image(data, size)
    if not view:
        return False
    if not draft:
        return view == initial
    rows, row, col, visible = view
    if not visible or row != initial[1] or col != initial[2] + len(draft):
        return False
    expected = list(initial[0])
    text = PREFIX[arm] + draft
    if arm == "candidate":
        text = text.ljust(len(expected[row]) - 1) + "│"
    expected[row] = text
    return rows == tuple(expected)


def receive(fd, begin, done, phase):
    """Timestamp each read before parsing. A timeout is always a failed sample."""
    buf = bytearray()
    first = None
    while True:
        remaining = begin + TIMEOUT_NS - now()
        if remaining <= 0 or not select.select([fd], [], [], remaining / 1e9)[0]:
            raise TimeoutError(f"No complete {phase} frame")
        chunk = os.read(fd, 8192)
        at = now()
        require(chunk and at - begin <= TIMEOUT_NS, "Late or detached terminal")
        if first is None:
            first = at
        buf.extend(chunk)
        require(len(buf) <= MAX_FRAME, "Excess terminal output")
        safe(buf)
        if done(bytes(buf)) and not select.select([fd], [], [], 0)[0]:
            return bytes(buf), first - begin, at - begin


def memory(pid):
    text = Path(f"/proc/{pid}/smaps_rollup").read_text()
    pss = re.findall(r"^Pss:\s+(\d+) kB$", text, re.M)
    require(len(pss) == 1 and int(pss[0]) > 0, "Missing controller PSS")
    return int(pss[0])


def send(master, key):
    require(not select.select([master], [], [], 0)[0], "Late output between edits")
    begin = now()
    require(len(key) == 1 and os.write(master, key) == 1, "Short input")
    return begin


def clean(root):
    require(set(root.iterdir()) == {root / "home", root / "project"} and
            all(p.is_dir() and not p.is_symlink() and not any(p.iterdir()) for p in root.iterdir()),
            "Unexpected fixture change")


def exercise(exe, arm, root, size):
    clean(root)
    env = dict(HOME=str(root/"home"), TMPDIR=str(root), TERM="xterm-256color",
               LANG="C.UTF-8", PATH="")
    if "BOLT_MANAGED_POLICY" in os.environ:
        env["BOLT_MANAGED_POLICY"] = os.environ["BOLT_MANAGED_POLICY"]
    cols, rows = map(int, size.split("x"))
    master, slave = pty.openpty()
    proc = None
    try:
        termios.tcsetwinsize(slave, (rows, cols))
        original = termios.tcgetattr(slave)
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
        launch = now()
        proc = subprocess.Popen([exe], cwd=root/"project", env=env,
                                stdin=slave, stdout=slave, stderr=slave)
        data, first, ready = receive(master, launch, lambda b: startup(b, arm, size), "ready")
        initial = startup(data, arm, size)
        require(not termios.tcgetattr(slave)[3] & (termios.ECHO | termios.ICANON),
                "Terminal, rather than the editor, could echo input")
        row = dict(first_byte_ns=first, ready_ns=ready, ready_bytes=len(data),
                   ghost=bool(initial[0][initial[1]][initial[2]:].rstrip("│ ")))
        start = now()
        row["pss_ready_kib"] = memory(proc.pid)
        probes = now() - start
        for name, key, draft in STEPS:
            def matches(output, expected=draft):
                return edited(data + output, arm, size, initial, expected)
            start = send(master, key)
            delta, _, elapsed = receive(master, start, matches, name)
            row[name+"_ns"] = elapsed
            row[name+"_bytes"] = len(delta)
            data += delta
            if name == "retype":
                start = now()
                row["pss_edited_kib"] = memory(proc.pid)
                probes += now() - start
        row["memory_probe_ns"] = probes
        row["edit_bytes"] = len(data) - row["ready_bytes"]
        # Delayed-output guard is deliberately outside every key interval.
        start = now()
        require(not select.select([master], [], [], IDLE_NS / 1e9)[0], "Unexpected idle repaint")
        row["idle_check_ns"] = now() - start
        start = send(master, b"\x04")
        tail, _, _ = receive(master, start, lambda b: END in b, "exit")
        require(proc.wait(timeout=5) == 0, "Unexpected exit")
        stopped = now()
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        while select.select([master], [], [], 0)[0]:
            extra = os.read(master, 8192)
            require(extra and len(tail) + len(extra) <= MAX_FRAME, "Bad exit output")
            tail += extra
        safe(tail)
        require(tail.count(END) == 1 and PASTE not in tail and termios.tcgetattr(slave) == original,
                "Terminal settings or paste mode leaked")
        user = round((after.ru_utime - before.ru_utime) * 1e6)
        system = round((after.ru_stime - before.ru_stime) * 1e6)
        row.update(exit_bytes=len(tail), exit_ns=stopped-start, total_bytes=len(data)+len(tail),
                   observed_lifetime_ns=stopped-launch, user_us=user, system_us=system, cpu_us=user+system)
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        os.close(master)
        os.close(slave)
    clean(root)
    return row


def schedule(sizes, pairs):
    """One excluded pair per size, balanced shuffled launch order per geometry."""
    rng = random.Random(SEED)
    starts = {size: [n % 2 for n in range(pairs)] for size in sizes}
    for order in starts.values():
        rng.shuffle(order)
    for trial in range(pairs + 1):
        for size in rng.sample(sizes, len(sizes)):
            swap = trial and starts[size][trial-1]
            yield trial, size, list(reversed(ARMS)) if swap else list(ARMS)


def distribution(values):
    values = sorted(values)
    n = len(values)
    return dict(n=n, p50=values[(n-1)//2], p95=values[(95*n-1)//100], maximum=values[-1])


def check_row(row, arm):
    require(set(row) == {*FIELDS, "ghost"} and type(row["ghost"]) is bool
            and all(type(row[k]) is int and row[k] >= 0 for k in FIELDS),
            "Unexpected sample format")
    require(all(row[k] > 0 for k in FIELDS if k not in ("user_us", "system_us"))
            and row["cpu_us"] == row["user_us"] + row["system_us"]
            and row["edit_bytes"] == sum(row[name+"_bytes"] for name, _, _ in STEPS)
            and row["total_bytes"] == row["ready_bytes"] + row["edit_bytes"] + row["exit_bytes"]
            and row["first_byte_ns"] <= row["ready_ns"] <= TIMEOUT_NS
            and all(row[name+"_ns"] <= TIMEOUT_NS for name, _, _ in STEPS)
            and row["idle_check_ns"] >= IDLE_NS and row["observed_lifetime_ns"] >=
            sum(row[name+"_ns"] for name, _, _ in STEPS) + row["idle_check_ns"] +
            row["memory_probe_ns"] + row["ready_ns"] + row["exit_ns"], "Bad timings or counters")
    if arm == "control":
        require(not row["ghost"] and row["ready_bytes"] >= len(OLD), "Wrong control marker")
    else:
        require(row["ghost"] and row["ready_bytes"] >= len(NEW), "Wrong candidate marker")


def summarize(samples, sizes, pairs):
    require(len(samples) == (pairs+1)*len(sizes), "Missing samples")
    for item, (trial, size, order) in zip(samples, schedule(sizes, pairs), strict=True):
        require(set(item) == {"trial", "size", "order", "arms"} and type(item["trial"]) is int
                and (item["trial"], item["size"], item["order"]) == (trial, size, order)
                and item["arms"].keys() == set(ARMS), "Bad paired schedule")
        for arm in ARMS:
            check_row(item["arms"][arm], arm)
    result = {}
    for size in sizes:
        group = [item["arms"] for item in samples if item["size"] == size and item["trial"]]
        stats = result[size] = {}
        for arm in ARMS:
            ghosts = {pair[arm]["ghost"] for pair in group}
            require(len(ghosts) == 1, "Inconsistent empty composer")
            stats[arm] = {field: distribution(pair[arm][field] for pair in group) for field in FIELDS}
            stats[arm]["ghost"] = next(iter(ghosts))
        stats["paired_ratio"] = {field: distribution(pair["candidate"][field] /
                pair["control"][field] for pair in group) for field in FIELDS
                if field not in ("user_us", "system_us")}
    return result


def parameters(pairs, sizes):
    require(type(pairs) is int and 1 <= pairs <= 1000 and sizes and set(sizes) <= set(SIZES)
            and len(set(sizes)) == len(sizes), "Invalid geometry or count")
    return dict(pairs=pairs, pilot=pairs < 100, sizes=sizes, warmups_per_size=1, seed=SEED,
                ready_hex=dict(control=OLD.hex(), candidate=NEW.hex()), idle_ns=IDLE_NS,
                argv=[], term="xterm-256color", keys_hex=[key.hex() for _, key, _ in STEPS],
                close_hex="04", launches=(pairs+1)*2*len(sizes))


def machine():
    def optional(path):
        p = Path(path)
        return p.read_text().strip() if p.is_file() else None
    model = next((line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo")
                  .read_text().splitlines() if line.startswith("model name")), None)
    return dict(linux=platform.release(), arch=platform.machine(), python=platform.python_version(),
                cpu=model, affinity=sorted(os.sched_getaffinity(0)), load=list(os.getloadavg()),
                quota=optional("/sys/fs/cgroup/cpu.max"), pressure=optional("/proc/pressure/cpu"),
                managed_policy="BOLT_MANAGED_POLICY" in os.environ)


def verify(report):
    require(set(report) == {"schema", "driver", "sha256", "plan", "before", "after",
                            "samples", "summary"} and report["schema"] == SCHEMA
            and report["driver"] == digest(HERE), "Wrong driver or schema")
    ids = report["sha256"]
    require(set(ids) == set(ARMS) and ids["control"] == CONTROL_SHA256
            and re.fullmatch("[0-9a-f]{64}", ids["candidate"])
            and ids["candidate"] != ids["control"], "Wrong binaries")
    plan = report["plan"]
    require(encode(plan) == encode(parameters(plan["pairs"], plan["sizes"])), "Wrong plan")
    stats = summarize(report["samples"], plan["sizes"], plan["pairs"])
    require(encode(report["summary"]) == encode(stats), "Bad summary")
    return stats


def encode(data):
    return json.dumps(data, allow_nan=False, sort_keys=True, separators=(",", ":"))


def unique(fields):
    result = dict(fields)
    require(len(fields) == len(result), "Duplicate JSON field")
    return result


def run(paths, plan):
    require(sys.platform == "linux", "Requires Linux PSS counters")
    def identity():
        return {arm: digest(path) for arm, path in paths.items()}
    ids = identity()
    require(ids["control"] == CONTROL_SHA256 and ids["candidate"] != CONTROL_SHA256,
            "Choose the pinned alpha.9 binary and a different candidate")
    script = digest(HERE)
    before = machine()
    samples = []
    with tempfile.TemporaryDirectory(prefix="bolt-pty-") as folder:
        root = Path(folder).resolve()
        for name in ("home", "project"):
            (root/name).mkdir(mode=0o700)
        for trial, size, order in schedule(plan["sizes"], plan["pairs"]):
            arms = {}
            for arm in order:
                try:
                    arms[arm] = exercise(paths[arm], arm, root, size)
                    check_row(arms[arm], arm)
                except Exception as exc:
                    raise RuntimeError(f"Failed at pair {trial}, {size}, {arm}. No retry.") from exc
            samples.append(dict(trial=trial, size=size, order=order, arms=arms))
    after = machine()
    require(ids == identity() and digest(HERE) == script, "Input changed during trial")
    return dict(schema=SCHEMA, driver=script, sha256=ids, plan=plan, before=before, after=after,
                samples=samples, summary=summarize(samples, plan["sizes"], plan["pairs"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--control", type=Path, help="Pinned alpha.9 binary")
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--pairs", type=int, default=100, help="Per size. Values below 100 are pilots.")
    parser.add_argument("--sizes", nargs="+", choices=SIZES, default=list(SIZES))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--audit", type=Path)
    opts = parser.parse_args()
    if bool(opts.control) != bool(opts.candidate):
        parser.error("Provide both --control and --candidate to check binary hashes")
    if opts.audit:
        with opts.audit.open("rb") as f:
            raw = f.read(8_000_001)
        require(len(raw) <= 8_000_000, "Oversized report")
        report = json.loads(raw, object_pairs_hook=unique)
        checksum = report.pop("checksum")
        require(hashlib.sha256(encode(report).encode()).hexdigest() == checksum, "Damaged report")
        if opts.candidate:
            require(all(report["sha256"][arm] == digest(getattr(opts, arm)) for arm in ARMS),
                    "Binary hash mismatch")
    else:
        if not opts.candidate or opts.out.exists():
            parser.error("Choose --control, --candidate and a fresh --out file")
        plan = parameters(opts.pairs, opts.sizes)
        report = run({arm: getattr(opts, arm).resolve(strict=True) for arm in ARMS}, plan)
    stats = verify(report)
    if opts.out:
        checksum = hashlib.sha256(encode(report).encode()).hexdigest()
        with opts.out.open("x", encoding="utf-8") as stream:
            stream.write(encode(dict(report, checksum=checksum)) + "\n")
    for size, block in stats.items():
        for arm in ARMS:
            metrics = block[arm]
            def latency(key):
                return "/".join(f"{metrics[key][p]/1e6:.4f}" for p in ("p50", "p95"))
            print(f"{size} {arm} p50/p95 ms  ready {latency('ready_ns')}  "
                  f"first {latency('first_ns')}  append {latency('append_ns')}  "
                  f"retype {latency('retype_ns')}  PSS p50 {metrics['pss_ready_kib']['p50']} KiB  "
                  f"edit bytes p50 {metrics['edit_bytes']['p50']}")


if __name__ == "__main__":
    main()
