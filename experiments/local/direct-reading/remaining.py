"""One new block for the final 18 entirely unused pairs, with explicit child exit outcomes."""
from collections import Counter
from hashlib import sha256
import argparse
import json
import os
from pathlib import Path
import platform
import select
import statistics
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import paired as original
from paired import require, wire, run, sha

PREFIX = "0ea21ff2e89cfe6657160c543715feb997207d53a45336310859bd1c05bbb098"
ORDER = original.schedule()


def initial():
    raw = (HERE/"interrupted.jsonl").read_bytes()
    require(sha(raw) == PREFIX, "Wrong partial capture")
    head, *rows = map(json.loads, raw.splitlines())
    require(head["plan"] == original.metadata() and len(rows) == 10
            and [(r["case"], r["label"]) for r in rows] == [(k, a+"-reuse") for k, a in ORDER[:10]]
            and ORDER[10][0] == ORDER[11][0] and len(set(k for k, a in ORDER[12:])) == 18
            and {k for k,a in ORDER[:12]}.isdisjoint(k for k,a in ORDER[12:]), "Unexpected session order")
    return rows


def reap(child):
    # Keep the endpoint and project checks in the original recorder. An
    # observed nonzero exit costs a failed session, even if a value was visible.
    started = time.monotonic_ns()
    pid = int(child.name)
    with os.fdopen(os.pidfd_open(pid), "rb") as handle:
        require(select.select([handle], [], [], 8)[0], "Supervisor survived the terminal")
    found, status = os.waitpid(pid, 0)
    require(found == pid and (os.WIFEXITED(status) or os.WIFSIGNALED(status)),
            "Missing child exit status")
    try:
        os.waitpid(-1, os.WNOHANG)
    except ChildProcessError:
        pass
    else:
        raise AssertionError("Outstanding worker after supervisor exit")
    return dict(supervisor_exit=os.waitstatus_to_exitcode(status),
                after_terminal_us=(time.monotonic_ns()-started)//1000)


def observe(*args):
    results = []
    previous = run.live.reap
    try:
        run.live.reap = lambda child: results.append(reap(child))
        row = run.run(*args)
    finally:
        run.live.reap = previous
    observation, = results
    return dict(row, **observation)


def plan():
    return dict(schema="bolt.direct-reading.remaining/1", original=original.metadata(),
                first=PREFIX, driver=sha(Path(__file__).read_bytes()), skip=12, sessions=36)


def capture(out, roots, model):
    original.environment()
    initial()
    run.check_installs(roots)
    adapter = original.materialize
    require((roots["direct"]/"integrations/local/chat.py").read_bytes() == adapter.create(adapter.load("chat.py")),
            "Adapter changed")
    text = plan()
    tasks = original.dataset()
    with out.open("xb") as stream:
        digest = sha256()

        def emit(row):
            raw = wire(row)
            stream.write(raw)
            stream.flush()
            digest.update(raw)

        emit(dict(plan=text, host=dict(kernel=platform.release(), machine=platform.machine(),
                                      quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip())))
        for i, (key, name) in enumerate(ORDER[12:], 1):
            task = tasks[key]
            emit(observe(name+"-reuse", roots[name], model, key, task["files"], task["question"]))
            print(i, "of 36 observed", flush=True)
        run.check_installs(roots)
        require(plan() == text and original.dataset() == tasks, "Inputs changed")
        emit(dict(sha256=digest.hexdigest(), sessions=36))


def groups(records, tasks, finished):
    result = {}
    for r in records:
        score = original.verify(r, tasks[r["case"]])
        if finished:
            require(type(r["supervisor_exit"]) is int and -127 < r["supervisor_exit"] < 256
                    and type(r["after_terminal_us"]) is int and 0 <= r["after_terminal_us"] <= r["close_us"],
                    "Missing child status")
        r.update(score)
    for tag in original.TAGS:
        raw = [r for r in records if r["label"] == tag+"-reuse"]
        totals = Counter()
        outcomes = {}
        lost = []
        for r in raw:
            totals.update({k:v for k,v in r["usage"].items() if v is not None})
            position = "missing" if r["missing"] else "present"
            if r.get("supervisor_exit", 0):
                lost.append([r["case"], r["supervisor_exit"], r["close_us"], r["outcome"]])
                r["outcome"] = "shutdown_failed"
            outcomes.setdefault(position, {}).setdefault(r["outcome"], []).append(r["case"])
        seen = [c["cached_input"] for r in raw for c in r["calls"] if c and c["cached_input"] is not None]
        result[tag] = dict(n=len(raw), results=outcomes, shutdown_failures=lost, usage=dict(totals),
                           reported=len(seen), hits=sum(t > 0 for t in seen),
                           p50_s=round(statistics.median(r["wall_us"] for r in raw)/1e6, 3),
                           worker_peak_kib=max(r["peer_kib"]["VmHWM"] for r in raw),
                           controller_sample_kib=max(r["controller_pss_kib"] for r in raw),
                           totals_s={k:round(sum(r[k+"_us"] for r in raw)/1e6, 3)
                                     for k in ("setup", "open", "wall", "close")})
    return result


def audit(path):
    require(path.stat().st_size <= 1 << 20, "Unexpected size")
    raw = path.read_bytes()
    head, *rows, end = map(json.loads, raw.splitlines())
    require(head["plan"] == plan() and raw == b"".join(wire(r) for r in (head,*rows,end))
            and end == dict(sha256=sha(raw[:-len(wire(end))]), sessions=36)
            and [(r["case"],r["label"]) for r in rows] == [(k,a+"-reuse") for k,a in ORDER[12:]],
            "Incomplete block")
    earlier = initial()
    require(len({r["receipt"] for r in earlier + rows}) == 46, "Repeated receipt")
    tasks = original.dataset()
    return dict(interrupted=groups(earlier, tasks, False), remaining=groups(rows, tasks, True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    kind = parser.add_mutually_exclusive_group(required=True)
    kind.add_argument("--capture", type=Path)
    kind.add_argument("--audit", type=Path)
    parser.add_argument("--standard", type=Path)
    parser.add_argument("--direct", type=Path)
    parser.add_argument("--gguf", type=Path)
    args = parser.parse_args()
    if args.capture:
        capture(args.capture, {k:getattr(args, k) for k in original.TAGS}, args.gguf)
    print(json.dumps(audit(args.capture or args.audit), sort_keys=True))


if __name__ == "__main__":
    main()
