#!/usr/bin/env python3
"""Compare fresh Linux terminals through one checked read. No model, login or prior state."""
import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import random
import re
import shutil
import tempfile
from time import monotonic_ns

from bench_churn import ambient
from bench_layout import ARMS, BODY, consistent, snapshot
from bench_residency import FIELDS
from bench_tree import digest
from check_chat import receive, terminal
from check_port_safety import image, version
from compare import distribution, require

SCHEMA = "bolt.welcome/1"
CONTINUOUS = "bolt.welcome/2"
SEED = 695108
FORMS = {"bh": [], "chat": ["chat"], "tui": ["tui"]}
STAGES = ("prompt", "preview")
TIMINGS = ("start_ns", "grant_ns", "view_ns")
MEMORY = (*FIELDS, "fds", "threads", "approx_hwm_kib", "initial_pss", "text", "data", "other")
FILE = "fee.py"
# The control still writes the historical prompt. The current general
# PTY helper waits for bracketed paste without assuming a composer.
READY = b"\x1b[?2004hask " + "› \r\x1b[6C".encode()  # Wait through the final cursor move.
BANNER = b"\r\n  \x1b[1;36mBolt\x1b[0m   "
RELEASE = rb"[0-9][a-zA-Z0-9.+-]{0,63}"
MAX_RECORD = 64 * 1024


def order(cycles, copies):
    rng = random.Random(SEED)
    # Balance which build goes first for each command. Warmups stay outside
    # the balance, and the three commands are shuffled within each cycle.
    reverse = {form: [i % 2 for i in range(cycles)] for form in FORMS}
    for series in reverse.values():
        rng.shuffle(series)
    for cycle in range(cycles + 1):
        for form in rng.sample(list(FORMS), len(FORMS)):
            flip = reverse[form][cycle-1] if cycle else rng.randrange(2)
            for arm in (ARMS[::-1] if flip else ARMS):
                yield cycle, form, arm, cycle % copies


def expected(revision, release):
    settings = ("  Root       .\r\n"
                "  Provider   chatgpt  ·  default  ·  account quota may apply\r\n"
                "  Per task   600 s  ·  1024 MiB  ·  12 decisions  ·  4 edits\r\n"
                "  Help       auto\r\n")
    checks = "  Checks     None selected · /fix can only propose a patch\r\n"
    echo = "\r\x1b[J\x1b[?2004lask › "
    greeting = BANNER + (f"{release}   ·   private patches   ·   checkout untouched\r\n"
                         f"{settings}  No files selected. Start with /read PATH or /context DIR.\r\n"
                         f"{checks}  /help  commands    /find  local search    /fix  private edit    /exit  quit\r\n"
                         "  Enter  submit      Ctrl+J  newline        Ctrl+U  clear         Ctrl+C  stop\r\n").encode()
    grant = f"{echo}/read {FILE}\r\n{settings}  read       {FILE}\r\n{checks}".encode()
    result = (f"{echo}/view {FILE}\r\n"
              f"Local · {revision[:12]} · 1 files · {len(BODY)} bytes · 0 omitted · live, rechecked\r\n"
              f"{FILE} · byte 0 to {len(BODY)}\r\n").encode() + BODY.replace(b"\n", b"\r\n") + b"\r\n"
    return greeting + READY, grant + READY, result + READY


def transcript(parts):
    return hashlib.sha256(b"\0".join(parts)).hexdigest()


def send(fd, command):
    require(os.write(fd, command) == len(command), "Short terminal submission")


def read_prompt(fd):
    try:
        return receive(fd, READY)
    except TimeoutError:
        raise TimeoutError("Missing complete terminal prompt") from None


def check_start(greeting, revision):
    match = re.match(re.escape(BANNER) + b"(" + RELEASE + rb") ", greeting)
    require(match, "Missing interactive version")
    release = match[1].decode("ascii")
    wanted = expected(revision, release)
    require(greeting == wanted[0], "Unexpected startup settings or initial grants")
    return release, wanted


