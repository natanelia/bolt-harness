#!/usr/bin/env python3
"""Compare complete read-only evidence and scoped prefix reuse on the CPU, offline."""
import argparse
from collections import Counter
import ctypes
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import random
import statistics
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE.parent / "launcher-reads"), str(ROOT / "scripts")]
import study as original
from check_local_supervised import snapshot as processes
from check_local_welcome import footprint
from study import lab, live, terminal, Chat, require, sha, wire

DATA = HERE.parent / "project-holdout/cases.json"
DIGEST = "1efdc54a2a652838f05d7ee18981b13f452af9da4e1454c2302b67fff36b1a58"
SOURCES = "c637d852162739bb023e2ea4219f7809dbd13360"
TERMINAL = "d144fa43158cc59c3a1118e4da124da20fbb8dfb75962005a26f8ef369493da9"
PEER = "dbe827527d3f0f05191ef0d0e5703ea3f7e382ba8abeea07dea44444c937da48"
PINS = {
    "standard": ("4a15829580d8aefa2ca2b80c30e5c05ad4be48d1fa0e1efe83d6295a395621df",
                 "a1a93f9950586b637fae626b53e0b621525f38b34aa1b7d96ae177d8da003c8d"),
    "complete": ("a54e4742e713728535a1e42464283af87433f7498109dfcf54c5560f8b9b8a29",
                 "32d449171eafa91fdd24c25a9b991814e1b6691ca33e375fe14033a5f8daa651"),
}
ARMS = {name + ("-reuse" if cache else ""): (name, cache)
        for name in PINS for cache in (False, True)}
# The old reader checks the allowed labels and recomputes each delivery
# from its fixed scope, answer, references and the original file bytes.
original.PINS = ARMS
SEED = 427117
IDS = [f"q{i:02d}" for i in range(1, 13)]


def suite(probe):
    if probe:
        return {"welcome": original.PROBE}
    raw = DATA.read_bytes()
    require(sha(raw) == DIGEST, "Unrecognized projects")
    rows = json.loads(raw)
    require([r["id"] for r in rows] == IDS
            and Counter(len(r["files"]) for r in rows) == {1: 6, 2: 6}, "Wrong task balance")
    return {row["id"]: row for row in rows}


def schedule(probe):
    if probe:
        return [("welcome", "complete-reuse")]
    # Three independently randomized Latin squares. Each arm runs in each
    # position three times. Every execution starts a new project and worker.
    rng = random.Random(SEED)
    tasks = IDS.copy()
    rng.shuffle(tasks)
    order = []
    for start in range(0, len(tasks), 4):
        cycle = list(ARMS)
        rng.shuffle(cycle)
        for name, offset in zip(tasks[start:start + 4], rng.sample(range(4), 4), strict=True):
            order.extend((name, label) for label in cycle[offset:] + cycle[:offset])
    return order


def metadata(probe):
    files = (Path(__file__).resolve(), HERE / "complete.patch",
             ROOT / "scripts/check_local_welcome.py", ROOT / "scripts/check_local_supervised.py")
    drivers = {**original.source(), **{str(p.relative_to(ROOT)): sha(p.read_bytes()) for p in files}}
    return dict(schema="bolt.full-view/1", probe=probe, drivers=drivers, seed=SEED, base=SOURCES,
                builds={k: list(v) for k, v in PINS.items()}, terminal=TERMINAL, peer=PEER,
                projects=sha(wire(original.PROBE)) if probe else DIGEST,
                model=live.MODEL, backend="llama-cpp-python 0.3.19 CPU", cpu=[0, 1],
                threads=2, memory_mib=4096, deadline_s=240, context=16384, guided=False)


def check_installs(paths):
    for arm, root in paths.items():
        exe = (root / "bh-local").read_bytes()
        folder = root / "integrations/local"
        chat = (folder / "chat.py").read_bytes()
        peer = (folder / "peer.py").read_bytes()
        require((sha(exe), sha(chat)) == PINS[arm] and sha((root / "bh").read_bytes()) == TERMINAL
                and sha(peer) == PEER and chat in exe and peer in exe, "Installation changed")


def run(label, folder, weights, name, files, question):
    # This process can grade a receipt. The model sees only the ordinary
    # request from Bolt. No fixture module is installed in the worker.
    with tempfile.TemporaryDirectory(prefix="bolt-full-", dir="/tmp") as tmp:
        home = Path(tmp)
        project = home / "project"
        project.mkdir(mode=0o700)
        for path, body in files.items():
            require(Path(path).name == path and path not in ("", ".", ".."), "Unexpected fixture path")
            (project / path).write_bytes(body.encode())
        before = original.snapshot(project)
        setup = original.profile(folder, home, weights, ARMS[label][1])
        supervisor = None
        try:
            with terminal(folder / "bh-local", home, []) as (app, fd, start):
                chat = Chat(fd, app, False)
                require("Local" in chat.prompt(b"", None)[-1], "No local interpreter selected")
                opened = (time.monotonic_ns() - start) // 1000
                controller = Path(f"/proc/{app.pid}")
                supervisor = live.child_process(app.pid)
                directory = (supervisor / "cwd").resolve(strict=True)
                live.permission(chat, b"r", "Read only")
                require((controller / "exe").samefile(folder / "bh")
                        and (supervisor / "exe").samefile(folder / "bh-local")
                        and processes(supervisor) == {app.pid}, "Unexpected launch")
                started = lab.now()
                output = live.answer(fd, 240, b"\x1b[200~" + question.encode() + b"\x1b[201~\r")
                wall = lab.now() - started
                pid, = processes(supervisor) - {app.pid}
                worker = Path(f"/proc/{pid}")
                require(processes(worker) == {app.pid, int(supervisor.name)}
                        and (worker / "exe").samefile(sys.executable)
                        and str(weights) in (worker / "maps").read_text(), "Missing CPU worker")
                sample = [footprint(proc) for proc in (controller, supervisor, worker)]
                memory = lab.peer_memory(worker.name)
                journal, = home.rglob("*.bolt")
                facts = original.explain(folder / "bh", home, journal)
                facts.update(label=label, case=name, wall_us=wall, terminal_bytes=len(output),
                             receipt=sha(journal.read_bytes()), setup_us=setup, open_us=opened,
                             peer_kib=memory, sample=sample, unchanged=original.same(project, before))
                end = lab.now()
                require(os.write(fd, b"\x15/exit\r") == 7, "Short exit")
        finally:
            if supervisor is not None:
                live.reap(supervisor)
                require(not directory.exists(), "Endpoint left after shutdown")
        facts["close_us"] = lab.now() - end
        require(original.same(project, before), "Originals changed after exit")
        return facts


