#!/usr/bin/env python3
"""Warm prompt comparison for two ways of opening the same local model. No inference."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import re
import select
import sys
import tempfile
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import check_local_chat as setup
from check_chat import terminal
from compare import distribution, environment, require

SCHEMA = "bolt.local-open/2"
CONTROL = "4b37dfe0025b18390e16cf92760b9e16502f52df1f2b61ee340c7e80d0e2e4fe"
STARTER = "4a15829580d8aefa2ca2b80c30e5c05ad4be48d1fa0e1efe83d6295a395621df"
# Exact body of the earlier, separately configured alpha.10 trial, excluding the final seal.
EARLIER = "66a28127fb89cfafe203a8da1af2830919d0828bf61858a1f0067f75310ea18d"
OPTIONS = dict(threads=2, guided=False, reuse_prefix=False, memory_mib=4096)
ARMS = ("direct", "deferred")
ROOT = HERE.parents[1]
LOCAL = ROOT / "integrations/local"
MIB = 1 << 20


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def files():
    paths = [HERE, setup.LAUNCHER, LOCAL / "peer.py", *(HERE.parent / name for name in (
        "check_local_chat.py", "check_chat.py", "check_statusline.py", "compare.py")),
        *(LOCAL / "native" / name for name in ("src/main.rs", "src/checks.rs", "src/setup.rs", "src/supervision.rs",
                                               "Cargo.lock", "Cargo.toml"))]
    return {str(p.relative_to(ROOT)): sha(p) for p in paths}


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def timer():
    return time.monotonic_ns()


def observation(path):
    rollup = (path / "smaps_rollup").read_text().splitlines()
    rss = {row.split(":")[0]: int(row.split()[1]) for row in rollup if row.endswith(" kB")}
    io = dict(row.split(": ") for row in (path / "io").read_text().splitlines())
    return dict(pss_kib=rss["Pss"], rss_kib=rss["Rss"], swap_kib=rss["SwapPss"], rchar=int(io["rchar"]))


def check_family(driver, controller, peer, proc=Path("/proc")):
    """Check process leaders at the prompt, outside the latency interval.

    The per-thread children file requires CONFIG_PROC_CHILDREN. Linux
    process status records also cover children started by sibling threads.
    Keep only parent links in our own test family.
    """
    expected = {driver: {controller}, controller: {peer}, peer: set()}
    seen = {p: set() for p in expected}
    for task in proc.iterdir():
        if not task.name.isdecimal():
            continue
        try:
            with (task / "status").open("rb") as stream:
                parent = next((int(line.split()[1]) for line in stream if line.startswith(b"PPid:")), None)
        except (FileNotFoundError, ProcessLookupError):
            continue  # A short-lived process may have gone away during sampling.
        require(parent is not None, "Missing parent process counter")
        if parent in seen:
            seen[parent].add(int(task.name))
    require(seen == expected, "Unexpected prompt processes")


def one(root, kind, exe, args, bh, weights):
    worker = None
    try:
        with terminal(exe, root, args) as (app, fd, started):
            raw = bytearray()
            end = time.monotonic() + 30
            while not (setup.START in raw and setup.AT_INPUT.search(raw)):
                left = end - time.monotonic()
                require(left > 0 and select.select([fd], [], [], left)[0], "Launch timeout")
                part = os.read(fd, 8192)
                require(part and len(raw) + len(part) <= 16384, "Incomplete launch")
                raw.extend(part)
            elapsed = timer() - started
            require(setup.lines(raw)[-1] == "Local · project ? shortcuts", "Changed startup screen")
            screen = hashlib.sha256(raw).hexdigest()
            controller = Path(f"/proc/{app.pid}")
            require((controller / "exe").samefile(bh), "Missing controller")
            worker = setup.child_process(app.pid)
            folder = (worker / "cwd").resolve(strict=True)
            profile = json.loads((folder / "profile.json").read_bytes())
            require(profile == dict(model_sha256=setup.MODEL, schema="bolt.local/1", socket=str(folder / "peer.sock"),
                                    memory_mib=OPTIONS["memory_mib"]), "Unexpected model or profile")
            background = exe if kind == "deferred" else Path(sys.executable)
            require((worker / "exe").samefile(background), "Wrong waiting process")
            check_family(os.getpid(), app.pid, int(worker.name))
            for proc in (controller, worker):
                mapped = (proc / "maps").read_text()
                require("libllama" not in mapped and str(weights) not in mapped, "Weights or decoder loaded early")
            row = dict(ns=elapsed, screen=screen, app=observation(controller), peer=observation(worker))
            require(os.write(fd, b"/exit\r") == 6, "Incomplete shutdown")
    finally:
        if worker is not None:
            setup.reap(worker)
            require(not folder.exists(), "Leaked peer directory")
    return row


def schedule(rounds, seed):
    rng = random.Random(seed)
    for index in range(rounds + 1):
        yield index, rng.sample(ARMS, 2)


def record(args, emit):
    require(ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0 and __debug__, "Need a Linux child subreaper")
    paths = [p.resolve(strict=True) for p in (args.binary, args.launcher, args.gguf)]
    bh, binary, weights = paths
    identities = list(map(sha, paths[:2]))
    require(identities == [CONTROL, STARTER], "Different controller or launcher")
    method = files()
    with tempfile.TemporaryDirectory(prefix="bolt-profile-") as tmp:
        root = Path(tmp)
        project = root / "project"
        project.mkdir()
        cfg = ["-IB", str(setup.LAUNCHER), str(bh), "--gguf", str(weights),
               "--threads", str(OPTIONS["threads"]), "--sha256", setup.MODEL]
        before = environment()
        start = timer()
        entry = setup.prepare(binary, cfg, root, project)
        prepared = timer() - start
        profile = json.loads(Path(entry[1][0]).read_bytes())
        require(all(profile[k] == v for k, v in OPTIONS.items()), "Unexpected launch options")
        arms = dict(direct=(sys.executable, cfg), deferred=entry)
        emit(dict(schema=SCHEMA, drivers=method, control=CONTROL, launcher=identities[1], options=OPTIONS,
                  model=setup.MODEL, model_bytes=weights.stat().st_size, prepare_ns=prepared,
                  seed=args.seed, rounds=args.rounds, arch=platform.machine(), python=platform.python_version(),
                  kernel=platform.release(), cpus=sorted(os.sched_getaffinity(0)), before=before,
                  cpu=next(s.split(":", 1)[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                           if s.startswith("model name"))))
        for trial, order in schedule(args.rounds, args.seed):
            rows = {key: one(root, key, *arms[key], bh, weights) for key in order}
            require(not any(project.iterdir()), "Project changed")
            emit(dict(pair=trial, order=order, results=rows))
            if trial % 20 == 0:
                print("Completed", trial, "of", args.rounds, file=sys.stderr, flush=True)
    after = environment()
    require(files() == method and list(map(sha, paths[:2])) == identities and sha(weights) == setup.MODEL,
            "Different method, executable or model at exit")
    emit(dict(after=after))


def positive(x):
    return type(x) is int and x > 0


def audit(stream):
    chain = hashlib.sha256()

    def take(last=False):
        raw = stream.readline(65537)
        require(0 < len(raw) <= 65536, "Incomplete or oversized capture")
        val = json.loads(raw)
        require(encode(val) == raw, "Ambiguous record")
        if not last:
            chain.update(raw)
        return val

    header = take()
    historical = header["schema"] == "bolt.local-open/1"
    if not historical:
        require(header["schema"] == SCHEMA and header["drivers"] == files()
                and header["control"] == CONTROL and header["launcher"] == STARTER
                and encode(header.get("options")) == encode(OPTIONS), "Changed release or profile")
    require(header["model"] == setup.MODEL
            and header["arch"] == "x86_64" and header["cpu"] and set(header["cpus"])
            and positive(header["rounds"]) and header["rounds"] <= 500 and positive(header["seed"])
            and positive(header["prepare_ns"]) and positive(header["model_bytes"])
            and header["model_bytes"] > 1024 * MIB, "Changed setup")
    rows = []
    screen = None
    for trial, order in schedule(header["rounds"], header["seed"]):
        pair = take()
        require(set(pair) == {"order", "results", "pair"} and pair["order"] == order
                and type(pair["pair"]) is int and pair["pair"] == trial
                and set(pair["results"]) == set(order), "Incomplete or shifted pair")
        for arm, data in pair["results"].items():
            screen = screen or data["screen"]
            require(set(data) == {"screen", "ns", "app", "peer"} and positive(data["ns"])
                    and re.fullmatch("[0-9a-f]{64}", screen) and data["screen"] == screen, "Changed prompt")
            for key in ("app", "peer"):
                p = data[key]
                require(set(p) == {"pss_kib", "rss_kib", "swap_kib", "rchar"}
                        and all(positive(p[k]) for k in ("pss_kib", "rss_kib", "rchar"))
                        and p["pss_kib"] <= p["rss_kib"] and type(p["swap_kib"]) is int
                        and p["swap_kib"] == 0, "Missing or invalid memory evidence")
            reads = data["app"]["rchar"] + data["peer"]["rchar"]
            require(reads >= header["model_bytes"] if arm == "direct" else reads < 8 * MIB,
                    "Unexpected reads for arm")
        if trial:
            rows.append(pair["results"])
    require(set(take()) == {"after"} and take(True) == dict(digest=chain.hexdigest()) and not stream.read(1),
            "Missing final state or invalid digest")
    require(not historical or chain.hexdigest() == EARLIER, "Changed historical release trial")
    return header, rows


def summary(header, rows):
    def metrics(data):
        return dict(prompt_ms=data["ns"] / 1e6, read_bytes=data["app"]["rchar"] + data["peer"]["rchar"],
                    peer_kib=data["peer"]["pss_kib"], app_kib=data["app"]["pss_kib"],
                    both_kib=data["peer"]["pss_kib"] + data["app"]["pss_kib"])

    folded = {arm: [metrics(r[arm]) for r in rows] for arm in ARMS}
    result = dict(one_time_profile_ms=header["prepare_ns"] / 1e6)
    for arm, values in folded.items():
        result[arm] = {k: distribution([v[k] for v in values]) for k in values[0]}
    result["faster"] = sum(r["direct"]["ns"] > r["deferred"]["ns"] for r in rows)
    result["lower_pss"] = sum(x["both_kib"] < y["both_kib"]
                              for x, y in zip(folded["deferred"], folded["direct"], strict=True))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--capture", type=Path)
    group.add_argument("--audit", type=Path)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--launcher", type=Path)
    parser.add_argument("--gguf", type=Path)
    parser.add_argument("--rounds", type=int, default=100)
    parser.add_argument("--seed", type=int, default=834719)
    args = parser.parse_args()
    if args.capture:
        require(args.binary and args.launcher and args.gguf and 0 < args.rounds <= 500 and args.seed > 0,
                "Provide trusted builds, model and limits")
        os.umask(0o077)
        with args.capture.open("xb") as out:
            seal = hashlib.sha256()

            def emit(value):
                raw = encode(value)
                require(out.write(raw) == len(raw), "Short write")
                out.flush()
                seal.update(raw)
            record(args, emit)
            emit(dict(digest=seal.hexdigest()))
    with (args.capture or args.audit).open("rb") as stream:
        print(json.dumps(summary(*audit(stream)), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
