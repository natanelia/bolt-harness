#!/usr/bin/env python3
"""Pair two Bolt terminals with bare four-worker rg. No account, network or inference."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1] / "dispatch"))
import measure as lab
from measure import chat, cli, digest, fingerprint, require, COUNT, KIB

SCHEMA = "bolt.search-readback/1"
TOOLS = ("before", "after", "rg")
ARMS = (*TOOLS, *("cli_" + k for k in TOOLS))
BYTES = KIB * 1024


def order(seed, n):
    require(type(n) is int and 1 <= n <= 500 and type(seed) is int, "Invalid comparison size")
    rng = random.Random(seed)
    return [(i, a) for i in range(n + 1) for a in rng.sample(ARMS, len(ARMS))]


def identity(binary, folder, env, rg):
    args, _, check, _ = cli.want("tree", {"rg": rg}, folder.parent / "state", folder)
    output = subprocess.run([binary, *args, "--parallel"], env=env, cwd=folder, capture_output=True,
                            stdin=subprocess.DEVNULL, timeout=15, check=True)
    require(not output.stderr, "Unexpected diagnostic")
    row = check(output.stdout)
    extra = row["parallel"]
    require(extra == dict(readers=extra["readers"], observed_files=COUNT, rechecked_files=COUNT)
            and extra["readers"] in (3, 4), "Both complete reads are required")
    return row["revision"], extra["readers"]


def methods():
    return {**lab.methods(), HERE.name: digest(HERE), cli.LAUNCHER.name: digest(cli.LAUNCHER)}


def second():
    # Independent terms for a new lookup against the same live selection.
    terms = {}
    lines = BYTES // chat.WIDTH
    for i in (12, lines - 2, lines // 3):
        file, line = divmod(i - 1, lines // COUNT)
        text = chat.source(i).removeprefix("export const ").removesuffix("\n")
        terms[f"value{i:08d}"] = (chat.name(file, COUNT), line+1, line*chat.WIDTH+13, text)
    terms["another_absent"] = None
    return terms


def reply(n, rev, terms):
    cmd = "/find-all --parallel " + json.dumps(list(terms))
    output = (f"{cmd}\r\nLocal · {rev[:12]} · {COUNT} files · {BYTES} bytes · 0 omitted · live, rechecked\r\n"
              f"{n} concurrent readers · {COUNT} files searched · 0 rechecked in parallel\r\n")
    return (cmd+"\r").encode(), output.encode() + chat.reference(terms, terms) + chat.PLAIN


def follow(session, readers, terms, rev):
    cmd, expected = reply(readers, rev, terms)
    proc, fd, cid = session
    previous = chat.read_chars(proc)
    cpu = time.clock_gettime_ns(cid)
    start = time.monotonic_ns()
    require(os.write(fd, cmd) == len(cmd), "Short follow-up")
    output = chat.receive(fd, chat.PLAIN, 15)
    elapsed = time.monotonic_ns() - start
    used = time.clock_gettime_ns(cid) - cpu
    reads = chat.read_chars(proc) - previous
    require(output == expected and BYTES <= reads < 2*BYTES, "Missing fully reread follow-up")
    return dict(ns=elapsed, cpu_ns=used, reads=reads, output=hashlib.sha256(output).hexdigest())


def spawn(launcher, binary, args, folder, env, verify, count, rev):
    cmd = args if binary is None else [binary, *args, "--parallel"]
    p = subprocess.run([launcher, *cmd], cwd=folder, env=env, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=20, check=True)
    row = json.loads(p.stderr)
    result = verify(p.stdout)
    if binary:
        require(result["parallel"] == lab.parallel.counters(COUNT, count) and result["revision"] == rev,
                "Incomplete or inconsistent fresh process")
        row.update(observe_us=result["observed_us"], verify_us=result["recheck_us"],
                   revision=result["revision"], dispatch=result["parallel"])
    else:
        prefix = str(folder)+"/"
        row["output"] = chat.locations_digest(chat.read_rg(p.stdout.replace(prefix, "")))
    row["ns"] = row.pop("wall_ns")
    return row


def collect(root, args, emit):
    folder = root / "project"
    folder.mkdir()
    home = root / "home"
    home.mkdir()
    env = dict(chat.clean_env(home), TMPDIR=str(root))
    binaries = dict(before=args.before.resolve(strict=True), after=args.after.resolve(strict=True),
                    rg=Path(shutil.which("rg", path=env["PATH"])).resolve(strict=True))
    labels = {k: lab.describe(p, env, root) for k, p in binaries.items()}
    content = chat.fixture(KIB, COUNT, folder)
    stamp = fingerprint(folder)
    launcher = root / "measure"
    subprocess.run(["g++", "-std=c++23", "-O2", cli.LAUNCHER, "-o", launcher], check=True, timeout=60)
    base, rg, check, compare = cli.want("tree", binaries, root / "state", folder)
    other = second()
    terms = chat.targets(KIB, COUNT)
    rev = lab.release_identity(binaries["before"], folder, binaries, env)
    readers = {}
    sessions = {}
    with ExitStack() as stack:
        for label in ("before", "after"):
            binary = binaries[label]
            actual, readers[label] = identity(binary, folder, env, binaries["rg"])
            require(actual == rev, "Full content revision differs from the serial reader")
            proc, fd, _ = stack.enter_context(chat.terminal(binary, root, ["chat", "-p", "--state", root/"state"]))
            chat.receive(fd, chat.PLAIN)
            sessions[label] = (proc, fd, lab.cpu_clock(proc))
        emit(dict(schema=SCHEMA, rounds=args.rounds, seed=args.seed, readers=readers, revision=rev,
                  drivers=methods(), binaries=labels, input=content, files=COUNT, kib=KIB,
                  filesystem=subprocess.check_output(["stat", "-fc", "%T", root], text=True).strip(),
                  python=platform.python_version(),
                  cpu=next(line.split(": ", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                           if line.startswith("model name")), affinity=sorted(os.sched_getaffinity(0)),
                  quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(), kernel=platform.release(),
                  architecture=platform.machine(), pressure=lab.environment()))
        for i, arm in order(args.seed, args.rounds):
            if arm.startswith("cli_"):
                tool = arm[4:]
                if tool == "rg":
                    row = spawn(launcher, None, rg, folder, env, compare, 0, rev)
                else:
                    row = spawn(launcher, binaries[tool], base, folder, env, check, readers[tool], rev)
            elif arm == "rg":
                row = chat.search(binaries[arm], None, folder, env, "rg4", COUNT, terms)
                row["next"] = chat.search(binaries[arm], None, folder, env, "rg4", COUNT, other)
            else:
                row = lab.lookup(sessions[arm], readers[arm], terms, rev)
                row["next"] = follow(sessions[arm], readers[arm], other, rev)
                require(row["reads"] >= 2 * BYTES, "Incomplete content read")
            emit(dict(trial=i, arm=arm, **row))
        for _, fd, _ in sessions.values():
            os.write(fd, b"/exit\r")
    require(fingerprint(folder) == stamp and not (root / "state").exists()
            and all(digest(v) == labels[k]["sha256"] for k, v in binaries.items()), "Input or executable changed")
    return lab.parallel.check_edges(binaries["after"], readers["after"], folder, env, rev)


def report(data):
    require(len(data) < 2**21 and data.endswith(b"\n"), "Truncated or oversized comparison")
    lines = data.splitlines(keepends=True)
    head, *rows, last = map(json.loads, lines)
    require(last["digest"] == hashlib.sha256(b"".join(lines[:-1])).hexdigest()
            and last["controls"] == lab.parallel.CHECKS and head["drivers"] == methods() and head["schema"] == SCHEMA
            and head["input"] == chat.fixture(KIB, COUNT) and head["files"] == COUNT and head["kib"] == KIB
            and re.fullmatch("[0-9a-f]{64}", head["revision"]), "Changed study or fixture")
    n = head["rounds"]
    require([(r["trial"], r["arm"]) for r in rows] == order(head["seed"], n), "Missing or reordered trial")
    hashes = lab.outputs({k: (k, v) for k, v in head["readers"].items()}, head["revision"])
    require(head["readers"] == {"before": 3, "after": 4}, "Unexpected reader allocation")
    following = second()
    replies = {k: hashlib.sha256(reply(n, head["revision"], following)[1]).hexdigest()
               for k, n in head["readers"].items()}
    replies["rg"] = chat.locations_digest(sorted((k, *v[:3]) for k, v in following.items() if v))
    grouped = {k: [] for k in (*ARMS, *("next_" + k for k in TOOLS))}
    for row in rows:
        k = row["arm"]
        require(type(row["ns"]) is int and row["ns"] > 0, "Invalid duration")
        if k.startswith("cli_"):
            tool = k[4:]
            require(row["cpu_us"] > 0 and row["maxrss_kib"] > 0, "Missing child metrics")
            if tool == "rg":
                require(row["output"] == hashes["rg4"], "Incorrect rg response")
            else:
                require(row["revision"] == head["revision"] and row["observe_us"] > 0 and row["verify_us"] > 0
                        and row["dispatch"] == lab.parallel.counters(COUNT, head["readers"][tool]), "Invalid walks")
        else:
            require(row["output"] == hashes["rg4" if k == "rg" else k]
                    and row["next"]["output"] == replies[k] and row["next"]["ns"] > 0, "Incorrect terminal response")
            if k != "rg":
                require(row["reads"] >= 2 * BYTES and BYTES <= row["next"]["reads"] < BYTES * 2
                        and row["cpu_ns"] > 0 and row["next"]["cpu_ns"] > 0
                        and row["process"]["Pss"] > 0, "Missing full content reads")
            if row["trial"]:
                grouped["next_" + k].append(row["next"])
        if row["trial"]:
            grouped[k].append(row)

    def pair(vals, divisor):
        return [round(v/divisor, 3) for v in (statistics.median(vals), sorted(vals)[(95*n-1)//100])]

    out = dict(rounds=n)
    for k, group in grouped.items():
        out[k] = dict(wall_ms=pair([r["ns"] for r in group], 1e6))
        for f, key, div in (("cpu_ns", "cpu_ms", 1e6), ("cpu_us", "cpu_ms", 1000), ("observe_us", "first_ms", 1000),
                            ("verify_us", "recheck_ms", 1000), ("maxrss_kib", "peak_kib", 1)):
            if f in group[0]:
                out[k][key] = pair([r[f] for r in group], div)
        if "process" in group[0]:
            out[k].update(pss_kib=pair([r["process"]["Pss"] for r in group], 1),
                          hwm_kib=max(r["process"]["approx_hwm_kib"] for r in group))
        if k.endswith("after"):
            for tool in ("before", "rg"):
                baseline = grouped[k.removesuffix("after") + tool]
                ratios = [a["ns"]/b["ns"] for a, b in zip(group, baseline, strict=True)]
                out[k]["vs_"+tool] = dict(median=round(statistics.median(ratios), 4), wins=sum(x < 1 for x in ratios))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--audit", type=Path)
    parser.add_argument("--before", type=Path)
    parser.add_argument("--after", type=Path)
    parser.add_argument("--rounds", type=int, default=100)
    parser.add_argument("--seed", type=int, default=194501)
    args = parser.parse_args()
    if args.out:
        require(args.before and args.after, "Both binaries required")
        os.umask(0o077)
        with args.out.open("xb") as stream, tempfile.TemporaryDirectory() as path:
            chain = hashlib.sha256()

            def emit(row):
                data = lab.wire(row)
                chain.update(data)
                stream.write(data)
                stream.flush()
            controls = collect(Path(path), args, emit)
            emit(dict(digest=chain.hexdigest(), controls=controls, pressure=lab.environment()))
    with (args.out or args.audit).open("rb") as stream:
        print(json.dumps(report(stream.read(2**21)), indent=2))


if __name__ == "__main__":
    main()
