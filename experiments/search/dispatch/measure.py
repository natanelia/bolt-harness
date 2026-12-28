#!/usr/bin/env python3
"""Warm Linux PTYs, four literals on 8,192 tiny files. No inference, credentials or user code."""
import argparse
from contextlib import ExitStack
import ctypes
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve()
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
import bench_find_all as chat
import bench_8192 as cli
import bench_parallel_search as parallel
from bench_tree import describe, digest, fingerprint
from compare import distribution, environment, require

BASE = "486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10"
REF = {"codex": "b8c20a7af7f4608bd02dea61981fa42de10e49101ae19bfa9bff1ed6bc400ec0",
       "rg": "e62198eb19b136b88c330af83647b5a962cb99b6b1f066758568f12de1974849"}
SCHEMA = "bolt.reader-study/1"
KIB, COUNT = 4096, 8192
SCRIPTS = ("bench_find_all", "bench_tree", "bench_8192", "bench_parallel_search", "check_chat",
           "compare", "search_fixtures", "search_codex", "search_sessions", "bench_lookups", "bench_churn",
           "bench_more", "bench_ranges", "bench_residency", "check_codex", "check_evidence", "citation_pairs",
           "compare_codex", "compare_files", "compare_releases", "measure_cli", "measure_transports")


def methods():
    return {p.name: digest(p) for p in (HERE, *(ROOT / "scripts" / (k + ".py") for k in SCRIPTS))}


