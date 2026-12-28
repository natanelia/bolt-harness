#!/usr/bin/env python3
"""Three commands in a warm terminal. Only generated files, no inference or network."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
from itertools import islice
import json
from math import ceil
import os
from pathlib import Path
import platform
import random
import re
import shutil
import signal
from statistics import median
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "dispatch"))
from measure import (COUNT, KIB, REF, chat, cpu_clock, describe, digest, environment, fingerprint,
                     methods, release_identity, require, wire)

SCHEMA = "bolt.navigation/2"
# Historical run completed capture, then failed an overstrict pilot-inode check.
# Allow it only at the exact original recording and recorder digests.
PRIOR = "85a8c731cae2c822d18e8ca1908d1d22517ed0056804ba768b7103831adec751"
RECORDER = "ec9ff143c67b4b3dfac26af492164889557cacd37cfef4716d06408cc9aa0c4d"
SEED = 427381
SOURCES = {"before":"4f7eaf1c73e23bf7042007b18a983ab5791e2b6b",
           "after":"a3a9aebab0c10f9e41ebace196e8e7d05b57ae63"}
BOLT = {name: oid[:7] for name, oid in SOURCES.items()}
EXPECTED = dict(REF, cat="8a5c20c3400a4058a487cd806111cc5138ef4d0fbc6714ff67c9432e38c2705a",
                before="c3932a7ee9a5f16fe1c866ce7ab087c2a77492931332405505e8c9fa743d9a15",
                after="97a0dc64ed44320da51d5cc9a31e4cfb903a94fdbbd6396a90a8bf0724784155")
ARMS = {name + suffix:(name, bool(suffix)) for name in BOLT for suffix in ("", "-parallel")}
ORDER = [*ARMS, "codex4", "rg4"]
TARGET = "x86_64-unknown-linux-musl"
HEX = re.compile("[0-9a-f]{64}")
SIZE = 1024 * KIB
FILE = chat.name(0, COUNT)
VIEW = "".join(map(chat.source, range(1, 9)))
VOLUME = len(VIEW.encode())


def terms():
    first = chat.targets(KIB, COUNT)
    second = {}
    for i in (8, 27011, 0, 65530):
        if i:
            n, index = divmod(i-1, 8)
            expected = chat.source(i).removeprefix("export const ").removesuffix("\n")
            second[f"value{i:08d}"] = (chat.name(n, COUNT), index+1, 64*index+13, expected)
        else:
            second["other_missing"] = None
    require(not first.keys() & second.keys() and list(second)[0] in VIEW.splitlines()[-1]
            and first[next(iter(first))][0] == FILE, "Check the intended search and navigation trace")
    return first, second


def digests():
    return dict(methods(), navigation=digest(Path(__file__)))


def plan(rounds):
    require(type(rounds) is int and 1 <= rounds <= 200, "Invalid count")
    rng = random.Random(SEED)
    for index in range(rounds+1):
        yield index, rng.sample(ORDER, len(ORDER))


def build(directory, revisions):
    paths, versions = {}, {}
    for name, revision in revisions.items():
        folder = directory/revision
        header, row = map(json.loads,(folder/"builds.jsonl").read_text().splitlines())
        exe = (folder/"bin"/TARGET/"bh").resolve(strict=True)
        require(header["revision"]==SOURCES[name] and header["checkpoint"] is True
                and header["schema"]=="bolt.build/1" and row["exit"]==0
                and row["target"]==TARGET and row["sha256"]==digest(exe)
                and row["bytes"]==exe.stat().st_size and row["image_override"] is None,
                "Build identity changed")
        versions[name] = header
        paths[name] = exe
    require(versions["before"]["tools"] == versions["after"]["tools"], "Different toolchains")
    return paths, versions


def selected(exe, project, env):
    state = project.parent/"unused"
    out = subprocess.run([exe, "--json", "--no-history", "--state", state,
                          "read", FILE, "--base", project], env=env, cwd=project, stdin=subprocess.DEVNULL,
                         capture_output=True, check=True, timeout=8)
    reply = json.loads(out.stdout)
    result = reply["result"]
    require(not out.stderr and not state.exists() and reply["exit"]==0 and result["page"]["text"]==VIEW
            and result["bytes"]==VOLUME and not result["model_calls"] and not result["host_changes"]
            and HEX.fullmatch(result["revision"]), "File identity mismatch")
    return result["revision"]


def modal(arm, current, member, rows):
    """Expected byte for byte prompt sequence. Only parallel work counts differ."""
    version, parallel = ARMS[arm]

    def search(data, compare):
        command = "/find-all " + ("--parallel " if parallel else "") + json.dumps(list(data))
        head = (f"Local · {current[:12]} · {COUNT} files · {SIZE} bytes · 0 omitted · live, rechecked\r\n")
        if parallel:
            head += f"3 concurrent readers · {COUNT} files searched · {0 if compare else COUNT} rechecked in parallel\r\n"
        return (command, (command+"\r\n"+head).encode() + chat.reference(data, data) + chat.PLAIN)

    command = "/view " + FILE
    opened = (command + "\r\n" +
              f"Local · {member[:12]} · 1 files · {VOLUME} bytes · 0 omitted · live, rechecked\r\n" +
              f"{FILE} · byte 0 to {VOLUME}\r\n" + VIEW.replace("\n", "\r\n") + "\r\n")
    return (search(rows[0], False), (command, opened.encode()+chat.PLAIN), search(rows[1], version == "after"))


def signatures(arm, revision, member, rows):
    if arm in ARMS:
        return [sha256(answer).hexdigest() for _, answer in modal(arm, revision, member, rows)]

    def locations(values):
        return chat.locations_digest(sorted((q, *v[:3]) for q, v in values.items() if v))
    return [locations(rows[0]), sha256(VIEW.encode()).hexdigest(), locations(rows[1])]


def through_bolt(session, arm, expected):
    proc, fd, clock = session

    def submit(command):
        raw = (command+"\r").encode()
        start = time.monotonic_ns()
        require(os.write(fd, raw) == len(raw), "Input did not fit")
        answer = chat.receive(fd, chat.PLAIN, 20)
        return answer, time.monotonic_ns()-start

    require(b"selection cleared" in submit("/clear")[0] and b"read tree" in submit("/context .")[0],
            "Selection did not reset")
    durations, cpus, volumes, outputs = [], [], [], []
    for command, wanted in expected:
        before = chat.read_chars(proc)
        active = time.clock_gettime_ns(clock)
        reply, elapsed = submit(command)
        cpus.append(time.clock_gettime_ns(clock)-active)
        volumes.append(chat.read_chars(proc)-before)
        require(reply == wanted, ("Wrong answer", arm, command, reply[:240]))
        outputs.append(sha256(reply).hexdigest())
        durations.append(elapsed)
    return dict(ns=durations, cpu=cpus, reads=volumes, output=outputs, process=chat.child_snapshot(proc))


def through_files(tools, live, project, env, arm, rows):
    start = chat.search(tools["rg"], live, project, env, arm, COUNT, rows[0])
    args = ["--", FILE]
    if arm == "codex4":
        signal.alarm(20)
        result, issued = live.rpc("command/exec", command=[str(tools["cat"]), *args], cwd=str(project),
                                  timeoutMs=14000, sandboxPolicy=dict(type="readOnly", networkAccess=False))
        elapsed = time.monotonic_ns()-issued
        signal.alarm(0)
        require(result["exitCode"] == 0 and not result["stderr"], "Codex read failed")
        contents = result["stdout"]
    else:
        contents, elapsed = chat.native(tools["cat"], args, project, env)
    require(contents == VIEW, "Different file contents")
    end = chat.search(tools["rg"], live, project, env, arm, COUNT, rows[1])
    return dict(ns=[start["ns"], elapsed, end["ns"]],
                output=[start["output"], sha256(contents.encode()).hexdigest(), end["output"]])


def capture(args, root, emit):
    project, home = root/"project", root/"home"
    project.mkdir()
    home.mkdir()
    env = dict(chat.clean_env(home), CODEX_HOME=str(home))
    tools, builds = build(args.matrix, BOLT)
    tools.update(codex=args.codex.resolve(strict=True),
                 rg=Path(shutil.which("rg", path=env["PATH"])).resolve(strict=True),
                 cat=Path(shutil.which("cat", path=env["PATH"])).resolve(strict=True))
    versions = {key:describe(path, env, root) for key, path in tools.items()}
    require(all(versions[k]["sha256"]==v for k,v in EXPECTED.items()), "Unexpected reference executable")
    drivers = digests()
    fixture = chat.fixture(KIB, COUNT, project)
    fixed = fingerprint(project)
    rows = terms()
    rev, = {release_identity(tools[k], project, tools, env) for k in BOLT}
    member, = {selected(tools[k], project, env) for k in BOLT}
    replies = {name:modal(name, rev, member, rows) for name in ARMS}
    with ExitStack() as stack:
        live, started = stack.enter_context(chat.executor(tools, project, env))
        sessions, ready = {}, {"codex4":started}
        for arm, (version, _) in ARMS.items():
            exe = root/arm/"bh"
            exe.parent.mkdir()
            shutil.copyfile(tools[version], exe)
            exe.chmod(0o700)
            require(digest(exe) == versions[version]["sha256"], "Different executable")
            proc, fd, when = stack.enter_context(chat.terminal(exe, root, ["chat", "-p", "--state", exe.parent/"private"]))
            chat.receive(fd, chat.PLAIN)
            ready[arm] = time.monotonic_ns()-when
            sessions[arm] = proc, fd, cpu_clock(proc)
        host = dict(cpu=next(s.split(":", 1)[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                              if s.startswith("model name")), arch=platform.machine(), kernel=platform.release(),
                    python=platform.python_version(), cpus=sorted(os.sched_getaffinity(0)),
                    quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                    fs=subprocess.check_output(["stat", "-fc", "%T", project], text=True).strip())
        emit(dict(schema=SCHEMA, rounds=args.rounds, seed=SEED, binary=versions, builds=builds, revision=rev,
                  member=member, host=host, drivers=drivers, fixture=fixture, tree=fixed,
                  ready_ns=ready, before=environment()))
        for index, sequence in plan(args.rounds):
            values = {}
            for arm in sequence:
                if arm in ARMS:
                    values[arm] = through_bolt(sessions[arm], arm, replies[arm])
                else:
                    values[arm] = through_files(tools, live, project, env, arm, rows)
            emit(dict(trial=index, order=sequence, values=values))
            if index % 20 == 0:
                print("Completed", index, "of", args.rounds, file=sys.stderr, flush=True)
        for _, fd, _ in sessions.values():
            require(os.write(fd, b"/exit\r")==6, "Terminal input failed")
    require(fixed==fingerprint(project) and all(not (root/name/"private").exists() for name in ARMS)
            and all(versions[k]["sha256"]==digest(path) for k,path in tools.items()) and drivers==digests(),
            "Changed executable, method or project")
    finish = environment()
    # Identity includes new path and inode information. Recompute both through
    # each CLI using the original project, outside all measurement windows.
    again, = {release_identity(tools[k], project, tools, env) for k in BOLT}
    end, = {selected(tools[k], project, env) for k in BOLT}
    require((rev, member) == (again, end), "Changed identities")
    emit(dict(tree=fixed, revision=again, member=end, after=finish))


def numbers(sequence):
    require(len(sequence)==3 and all(type(n) is int and n>0 for n in sequence), "Missing measurement")


def test(header, term_sets, event, index, sequence):
    require(type(event["trial"]) is int and event["trial"]==index and event["order"]==sequence and set(event["values"])==set(ORDER),
            "Order changed or skipped arm")
    for arm, value in event["values"].items():
        numbers(value["ns"])
        expected = signatures(arm, header["revision"], header["member"], term_sets)
        require(value["output"] == expected, "Different answers")
        if arm in ARMS:
            numbers(value["cpu"])
            numbers(value["reads"])
            a, file_bytes, b = value["reads"]
            count = 1 if ARMS[arm][0]=="after" else 2
            require(2*SIZE <= a < 2*SIZE+2**20 and count*SIZE <= b < count*SIZE+2**20
                    and VOLUME*2 <= file_bytes < 65536, "Unexpected byte count")
            process = value["process"]
            require(process["Pss"]>0 and process["Rss"]>=process["Pss"]
                    and process["fds"]>0 and process["threads"]>0, "Missing memory counters")


def score(a):
    return [round(median(a), 4), round(sorted(a)[ceil(.95*len(a))-1], 4)]


def audit(path):
    try:
        return check_recording(path)
    except (StopIteration, KeyError, TypeError, IndexError) as exc:
        raise ValueError("Incomplete or malformed recording") from exc


def check_recording(path):
    with path.open("rb") as f:
        stream = iter(map(json.loads, f))
        header = next(stream)
        old = header["schema"] == "bolt.navigation/1"
        drivers = digests()
        if old:
            require(digest(path)==PRIOR, "Unknown historical capture")
            drivers["navigation"] = RECORDER
        require((old or header["schema"]==SCHEMA) and header["seed"]==SEED and header["drivers"]==drivers
                and header["fixture"]==chat.fixture(KIB, COUNT)
                and all(HEX.fullmatch(header[k]) for k in ("tree", "revision", "member"))
                and header["revision"]!=header["member"]
                and set(header["ready_ns"])==set(ORDER)-{"rg4"}
                and all(type(n) is int and n>0 for n in header["ready_ns"].values())
                and all(header["binary"][k]["sha256"]==v for k,v in EXPECTED.items()),
                "Different method, reference or workload")
        require(set(header["binary"])==set(EXPECTED) and set(header["builds"])==set(BOLT)
                and header["host"]["arch"]=="x86_64" and header["host"]["cpus"]
                and header["before"]["cpu"] and header["before"]["memory_events"],
                "Changed executables or missing environment")
        for name, rev in SOURCES.items():
            require(header["builds"][name]["revision"]==rev and header["builds"][name]["checkpoint"] is True
                    and header["builds"][name]["schema"]=="bolt.build/1"
                    and header["builds"][name]["tools"] == header["builds"]["before"]["tools"],
                    "Mixed methods")
        rows, samples = terms(), {name:[] for name in ORDER}
        for index, sequence in plan(header["rounds"]):
            event = next(stream)
            test(header, rows, event, index, sequence)
            if index:
                for arm in ORDER:
                    samples[arm].append(event["values"][arm])
        last = next(stream)
        require(old or all(last[k]==header[k] for k in ("revision", "member")), "Changed identities")
        require(last["tree"]==header["tree"] and last["after"]["cpu"] and last["after"]["memory_events"] and not list(islice(stream, 1)),
                "Truncated, extended or changed workload")
    result = {}
    for arm, values in samples.items():
        def compare(i, other):
            pairs = [(sum(a["ns"]) if i is None else a["ns"][i], sum(b["ns"]) if i is None else b["ns"][i])
                     for a,b in zip(values, samples[other], strict=True)]
            return {"wins":sum(a<b for a,b in pairs), "median_ratio":round(median(a/b for a,b in pairs), 4)}
        stats = {key:score([sample["ns"][i]/1e6 for sample in values])
                 for i,key in enumerate(("initial_ms", "view_ms", "next_ms"))}
        stats["total_ms"] = score([sum(sample["ns"])/1e6 for sample in values])
        stats["total_vs_codex"] = compare(None, "codex4")
        stats["next_vs_codex"] = compare(2, "codex4")
        if arm in ARMS:
            stats["next_cpu_ms"] = score([v["cpu"][2]/1e6 for v in values])
            stats["pss_kib"] = score([v["process"]["Pss"] for v in values])
            stats["next_read_bytes"] = score([v["reads"][2] for v in values])
            if arm.startswith("after"):
                stats["total_vs_before"] = compare(None, arm.replace("after","before"))
                stats["next_vs_before"] = compare(2, arm.replace("after","before"))
        result[arm] = stats
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--audit", type=Path)
    cli.add_argument("--matrix", type=Path)
    cli.add_argument("--codex", type=Path)
    cli.add_argument("--rounds", type=int, default=100)
    cli.add_argument("--record", type=Path)
    args = cli.parse_args()
    if args.audit is not None:
        if args.record:
            cli.error("Select one operation")
        path = args.audit
    else:
        if not (args.record and args.matrix and args.codex):
            cli.error("Supply --record, --matrix and --codex")
        path = args.record
        with tempfile.TemporaryDirectory(prefix="bolt-member-") as tmp, path.open("xb") as f:
            def emit(item):
                data = wire(item)
                require(f.write(data)==len(data), "Short recording")
                f.flush()
            capture(args, Path(tmp), emit)
    for name, stats in audit(path).items():
        print(name, json.dumps(stats))


if __name__ == "__main__":
    main()