def capture(path, paths, model, probe):
    require(sys.flags.isolated and sys.dont_write_bytecode and __debug__
            and platform.system() == "Linux" and platform.machine() == "x86_64"
            and sorted(os.sched_getaffinity(0)) == [0, 1] and ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0,
            "Use isolated Python on CPUs 0 and 1")
    os.umask(0o077)
    cases = suite(probe)
    check_installs(paths)
    header = metadata(probe)
    arms = schedule(probe)
    with path.open("xb") as stream:
        chain = sha256()

        def emit(record):
            raw = wire(record)
            require(stream.write(raw) == len(raw), "Short observation")
            stream.flush()
            chain.update(raw)

        proc = Path("/proc/cpuinfo").read_text().splitlines()
        emit(dict(plan=header, host=dict(python=platform.python_version(), kernel=platform.release(),
                                        processor=next(s.split(":", 1)[1].strip() for s in proc
                                                       if s.startswith("model name")),
                                        quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip())))
        for i, (name, label) in enumerate(arms, 1):
            case = cases[name]
            facts = run(label, paths[ARMS[label][0]], model, name, case["files"], case["question"])
            emit(facts)
            print(i, "of", len(arms), "observed", flush=True)
        check_installs(paths)
        require(metadata(probe) == header and cases == suite(probe), "Changed inputs during measurement")
        emit(dict(sha256=chain.hexdigest(), sessions=len(arms)))


def validate(path, probe):
    require(path.stat().st_size < 2**20, "Oversized record")
    raw = path.read_bytes()
    header, *rows, _ = map(json.loads, raw.splitlines())
    body = b"".join(map(wire, [header, *rows]))
    require(wire(header["plan"]) == wire(metadata(probe))
            and set(header["host"]) == {"python", "kernel", "processor", "quota"}
            and all(type(v) is str and v for v in header["host"].values())
            and raw == body + wire(dict(sha256=sha(body), sessions=len(rows))),
            "Wrong driver, project or incomplete stream")
    cases = suite(probe)
    require([(r["case"], r["label"]) for r in rows] == schedule(probe)
            and len({r["receipt"] for r in rows}) == len(rows), "Unexpected or repeated observation")
    results = {}
    for row in rows:
        score = original.check(row, cases[row["case"]])
        require(row["unchanged"] is True and len(row["sample"]) == 3
                and all(all(type(p[k]) is int and p[k] > 0 for k in ("pss_kib", "read_bytes")) for p in row["sample"])
                and 1117320768 <= row["sample"][2]["read_bytes"] < 2 * 1117320768
                and all(type(row[k]) is int and row[k] > 0 for k in ("setup_us", "open_us", "close_us")),
                "Missing process or timing")
        require(ARMS[row["label"]][1] or row["usage"]["cached_input_tokens"] is None, "Unexpected cache usage")
        row.update(score, files=len(cases[row["case"]]["files"]))
    for key in ("complete-reuse",) if probe else ARMS:
        group = [r for r in rows if r["label"] == key]
        turns = [call for r in group for call in r["calls"] if call]
        cached = [c["cached_input"] for c in turns if c["cached_input"] is not None]
        results[key] = dict(delivered=[r["case"] for r in group if r["delivered"]],
                            by_files={count: sum(r["delivered"] for r in group if r["files"] == count)
                                      for count in (1, 2)},
                            statuses=dict(Counter(r["status"] for r in group)),
                            wrong_positive=[r["case"] for r in group if r["status"] == "answered" and not r["delivered"]],
                            calls=sum(len(r["calls"]) for r in group), reported=len(turns),
                            tokens=[sum(c[k] for c in turns) for k in ("input", "output")],
                            cached=sum(cached) if cached else None, coverage=len(cached),
                            hits=sum(v > 0 for v in cached), peak_worker_kib=max(r["peer_kib"]["VmHWM"] for r in group),
                            p50_s=round(statistics.median(r["wall_us"] for r in group) / 1e6, 3),
                            totals_s={field: round(sum(r[field + "_us"] for r in group)/1e6, 3)
                                      for field in ("setup", "open", "wall", "close")})
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--capture", type=Path)
    action.add_argument("--audit", type=Path)
    parser.add_argument("--standard", type=Path)
    parser.add_argument("--complete", type=Path)
    parser.add_argument("--gguf", type=Path)
    parser.add_argument("--probe", action="store_true")
    opts = parser.parse_args()
    if opts.capture:
        if not (opts.standard and opts.complete and opts.gguf):
            parser.error("Capture needs both builds and the approved model")
        capture(opts.capture, {k: getattr(opts, k).resolve(strict=True) for k in PINS},
                opts.gguf.resolve(strict=True), opts.probe)
    print(json.dumps(validate(opts.capture or opts.audit, opts.probe), sort_keys=True))


if __name__ == "__main__":
    main()