def wire(x):
    return (json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def arms(trials):
    require(trials.get("release") == 3 and 1 < len(trials) <= 9, "Expected a release and up to eight candidates")
    orders = {}
    for name, n in sorted(trials.items()):
        require(re.fullmatch("[a-z][a-z0-9]{1,23}", name) and name not in ("rg", "codex")
                and type(n) is int and n in (3, 4), "Unexpected treatment")
        orders[name + "-single"] = (name, 0)
        orders[name + "-parallel"] = (name, n)
    return orders


def schedule(names, seed, rounds):
    rng = random.Random(seed)
    for index in range(rounds + 1):
        yield index, rng.sample([*names, "rg4", "codex4"], len(names) + 2)


def cpu_clock(proc):
    # POSIX process clock covers joined threads, including the short-lived readers.
    cid = ctypes.c_int()
    call = ctypes.CDLL(None).clock_getcpuclockid
    call.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
    require(call(proc.pid, ctypes.byref(cid)) == 0, "No process-wide CPU timer")
    return cid.value


def lookup(session, readers, terms, rev):
    proc, fd, clock = session

    def submit(cmd):
        raw = (cmd + "\r").encode()
        start = time.monotonic_ns()
        require(os.write(fd, raw) == len(raw), "Short submission")
        reply = chat.receive(fd, chat.PLAIN, 15)
        return reply, time.monotonic_ns() - start

    require(b"selection cleared" in submit("/clear")[0]
            and b"read tree" in submit("/context .")[0], "Old observation survived reset")
    command = ("/find-all --parallel " if readers else "/find-all ") + json.dumps(list(terms))
    previous = chat.read_chars(proc)
    before = time.clock_gettime_ns(clock)
    reply, duration = submit(command)
    cpu = time.clock_gettime_ns(clock) - before
    volume = chat.read_chars(proc) - previous
    expected = (command + "\r\n" + f"Local · {rev[:12]} · {COUNT} files · {KIB*1024} bytes · 0 omitted · "
                "live, rechecked\r\n").encode()
    if readers:
        expected += f"{readers} concurrent readers · {COUNT} files searched · {COUNT} rechecked in parallel\r\n".encode()
    require(reply == expected + chat.reference(terms, terms) + chat.PLAIN, "Count, order, revision or excerpt changed")
    return dict(ns=duration, cpu_ns=cpu, reads=volume, output=sha256(reply).hexdigest(),
                process=chat.child_snapshot(proc))


def release_identity(binary, project, tools, env):
    args, _, check, _ = cli.want("tree", tools, project.parent / "state", project)
    out = subprocess.run([binary, *args], cwd=project, stdin=subprocess.DEVNULL, env=env,
                         text=True, capture_output=True, timeout=15, check=True)
    require(not out.stderr, "Unexpected diagnostic")
    return check(out.stdout)["revision"]


def measure(args, root, emit):
    project, home = root / "project", root / "home"
    project.mkdir()
    home.mkdir()
    env = dict(chat.clean_env(home), CODEX_HOME=str(home))
    files = dict(codex=args.codex.resolve(strict=True),
                 rg=Path(shutil.which("rg", path=env["PATH"])).resolve(strict=True),
                 release=args.release.resolve(strict=True))
    for label, pin in dict(REF, release=BASE).items():
        require(digest(files[label]) == pin, "Wrong " + label + " build")
    trials = {"release": 3}
    for name, count, file in args.reader:
        require(name not in files, "Repeated treatment")
        trials[name] = int(count)
        files[name] = Path(file).resolve(strict=True)
    order = arms(trials)
    labels = {k: describe(p, env, root) for k, p in files.items()}
    content = chat.fixture(KIB, COUNT, project)
    fid = fingerprint(project)
    terms = chat.targets(KIB, COUNT)
    rev = release_identity(files["release"], project, files, env)
    for key in trials:
        require(release_identity(files[key], project, files, env) == rev, "Full selection identity changed")
    headers = methods()
    with ExitStack() as stack:
        live, start = stack.enter_context(chat.executor(files, project, env))
        opened = {}
        boot = {"codex4": start}
        for name, (label, _) in order.items():
            # Distinct inodes prevent the other measurement process from
            # taking a share of this arm's mapped executable pages.
            binary = root / name / "bh"
            binary.parent.mkdir()
            shutil.copyfile(files[label], binary)
            binary.chmod(0o700)
            require(digest(binary) == labels[label]["sha256"], "Copied app changed")
            p, fd, t = stack.enter_context(chat.terminal(binary, root,
                                          ["chat", "-p", "--state", binary.parent / "private"]))
            chat.receive(fd, chat.PLAIN)
            boot[name] = time.monotonic_ns() - t
            opened[name] = p, fd, cpu_clock(p)
        emit(dict(schema=SCHEMA, drivers=headers, binaries=labels, content=content, revision=rev, tree=fid, trials=trials,
                  rounds=args.rounds, seed=args.seed, python=platform.python_version(), kernel=platform.release(),
                  path_type=subprocess.check_output(["stat", "-fc", "%T", project], text=True).strip(),
                  cpu=next(s.split(":", 1)[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                           if s.startswith("model name")), arch=platform.machine(),
                  quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                  cpus=sorted(os.sched_getaffinity(0)), ready_ns=boot, before=environment()))
        for index, sequence in schedule(order, args.seed, args.rounds):
            samples = {}
            for name in sequence:
                if name in order:
                    samples[name] = lookup(opened[name], order[name][1], terms, rev)
                else:
                    samples[name] = chat.search(files["rg"], live, project, env, name, COUNT, terms)
            emit(dict(trial=index, order=sequence, samples=samples))
            if index % 20 == 0:
                print("Checked", index, "of", args.rounds, file=sys.stderr, flush=True)
        for _, fd, _ in opened.values():
            require(os.write(fd, b"/exit\r") == 6, "Short exit")
    require(all(not os.path.lexists(root / name / "private") for name in order)
            and fingerprint(project) == fid, "A search changed the workload")
    checks = {}
    for name, count in trials.items():
        checks[name] = parallel.check_edges(files[name], count, project, env, rev)
        require(fingerprint(project) == fid, "Tree was not restored")
    require(headers == methods() and all(digest(p) == labels[k]["sha256"] for k, p in files.items()),
            "Method or binary changed")
    emit(dict(tree=fid, after=environment(), checks=checks))


def outputs(order, rev):
    terms = chat.targets(KIB, COUNT)
    rg = chat.locations_digest(sorted((k, *v[:3]) for k, v in terms.items() if v))
    hashes = {"rg4": rg, "codex4": rg}
    for name, (_, n) in order.items():
        cmd = ("/find-all --parallel " if n else "/find-all ") + json.dumps(list(terms))
        banner = f"Local · {rev[:12]} · {COUNT} files · {KIB*1024} bytes · 0 omitted · live, rechecked\r\n"
        if n:
            banner += f"{n} concurrent readers · {COUNT} files searched · {COUNT} rechecked in parallel\r\n"
        hashes[name] = sha256((cmd + "\r\n" + banner).encode() + chat.reference(terms, terms) + chat.PLAIN).hexdigest()
    return hashes


def positive(x):
    return type(x) is int and x > 0


def replay(stream):
    try:
        return validated(stream)
    except (KeyError, IndexError, TypeError, AttributeError) as error:
        raise ValueError("Malformed capture") from error


def validated(stream):
    chain = sha256()

    def take(seal=False):
        line = stream.readline(65537)
        require(0 < len(line) <= 65536, "Missing or oversized row")
        item = json.loads(line)
        require(wire(item) == line, "Ambiguous data")
        if not seal:
            chain.update(line)
        return item

    header = take()
    trials = header["trials"]
    order = arms(trials)
    require(header["schema"] == SCHEMA and header["drivers"] == methods()
            and 1 <= header["rounds"] <= 500 and positive(header["rounds"]) and positive(header["seed"])
            and re.fullmatch("[0-9a-f]{64}", header["revision"]) and re.fullmatch("[0-9a-f]{64}", header["tree"])
            and header["content"] == chat.fixture(KIB, COUNT) and header["arch"] == "x86_64"
            and all(isinstance(header[k], str) and header[k]
                    for k in ("quota", "kernel", "path_type", "python", "cpu"))
            and len(header["cpus"]) == 4 and sorted(set(header["cpus"])) == header["cpus"]
            and all(type(i) is int and i >= 0 for i in header["cpus"])
            and set(header["ready_ns"]) == {"codex4", *order}
            and all(positive(n) for n in header["ready_ns"].values()), "Bad setup")
    binaries = header["binaries"]
    require(set(binaries) == {"rg", "codex", *trials}
            and all(re.fullmatch("[0-9a-f]{64}", b["sha256"]) for b in binaries.values())
            and all(binaries[k]["sha256"] == v for k, v in dict(REF, release=BASE).items()),
            "Different controls")
    expected = outputs(order, header["revision"])
    observations = {k: [] for k in expected}
    for index, sequence in schedule(order, header["seed"], header["rounds"]):
        trial = take()
        require(set(trial) == {"trial", "order", "samples"} and type(trial["trial"]) is int
                and trial["trial"] == index and trial["order"] == sequence
                and trial["samples"].keys() == observations.keys(), "Missing, shifted or extra trial")
        for key, sample in trial["samples"].items():
            require(positive(sample["ns"]) and sample["output"] == expected[key], "Wrong answer or duration")
            if key in order:
                state = sample["process"]
                require(set(sample) == {"output", "ns", "cpu_ns", "reads", "process"}
                        and positive(sample["cpu_ns"]) and positive(sample["reads"]) and sample["reads"] >= KIB * 2048
                        and all(positive(state[k]) for k in ("threads", "fds", "approx_hwm_kib", "Pss", "Rss"))
                        and state["Pss"] <= state["Rss"]
                        and type(state["SwapPss"]) is int and state["SwapPss"] == 0, "Missing CPU, file reads, or memory")
            else:
                require(set(sample) == {"ns", "output"}, "Unexpected reference counters")
            if index:
                observations[key].append(sample)
    last = take()
    require("after" in last and last["tree"] == header["tree"]
            and wire(last["checks"]) == wire(dict.fromkeys(trials, parallel.CHECKS)), "Missing failure controls")
    require(take(True) == {"sha256": chain.hexdigest()} and not stream.read(1), "Missing seal or trailing data")
    return header, observations


def report(rows):
    def field(items, k, factor):
        d = distribution([v[k] / factor for v in items])
        return [round(d[q], 4) for q in ("p50", "p95")]

    data = {}
    for name, items in rows.items():
        values = dict(n=len(items), wall_ms=field(items, "ns", 1e6))
        for against in ("release-single", "release-parallel", "codex4"):
            pairs = [a["ns"] / b["ns"] for a, b in zip(items, rows[against], strict=True)]
            values[against] = [sum(x < 1 for x in pairs), round(distribution(pairs)["p50"], 5)]
        if "process" in items[0]:
            values.update(cpu_ms=field(items, "cpu_ns", 1e6),
                          pss_kib=field([r["process"] for r in items], "Pss", 1),
                          approximate_peak_kib=max(r["process"]["approx_hwm_kib"] for r in items))
        data[name] = values
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--audit", type=Path)
    group.add_argument("--capture", type=Path)
    parser.add_argument("--release", type=Path)
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--reader", action="append", nargs=3, metavar=("LABEL", "COUNT", "EXECUTABLE"))
    parser.add_argument("--rounds", type=int, default=100)
    parser.add_argument("--seed", type=int, default=179313)
    args = parser.parse_args()
    if args.capture:
        require(args.release and args.codex and args.reader and 1 <= args.rounds <= 500 and args.seed > 0
                and len(os.sched_getaffinity(0)) == 4 and __debug__, "Supply trusted inputs and select four CPUs")
        os.umask(0o077)
        with args.capture.open("xb") as out, tempfile.TemporaryDirectory(prefix="bh-scans-") as tmp:
            chain = sha256()

            def emit(value):
                raw = wire(value)
                require(out.write(raw) == len(raw), "Short record")
                out.flush()
                chain.update(raw)

            measure(args, Path(tmp).resolve(), emit)
            emit(dict(sha256=chain.hexdigest()))
    with (args.audit or args.capture).open("rb") as raw:
        header, rows = replay(raw)
    print(json.dumps(report(rows), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