def visit(exe, home, form, revision, continuous=False):
    with terminal(exe, home, FORMS[form]) as (child, fd, start):
        greeting = read_prompt(fd)
        first = monotonic_ns()
        if continuous:
            # The only activity between complete prompts is a clock read
            # and submission of the next fixed local command.
            send(fd, b"/read fee.py\r")
            grant = read_prompt(fd)
            selected = monotonic_ns()
            send(fd, b"/view fee.py\r")
            result = read_prompt(fd)
            shown = monotonic_ns()
            preview = snapshot(child)
            release, wanted = check_start(greeting, revision)
            require(grant == wanted[1], "Expected exactly one read-only grant")
            metrics = dict(grant_ns=selected-first, view_ns=shown-selected, elapsed_ns=shown-start)
        else:
            # Disjoint clocks omit the prompt sample and reply validation.
            prompt = snapshot(child)
            release, wanted = check_start(greeting, revision)
            began = monotonic_ns()
            send(fd, b"/read fee.py\r")
            grant = read_prompt(fd)
            grant_ns = monotonic_ns() - began
            require(grant == wanted[1], "Expected exactly one read-only grant")
            began = monotonic_ns()
            send(fd, b"/view fee.py\r")
            result = read_prompt(fd)
            view_ns = monotonic_ns() - began
            preview = snapshot(child)
            metrics = dict(grant_ns=grant_ns, view_ns=view_ns, prompt=prompt)
        require(result == wanted[2], "Invalid revision, status or source bytes")
        send(fd, b"/exit\r")
    return dict(start_ns=first-start, preview=preview, **metrics,
                release=release, transcript=transcript((greeting, grant, result)))


def record(sink, row):
    data = json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"
    require(len(data) <= MAX_RECORD, "Measurement exceeds record limit")
    sink.write(data)
    sink.flush()


def home_identity(home):
    # Include the directory itself so a short-lived state directory also
    # invalidates the run. Exclude access times, which reads can update.
    return home.lstat().st_ctime_ns, image(home)


def host_info():
    host = os.uname()
    require(host.sysname == "Linux", "Terminal PSS measurements require Linux")
    cpu = next((s.split(":", 1)[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                if s.startswith("model name")), "unknown")
    quota = Path("/sys/fs/cgroup/cpu.max")
    return dict(platform=[host.sysname, host.release, host.machine], cpu=cpu,
                quota=quota.read_text().strip() if quota.is_file() else None)


def measure(executables, cycles, copies, root, output, continuous=False):
    host = host_info()
    home = root / "home"
    project = home / "project"
    project.mkdir(parents=True)
    (project / FILE).write_bytes(BODY)
    revision = version(project, [FILE])
    original = home_identity(home)
    hashes = {arm: digest(p) for arm, p in executables.items()}
    programs = {}
    for arm, exe in executables.items():
        for i in range(copies):
            path = root / f"{arm}-{i}"
            shutil.copyfile(exe, path)
            path.chmod(0o500)
            require(digest(path) == hashes[arm], "Executable copy differs")
            programs[arm, i] = path
    with output.open("xb") as sink:
        record(sink, dict(schema=CONTINUOUS if continuous else SCHEMA, seed=SEED,
                          cycles=cycles, copies=copies, forms=FORMS,
                          binaries=hashes, script=digest(Path(__file__)), revision=revision,
                          fixture=hashlib.sha256(BODY).hexdigest(), units="ns, KiB", before=ambient(), **host))
        for cycle, form, arm, copy in order(cycles, copies):
            data = visit(programs[arm, copy], home, form, revision, continuous)
            require(home_identity(home) == original, "Changed fixture or private state")
            record(sink, dict(cycle=cycle, form=form, arm=arm, copy=copy, **data))
        require(all(digest(path) == hashes[arm] for (arm, _), path in programs.items()),
                "Executable changed during trial")
        record(sink, dict(after=ambient(), revision=version(project, [FILE]), binaries=hashes))


def take(source):
    raw = source.readline(MAX_RECORD)
    require(raw.endswith(b"\n"), "Missing, truncated or oversized record")
    row = json.loads(raw)
    require(isinstance(row, dict), "Expected one record")
    return row


def valid_counts(cycles, copies):
    return type(cycles) is int and type(copies) is int and 1 <= cycles <= 500 and 1 <= copies <= min(cycles, 8)


def valid_snapshot(x):
    return (isinstance(x, dict) and set(x) == set(MEMORY)
            and all(type(x[k]) is int and x[k] >= 0 for k in MEMORY)
            and min(x[k] for k in ("Pss", "text", "data", "threads", "fds", "approx_hwm_kib")) > 0
            and consistent(x, True))


def fields(continuous):
    if continuous:
        return (*TIMINGS, "elapsed_ns"), ("preview",)
    return TIMINGS, STAGES


def audit(path, require_continuous=False):
    releases, samples = {}, defaultdict(list)
    with path.open("rb") as source:
        h = take(source)
        host = h.get("platform")
        continuous = h.get("schema") == CONTINUOUS
        require(continuous or not require_continuous, "Expected continuous wall measurements")
        times, stages = fields(continuous)
        require(h.get("schema") in (SCHEMA, CONTINUOUS) and h.get("seed") == SEED and h.get("forms") == FORMS
                and valid_counts(h.get("cycles"), h.get("copies")) and h.get("units") == "ns, KiB"
                and h.get("fixture") == hashlib.sha256(BODY).hexdigest()
                and isinstance(h.get("binaries"), dict) and set(h["binaries"]) == set(ARMS)
                and all(isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v)
                        for v in (h.get("script"), h.get("revision"), *h["binaries"].values()))
                and isinstance(host, list) and len(host) == 3 and host[0] == "Linux"
                and isinstance(h.get("before"), dict) and type(h["before"].get("time_ns")) is int,
                "Unexpected benchmark method or fixture")
        for cycle, form, arm, copy in order(h["cycles"], h["copies"]):
            row = take(source)
            require(set(row) == {"cycle", "form", "arm", "copy", "release", "transcript", *times, *stages}
                    and type(row.get("cycle")) is int and type(row.get("copy")) is int
                    and (row["cycle"], row.get("form"), row.get("arm"), row["copy"]) == (cycle, form, arm, copy),
                    "Missing or misattributed terminal")
            release = row.get("release")
            require(isinstance(release, str) and release.isascii() and re.fullmatch(RELEASE, release.encode())
                    and releases.setdefault(arm, release) == release
                    and row.get("transcript") == transcript(expected(h["revision"], release)),
                    "Unexpected grant, preview or release")
            require(all(type(row.get(k)) is int and row[k] > 0 for k in times)
                    and all(valid_snapshot(row.get(k)) for k in stages), "Invalid timing or process sample")
            if continuous:
                require(row["elapsed_ns"] == sum(row[k] for k in TIMINGS), "Inconsistent wall interval")
            if cycle:
                samples[form, arm].append(row)
        end = take(source)
        require(set(end) == {"after", "revision", "binaries"} and end["revision"] == h["revision"]
                and end["binaries"] == h["binaries"] and isinstance(end["after"], dict)
                and type(end["after"].get("time_ns")) is int and not source.read(1),
                "Incomplete or changed trial")
    return samples


