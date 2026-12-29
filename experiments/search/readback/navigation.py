#!/usr/bin/env python3
"""Interleave one-pass navigation, full verification and bare rg in fresh and warm clients."""
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import compare_readback as prior
from compare_readback import BYTES, COUNT, KIB, chat, cli, digest, fingerprint, lab, require

SCHEMA = "bolt.navigation/1"
N = 100
SEED = 204516
KEYS = ["checked", "live", "rg", "cli_checked", "cli_live", "cli_rg"]


def plan():
    rng = random.Random(SEED)
    return [(i, k) for i in range(N+1) for k in rng.sample(KEYS, len(KEYS))]


def methods():
    return {**prior.methods(), HERE.name: digest(HERE)}


def display():
    terms = chat.targets(KIB, COUNT)
    cmd = "/find-all --live " + json.dumps(list(terms))
    response = (f"{cmd}\r\nLive · {COUNT} files · {BYTES} bytes · 0 omitted · single pass, no revision\r\n"
                f"4 concurrent readers · {COUNT} files searched\r\n").encode()
    return (cmd + "\r").encode(), response + chat.reference(terms, terms) + chat.PLAIN


def live(session):
    p, fd, cid = session
    for command, needle in [(b"/clear\r", b"selection cleared"), (b"/context .\r", b"read tree")]:
        os.write(fd, command)
        require(needle in chat.receive(fd, chat.PLAIN), "Missing fresh selection")
    cmd, expected = display()
    previous = chat.read_chars(p)
    cpu = time.clock_gettime_ns(cid)
    start = time.monotonic_ns()
    require(os.write(fd, cmd) == len(cmd), "Incomplete navigation request")
    reply = chat.receive(fd, chat.PLAIN, 15)
    elapsed = time.monotonic_ns() - start
    used = time.clock_gettime_ns(cid) - cpu
    reads = chat.read_chars(p) - previous
    require(reply == expected and BYTES <= reads < 2 * BYTES, "Incorrect navigation response")
    return dict(ns=elapsed, cpu_ns=used, reads=reads, output=hashlib.sha256(reply).hexdigest(),
                process=chat.child_snapshot(p))


