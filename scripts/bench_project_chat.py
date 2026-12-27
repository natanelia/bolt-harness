#!/usr/bin/env python3
"""Measure a complete read-only project question in a fresh PTY with a local fixture.

The Linux caller uses a generated checkout, warm filesystem, fresh private task
store per question and a resident scripted model. No logged-in provider or
owner checkout is used. Timings include source checks and terminal delivery.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import random
import secrets
import select
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
from check_catalog import HIDDEN, MARK, BODY, ANSWER, member
from check_chat import PLAIN, terminal, receive
from check_chat_export import type_code
from compare import require, distribution, environment, tree, sha
from search_fixtures import record

SEED = 282116
SCHEMA = "bolt.project-turn/1"
METRICS = ("first_prompt_ns", "answer_ns", "cpu_us", "sampled_pss_peak_kib", "peak_rss_kib",
           "bytes_read", "read_calls", "journal_bytes")
QUESTION = b"Where is the dispatch target defined?\r"


def fixture(model, count):
    sys.path.insert(0, str(HERE.parents[1] / "integrations/local"))
    import peer
    waiting = False

    def decide(request, checkpoint):
        nonlocal waiting
        received = time.monotonic_ns()
        prompt = request["prompt"]
        state = json.loads(prompt.removesuffix("\n").rsplit("\n", 1)[-1])
        require(state["catalog"]["total"] == count and state["catalog"]["partial"]
                and state["catalog"]["listed"] == 24 and HIDDEN not in str(state["files"])
                and state["omissions"] > 0 and "NeverShared" not in prompt and ".env" not in prompt
                and "path_contains" in str(request["response_schema"]), "Path coverage drift")
        if not waiting:
            require(not state["recent"], "Unexpected prefetch")
            waiting = True
            action = dict(op="inspect", path="", query=MARK, start=0, end=0)
        else:
            row, = state["recent"]
            observed = row["result"]
            require(row["op"] == "inspect" and observed["matches"] == 1 and not observed["truncated"]
                    and observed["citation"]["path"] == HIDDEN and observed["citation"]["text"] == BODY,
                    "Wrong search result")
            action = dict(op="finish", answer=ANSWER, refs=[observed["citation"]["span"]])
            waiting = False
        with (model/"trace").open("a") as f:
            print(received, len(prompt.encode()), file=f)
        return dict(input_tokens=0, output_tokens=0, action=action)

    peer.decide_fixture = decide
    sys.argv[1:] = [str(model), "--memory-mib", "128", "--fixture"]
    peer.main()


def proc_stats(pid, name):
    raw = Path("/proc", str(pid), name).read_text()
    return {k: int(v.split()[0]) for k, _, v in (row.partition(":") for row in raw.splitlines())
            if v.split() and v.split()[0].isdigit()}


def cpu(pid):
    fields = Path("/proc", str(pid), "stat").read_text().rsplit(")", 1)[1].split()
    return (int(fields[11])+int(fields[12]))*1000000 // os.sysconf("SC_CLK_TCK")


def trial(binary, root, count, secret):
    model = root/"model"
    trace = model/"trace"
    trace.write_bytes(b"")
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        state = Path(tmp)/"state"
        args = ["chat", "--print", "--provider", "local", "--local-profile", model/"profile.json",
                "--state", state, "--help-level", "minimal"]
        with terminal(binary, root, args, BOLT_LOCAL_SECRET=secret) as (child, fd, _):
            receive(fd, PLAIN)
            os.write(fd, b"/permissions\r")
            receive(fd, b"then Enter")
            type_code(child, fd, b"r")
            receive(fd, PLAIN)
            before = proc_stats(child.pid, "io")
            start_cpu = cpu(child.pid)
            start = time.monotonic_ns()
            require(os.write(fd, QUESTION) == len(QUESTION), "Short PTY write")
            result = receive(fd, PLAIN, 90)
            end = time.monotonic_ns()
            cpu_us = cpu(child.pid) - start_cpu
            after = proc_stats(child.pid, "io")
            hwm = proc_stats(child.pid, "status")["VmHWM"]
            require(ANSWER.encode() in result and HIDDEN.encode() in result, f"Wrong answer {result[-480:]!r}")
            os.write(fd, b"/exit\r")
        (first, size), (second, size2) = [map(int, s.split()) for s in trace.read_text().splitlines()]
        require(start < first < second < end and 0 < size < size2 < 6000, "Wrong trace shape")
        journal, = state.glob("*.bolt")
        review = subprocess.run([binary, "--json", "--state", state, "review", journal.stem],
                                env=dict(HOME=str(root), PATH=""), cwd=root/"project", capture_output=True,
                                check=True, timeout=45)
        rows = list(map(json.loads, review.stdout.splitlines()))
        r = rows[-1]["receipt"]
        paths = r["scope"] or [p for e in rows if e["event"] == "scope_page" for p in e["paths"]]
        ref, = r["references"]
        require(rows[-1]["event"] == "terminal" and sum(e["event"]=="terminal" for e in rows)==1
                and r["status"] == "answered" and ref["path"] == HIDDEN and ref["line"] == 1
                and all(not p["editable"] for p in paths)
                and [p["path"] for p in paths] == [member(i) for i in range(count-1)] + [HIDDEN]
                and r["usage"]["local_requests"] == 2, "Receipt failed independent checks")
        return dict(first_prompt_ns=first-start, answer_ns=end-start, cpu_us=cpu_us,
                    sampled_pss_peak_kib=r["memory"]["controller_pss_peak_sample_kib"],
                    peak_rss_kib=hwm, bytes_read=after["rchar"]-before["rchar"],
                    read_calls=after["syscr"]-before["syscr"], journal_bytes=journal.stat().st_size,
                    prompts=[size, size2])


def order(arms, cycles):
    rng = random.Random(SEED)
    for i in range(cycles+1):
        for arm in rng.sample(arms, len(arms)):
            yield i, arm


def summarize(rows):
    return {k: {m: distribution(row[m] for row in data) for m in METRICS} for k, data in rows.items()}


def run(args, root, log):
    project, model = root/"project", root/"model"
    project.mkdir()
    (project/".env").write_text("NeverShared\n")
    for i in range(args.files-1):
        path = project/member(i)
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(f"num = {i}\n".ljust(args.width-1, " ")+"\n")
    (project/"z").mkdir()
    (project/HIDDEN).write_text(BODY)
    original = tree(project)
    secret = secrets.token_hex(32)
    tools = {name: Path(binary).resolve(strict=True) for name, binary in args.arm}
    ids = {arm: sha(path) for arm, path in tools.items()}
    require(len(ids)==len(args.arm)==len(set(ids.values())), "Repeated binary or arm name")
    record(log, dict(schema=SCHEMA, seed=SEED, arms=list(ids), binaries=ids, script=sha(HERE),
                     cycles=args.cycles, files=args.files, width=args.width, environment=environment(),
                     host=platform.machine(), kernel=platform.release(), python=platform.python_version(),
                     cpu=next(s.split(":", 1)[-1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                              if s.startswith("model name")), cpu_ticks=os.sysconf("SC_CLK_TCK")))
    with subprocess.Popen([sys.executable, "-ISB", HERE, "--fixture", model, str(args.files)],
                          cwd=root, stdout=subprocess.PIPE, env=dict(BOLT_LOCAL_SECRET=secret)) as peer:
        try:
            require(select.select([peer.stdout], [], [], 8)[0]
                    and peer.stdout.readline().strip() == os.fsencode(model/"profile.json"), "Peer failed")
            samples = {name: [] for name in tools}
            for i, arm in order(list(ids), args.cycles):
                row = trial(tools[arm], root, args.files, secret)
                record(log, dict(trial=i, arm=arm, **row))
                if i:
                    samples[arm].append(row)
                elif args.cycles < 10 or len(tools) <= 4:
                    print(arm, row, flush=True)
                if i and i % 10 == 0 and arm == next(iter(tools)):
                    print("round", i, flush=True)
            require(tree(project)==original and ids=={name: sha(path) for name,path in tools.items()},
                    "Checkout or executable changed")
            record(log, dict(summary=summarize(samples), environment=environment(), host_changed=False))
        finally:
            peer.terminate()
            peer.wait(timeout=5)


def audit(path):
    header, *samples, footer = map(json.loads, path.read_bytes().splitlines())
    arms, n = header["arms"], header["cycles"]
    require(header["schema"]==SCHEMA and header["seed"]==SEED and header["script"]==sha(HERE)
            and 1<=n<=300 and 50<=header["files"]<=8192 and 16<=header["width"]<=2048
            and sorted(header["binaries"])==sorted(arms) and len(arms)==len(set(header["binaries"].values()))
            and footer["host_changed"] is False, "Invalid trial metadata")
    rows = {name: [] for name in arms}
    for row, (i, arm) in zip(samples, order(arms, n), strict=True):
        x,y = row["prompts"]
        require(row["trial"]==i and row["arm"]==arm and 0<x<y<6000
                and all(type(row[m]) is int and row[m] >= int(m!="cpu_us") for m in METRICS)
                and row["first_prompt_ns"]<row["answer_ns"], "Invalid observation")
        if i:
            rows[arm].append(row)
    require(footer["summary"]==summarize(rows), "Summary drift")
    return footer["summary"]


if __name__ == "__main__":
    if sys.argv[1:2]==["--fixture"]:
        fixture(Path(sys.argv[2]), int(sys.argv[3]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--arm", nargs=2, action="append", metavar=("NAME","EXECUTABLE"))
        parser.add_argument("--files", type=int, default=8192)
        parser.add_argument("--width", type=int, default=512)
        parser.add_argument("--cycles", type=int, default=100)
        output = parser.add_mutually_exclusive_group(required=True)
        output.add_argument("--out", type=Path)
        output.add_argument("--audit", type=Path)
        args = parser.parse_args()
        if args.out:
            require(args.arm and 1<=args.cycles<=300 and 50<=args.files<=8192 and 16<=args.width<=2048,
                    "Select an arm and bounded fixture size")
            with tempfile.TemporaryDirectory(prefix="project-turn-") as d, args.out.open("x") as log:
                run(args, Path(d), log)
        print(json.dumps(audit(args.out or args.audit), indent=2))