def report(samples):
    continuous = "elapsed_ns" in samples["bh", "control"][0]
    times, stages = fields(continuous)
    if continuous:
        print("Continuous wall time from launch through the first checked preview")
    for form in FORMS:
        for arm in ARMS:
            rows = samples[form, arm]
            print(form, arm, "ns", {k: distribution(r[k] for r in rows) for k in times})
            for stage in stages:
                print(form, arm, stage, "medians",
                      {k: distribution(r[stage][k] for r in rows)["p50"]
                       for k in ("Pss", "Pss_File", "Pss_Anon", "fds", "threads")})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("control", nargs="?", type=Path)
    p.add_argument("trial", nargs="?", type=Path)
    p.add_argument("--cycles", type=int, help="Timed pairs per invocation, default 100")
    p.add_argument("--copies", type=int, help="Identical installs per binary, default 8 or number of pairs")
    p.add_argument("--continuous", action="store_true",
                   help="Measure launch through preview continuously. With --audit, require that format.")
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", type=Path)
    mode.add_argument("--out", type=Path)
    args = p.parse_args()
    if args.audit:
        if args.control or args.trial or args.copies is not None or args.cycles is not None:
            p.error("Use --audit FILE with optional --continuous")
        return report(audit(args.audit, require_continuous=args.continuous))
    cycles = 100 if args.cycles is None else args.cycles
    copies = min(cycles, 8) if args.copies is None else args.copies
    if not (__debug__ and args.control and args.trial and valid_counts(cycles, copies)):
        p.error("Use CONTROL TRIAL --out FILE with 1–500 cycles and 1–8 copies, assertions enabled")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="bolt-welcome-") as root:
        measure({arm: getattr(args, arm).resolve(strict=True) for arm in ARMS},
                cycles, copies, Path(root), args.out, continuous=args.continuous)
    report(audit(args.out))


if __name__ == "__main__":
    main()