def collect(root, bolt, emit):
    folder = root/"project"
    home = root/"home"
    folder.mkdir()
    home.mkdir()
    env = dict(chat.clean_env(home), TMPDIR=str(root))
    tools = dict(bolt=bolt, rg=Path(shutil.which("rg", path=env["PATH"])).resolve(strict=True))
    labels = {k: lab.describe(p, env, root) for k, p in tools.items()}
    launcher = root/"measure"
    subprocess.run(["g++", "-std=c++23", "-O2", cli.LAUNCHER, "-o", launcher], check=True, timeout=60)
    content = chat.fixture(KIB, COUNT, folder)
    terms = chat.targets(KIB, COUNT)
    stamp = fingerprint(folder)
    rev = lab.release_identity(bolt, folder, tools, env)
    base, rg, check, compare = cli.want("tree", tools, root/"state", folder)
    require(prior.identity(bolt, folder, env, tools["rg"]) == (rev, 4), "Mismatched checked search")
    output = subprocess.check_output([bolt, *base], cwd=folder, env=env, timeout=15)
    ordinary = check(output)
    expected = {k: ordinary[k] for k in ("scope", "directory", "files", "bytes", "omitted", "model_calls",
                                        "host_changes", "results")}
    expected.update(schema="bolt.live-search/1", view="live, single pass", recheck_us=0,
                    parallel=dict(readers=4, observed_files=COUNT, rechecked_files=0))

    with chat.terminal(bolt, root, ["chat", "-p", "--state", root/"state"]) as (proc, fd, _):
        chat.receive(fd, chat.PLAIN)
        session = proc, fd, lab.cpu_clock(proc)
        emit(dict(schema=SCHEMA, rounds=N, seed=SEED, revision=rev, binaries=labels, drivers=methods(),
                  files=COUNT, kib=KIB, input=content, architecture=platform.machine(), kernel=platform.release(),
                  python=platform.python_version(), quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                  cpu=next(s.split(": ",1)[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                           if s.startswith("model name")), affinity=sorted(os.sched_getaffinity(0)),
                  filesystem=subprocess.check_output(["stat","-fc","%T",root], text=True).strip(),
                  pressure=lab.environment()))
        for i, arm in plan():
            if arm == "live":
                row = live(session)
            elif arm == "checked":
                row = lab.lookup(session, 4, terms, rev)
            elif arm == "rg":
                row = chat.search(tools["rg"], None, folder, env, "rg4", COUNT, terms)
            elif arm == "cli_checked":
                row = prior.spawn(launcher, bolt, base, folder, env, check, 4, rev)
            elif arm == "cli_rg":
                row = prior.spawn(launcher, None, rg, folder, env, compare, 0, rev)
            else:
                result = subprocess.run([launcher, bolt, *base, "--live", "--parallel"], env=env, cwd=folder,
                                        stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=20)
                event = json.loads(result.stdout)
                row = json.loads(result.stderr)
                row["ns"] = row.pop("wall_ns")
                row["observe_us"] = event["result"].pop("observed_us")
                require(event["event"] == "terminal" and event["status"] == "answered" and event["exit"] == 0
                        and event["result"] == expected, "Live CLI changed hits or claimed verification")
                row["output"] = hashlib.sha256(lab.wire(event["result"]["results"])).hexdigest()
            emit(dict(trial=i, arm=arm, **row))
        # A fresh live lookup must consume the prior observation and cannot authorize a pick.
        lab.lookup(session, 4, terms, rev)
        os.write(fd, display()[0])
        require(chat.receive(fd, chat.PLAIN, 15) == display()[1], "Old revision escaped into live answer")
        os.write(fd, b"/pick matches\r")
        require(b"First use /find or /find-all" in chat.receive(fd, chat.PLAIN, 15), "Live evidence reused")
        os.write(fd,b"/exit\r")
    require(fingerprint(folder) == stamp and not (root/"state").exists()
            and all(digest(p) == labels[k]["sha256"] for k,p in tools.items()), "Inputs changed")


def audit(path):
    data = path.read_bytes()
    require(len(data) < 2**20 and data.endswith(b"\n"), "Broken data file")
    lines = data.splitlines(keepends=True)
    head, *rows, tail = map(json.loads, lines)
    require(tail["hash"] == hashlib.sha256(b"".join(lines[:-1])).hexdigest()
            and head["schema"] == SCHEMA and head["drivers"] == methods() and head["seed"] == SEED
            and head["rounds"] == N and head["input"] == chat.fixture(KIB, COUNT)
            and head["files"] == COUNT and head["kib"] == KIB
            and [(x["trial"], x["arm"]) for x in rows] == plan(), "Changed data or trial order")
    expected = lab.outputs({"checked":("bolt",4)}, head["revision"])
    expected["live"] = hashlib.sha256(display()[1]).hexdigest()
    answers = [dict(query=k, matches=int(bool(v)), truncated=False,
                    hits=[dict(path=v[0], line=v[1], byte=v[2], excerpt=v[3])] if v else [])
               for k, v in chat.targets(KIB, COUNT).items()]
    expected["cli_live"] = hashlib.sha256(lab.wire(answers)).hexdigest()
    groups = {k: [] for k in KEYS}
    for row in rows:
        k = row["arm"]
        require(row["ns"] > 0, "Nonpositive time")
        if k == "cli_checked":
            require(row["revision"] == head["revision"] and row["dispatch"] == lab.parallel.counters(COUNT,4)
                    and row["verify_us"] > 0, "Missing recheck")
        else:
            require(row["output"] == expected["rg4" if k.endswith("rg") else k], "Mismatched answer")
        if k in ("checked", "live"):
            require(row["cpu_ns"] > 0 and row["process"]["Pss"] > 0
                    and (BYTES <= row["reads"] < 2*BYTES if k=="live" else row["reads"] >= 2*BYTES),
                    "Incomplete reads or missing counters")
        if row["trial"]:
            groups[k].append(row)

    def pair(values, scale):
        vals = sorted(values)
        return [round(((vals[49]+vals[50])/2)/scale, 3), round(vals[94]/scale,3)]

    stats = {}
    for k, group in groups.items():
        vals = stats[k] = {"wall_ms":pair((x["ns"] for x in group),1e6)}
        if k.startswith("cli_"):
            vals.update(cpu_ms=pair((x["cpu_us"] for x in group),1000),
                        rss_kib=pair((x["maxrss_kib"] for x in group),1))
        elif k != "rg":
            vals.update(cpu_ms=pair((x["cpu_ns"] for x in group),1e6),
                        pss_kib=pair((x["process"]["Pss"] for x in group),1))
        if k.endswith("live"):
            peers = groups[k.replace("live","rg")]
            ratios = [a["ns"]/b["ns"] for a,b in zip(group, peers, strict=True)]
            vals.update(ratio=pair(ratios,1), wins=sum(x<1 for x in ratios))
    return stats


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    option = parser.add_mutually_exclusive_group(required=True)
    option.add_argument("--out", type=Path)
    option.add_argument("--audit", type=Path)
    parser.add_argument("--bolt", type=Path)
    args = parser.parse_args()
    if args.out:
        os.umask(0o077)
        with tempfile.TemporaryDirectory() as tmp, args.out.open("xb") as stream:
            total = hashlib.sha256()

            def emit(row):
                block = lab.wire(row)
                total.update(block)
                stream.write(block)
                stream.flush()

            collect(Path(tmp), args.bolt.resolve(strict=True), emit)
            emit(dict(hash=total.hexdigest(), pressure=lab.environment()))
    print(json.dumps(audit(args.out or args.audit)))
