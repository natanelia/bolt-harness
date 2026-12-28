#!/usr/bin/env python3
"""First answer from a frozen CPU model via two real Linux terminal launchers. No grading in the loop."""
import argparse
from collections import Counter
import ctypes
import json
import os
from pathlib import Path
import random
import re
import statistics
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT/"scripts"))
import bench_peer as lab
import check_local_chat as live
from check_chat import terminal
from check_statusline import Chat, require
from local_transfer import cite, revision, scope, sha, wire

CASES = HERE.parent / "held-reads/cases.json"
SUITE = "40466c8a23cd3acce71bc6f5a03c0dbd9172263443850afcfec711bfa457f23d"
BH = "486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10"
PEER = "8de03fc7cefc941ef758c63cf29e81221b050399ec6dece1e884ddfb63428d3a"
PINS = {
    "ordinary": ["7452550e89f46ec76d30aca5219fa0cfa1c6fb1f8b9e7e3ad7ef3243495685b8",
                 "f4946d81983afa348cf4ae9c288980217f06ba6f67560788c76d5ec3c841858d"],
    "permissions": ["f851476002b08f7a238803f95131585935c49995dd7f60f4034fd3f829d3ebd0",
                    "e30588f0b52b2bdf6ce6f262ca5a3dede4c56d8c6f10f761f3cd5405301f9148"],
}
MODULES = ["bench_peer", "bench_port_session", "check_local_chat", "check_chat", "check_statusline",
           "local_transfer", "compare"]
PROBE = dict(id="welcome", files={"label.ts": "export const color = 'Grey';\n"},
             question="What value does color have? Cite the declaration.", path="label.ts", expected="Grey", line=1)
SEED = 802623
REQ = ["local_requests", "guest_attempts", "checks", "edits", "codex_invocations",
       "chatgpt_requests", "api_key_calls"]
ACCOUNT = ["input_tokens", "output_tokens", "cached_input_tokens", "reported_turns"]


def read_suite():
    raw = CASES.read_bytes()
    require(sha(raw) == SUITE, "Changed cases")
    entries = json.loads(raw)
    require(sorted(row["id"] for row in entries) == [f"h{i:02d}" for i in range(1, 9)], "Missing case")
    for case in entries:
        names = case["files"]
        require(set(case) == {"id", "files", "question", "expected", "path", "line"} and 2 <= len(names) <= 4
                and all(re.fullmatch(r"[A-Za-z0-9_-]+\.(ts|js|py)", p) and 0 < len(s.encode()) <= 4096
                        for p, s in names.items())
                and case["path"] in names and type(case["line"]) is int
                and 1 <= case["line"] <= len(names[case["path"]].splitlines())
                and type(case["expected"]) is str and 0 < len(case["expected"]) <= 128, "Unexpected input")
        q = case["question"]
        require(0 < len(q.encode()) <= 1024 and not q.startswith("/")
                and all(c.isprintable() or c == "\n" for c in q), "Unsafe PTY input")
    return {c["id"]: c for c in entries}


def schedule():
    gen = random.Random(SEED)
    names = [f"h{i:02d}" for i in range(1, 9)]
    gen.shuffle(names)
    shift = [0, 1] * 4
    gen.shuffle(shift)
    return [(name, list(PINS)[order ^ i]) for name, order in zip(names, shift) for i in [0, 1]]


def source():
    return {str(p.relative_to(ROOT)): sha(p.read_bytes())
            for p in [HERE/"study.py", *(ROOT/"scripts"/(m+".py") for m in MODULES)]}


def pins(home, label):
    names = ("bh-local", "integrations/local/chat.py", "bh", "integrations/local/peer.py")
    require([sha((home/f).read_bytes()) for f in names] == PINS[label]+[BH, PEER], "Wrong installed app")


def profile(install, home, weights, reuse):
    start = lab.now()
    folder = home / ".config/bolt-local"
    folder.mkdir(parents=True, mode=0o700)
    target = folder/"coder.json"
    argv = [sys.executable, "-IB", install/"integrations/local/chat.py", install/"bh", "--gguf", weights,
            "--sha256", live.MODEL, "--save-profile", target]
    p = subprocess.run(argv+(["--reuse-prefix"] if reuse else []), cwd=home/"project", env=dict(HOME=str(home)),
                       stdin=subprocess.DEVNULL, timeout=60, capture_output=True)
    require(p.returncode == 0 and target.stat().st_mode & 0o777 == 0o600, "Setup failed")
    conf = json.loads(target.read_bytes())
    require(conf["reuse_prefix"] is reuse and conf["model"] == live.MODEL and conf["threads"] == 2
            and conf["memory_mib"] == 4096 and not conf["guided"] and not conf["fixture"], "Different profile")
    return lab.now() - start


def explain(binary, home, journal):
    p = subprocess.run([binary, "--json", "--state", journal.parent, "explain", journal.stem],
                       env=dict(HOME=str(home), PATH=""), cwd=home/"project", timeout=12,
                       stdin=subprocess.DEVNULL, capture_output=True)
    events = [json.loads(line) for line in p.stdout.splitlines()]
    last = events[-1]
    require(not p.stderr and last["event"] == "terminal" and last["exit"] == p.returncode
            and sum(e["event"] == "terminal" for e in events) == 1
            and all(e["schema"] == "bolt.event/1" and e["seq"] == i for i, e in enumerate(events, 1)),
            "Missing terminal receipt")
    r = last["receipt"]
    require(r["task"] == journal.stem and r["status"] == last["status"] and r["exit"] == last["exit"]
            and r["provider"] == "local" and not r["contract"], "Unexpected receipt")
    facts = {k: r[k] for k in ["base", "candidate", "scope", "status", "exit", "host_changes", "elapsed_us"]}
    spans = [e["data"] for e in events if e.get("operation") == "timing" and e["data"]["operation"] == "local"]
    facts["calls"] = [s["metrics"].get("tokens") for s in spans]
    facts.update(answer=sha(r.get("answer", "").strip().encode()), refs=r.get("references", []),
                 patch_bytes=sum(len(e["part"].encode()) for e in events if e["event"] == "patch"),
                 unresolved=len(r["unresolved_effects"]), model=r["local"]["model"], fixture=r["local"]["fixture"],
                 controller_pss_kib=r["memory"].get("controller_pss_peak_sample_kib"),
                 usage={k: r["usage"].get(k) for k in REQ+ACCOUNT})
    return facts


def snapshot(project):
    return {p.name: (p.stat(), p.read_bytes()) for p in project.iterdir() if p.is_file() and not p.is_symlink()}


def same(project, before):
    after = snapshot(project)
    return (set(p.name for p in project.iterdir()) == set(after) == set(before) and
            all(a.st_ino == b.st_ino and a.st_ctime_ns == b.st_ctime_ns and a.st_mtime_ns == b.st_mtime_ns
                and a.st_mode == b.st_mode and a.st_nlink == b.st_nlink == 1 and after[k][1] == before[k][1]
                for k in after for a, b in [(after[k][0], before[k][0])]))


def run(label, folder, weights, name, files, question, exercise=False):
    # Only the question and source files go to the project. No grade, target span or expected value.
    with tempfile.TemporaryDirectory(prefix="bolt-read-", dir="/tmp") as tmp:
        home = Path(tmp)
        project = home/"project"
        project.mkdir(mode=0o700)
        for path, body in files.items():
            (project/path).write_bytes(body.encode())
            (project/path).chmod(0o600)
        before = snapshot(project)
        setup_us = profile(folder, home, weights, exercise)
        worker = None
        seen = set()
        rows = []
        try:
            with terminal(folder/"bh-local", home, []) as (p, fd, start):
                chat = Chat(fd, p, False)
                require("Local" in chat.prompt(b"", None)[-1], "Missing local indicator")
                open_us = (time.monotonic_ns() - start) // 1000
                require(Path(f"/proc/{p.pid}/exe").samefile(folder/"bh"), "Wrong terminal")
                worker = live.child_process(p.pid)
                require((worker/"exe").samefile(folder/"bh-local"), "Early inference")
                live.permission(chat, b"r", "Read only")
                for turn in range(2 if exercise else 1):
                    if turn:
                        live.permission(chat, b"s", "Sandboxed")
                        live.permission(chat, b"r", "Read only")
                    sent = lab.now()
                    prompt = question.encode()
                    data = live.answer(fd, 240, b"\x1b[200~"+prompt+b"\x1b[201~\r")
                    wall = lab.now() - sent
                    require((worker/"exe").samefile(sys.executable) and "libllama" in (worker/"maps").read_text()
                            and str(weights) in (worker/"maps").read_text(), "No native peer")
                    journals = set(home.rglob("*.bolt"))
                    fresh, = journals - seen
                    require(seen < journals, "Lost journal")
                    seen = journals
                    facts = explain(folder/"bh", home, fresh)
                    if exercise:
                        facts.update(shown_value=b"Grey" in data, shown_path=b"label.ts:1" in data)
                    facts.update(label=label, case=name, turn=turn, wall_us=wall, receipt=sha(fresh.read_bytes()),
                                 setup_us=setup_us if not turn else 0, open_us=open_us if not turn else 0,
                                 terminal_bytes=len(data), peer_kib=lab.peer_memory(worker.name),
                                 unchanged=same(project, before))
                    rows.append(facts)
                require(os.write(fd, b"\x15/exit\r") == 7, "Short exit")
        finally:
            if worker is not None:
                live.reap(worker)
        require(same(project, before), "Project changed")
        return rows


def grade(row, case):
    start = revision(case["files"], False)
    valid = row["base"] == start and row["scope"] == scope(case, False)
    valid = (valid and row["unchanged"] and row["candidate"] is None and not row["unresolved"]
             and not row["patch_bytes"] and not row["host_changes"])
    ok = row["answer"] == sha(case["expected"].encode())
    cited = bool(row["refs"]) and all(cite(case, r, case["files"], start) for r in row["refs"])
    return dict(value=ok, cited=cited, clean=valid,
                delivered=ok and cited and valid and row["status"] == "answered" and row["exit"] == 0)


def check(row, case):
    u = row["usage"]
    require(set(u) == set(REQ + ACCOUNT) and type(u["local_requests"]) is int and 0 < u["local_requests"] < 128
            and all(u[k] == 0 for k in REQ[1:])
            and all(u[k] is None or type(u[k]) is int and u[k] >= 0 for k in ACCOUNT),
            "Unexpected work")
    require(row["model"] == live.MODEL and row["fixture"] is False and row["case"] == case["id"]
            and row["label"] in PINS and row["status"] in ("answered", "partial", "blocked", "failed", "budget",
                                                           "provider", "network")
            and all(re.fullmatch(r"[0-9a-f]{64}", row[k]) for k in ("receipt", "answer"))
            and all(type(row[k]) is int and row[k] > 0 for k in ("wall_us", "terminal_bytes", "elapsed_us"))
            and row["wall_us"] >= row["elapsed_us"] and 0 < row["terminal_bytes"] < 65536
            and row["peer_kib"]["VmHWM"] >= row["peer_kib"]["VmRSS"] > 0,
            "Invalid record")
    reports = [c for c in row["calls"] if c is not None]
    require(len(row["calls"]) == u["local_requests"] and len(reports) == u["reported_turns"]
            and all(u[k+"_tokens"] == sum(c[k] for c in reports) for k in ("input", "output"))
            and all(c["cached_input"] is None or 0 <= c["cached_input"] <= c["input"] for c in reports)
            and sum(c["cached_input"] or 0 for c in reports) == (u["cached_input_tokens"] or 0),
            "Meter mismatch")
    result = grade(row, case)
    require(result["clean"], "Changed scope, state or project")
    return result


def validate(path, probe=False):
    data = path.read_bytes()
    rows = list(map(json.loads, data.splitlines()))
    require(data == b"".join(map(wire, rows)), "Malformed records")
    header, *rows = rows
    require(header == metadata(probe), "Unrecognized study")
    order = [(PROBE["id"], "permissions")] * 2 if probe else schedule()
    cases = {PROBE["id"]: PROBE} if probe else read_suite()
    require([(r["case"], r["label"]) for r in rows] == order, "Missing or repeated trial")
    require(len(set(r["receipt"] for r in rows)) == len(rows), "Repeated receipt")
    output = {}
    for i, row in enumerate(rows):
        turn = i if probe else 0
        require(row["turn"] == turn and (row["setup_us"] > 0 and row["open_us"] > 0 if not turn else
                                        row["setup_us"] == row["open_us"] == 0), "Setup mismatch")
        row.update(check(row, cases[row["case"]]))
    for label in sorted({r["label"] for r in rows}):
        group = [r for r in rows if r["label"] == label]
        tokens = {k: (None if any(r["usage"][k] is None for r in group)
                      else sum(r["usage"][k] for r in group)) for k in ["local_requests"]+ACCOUNT}
        output[label] = dict(n=len(group), status=dict(Counter(r["status"] for r in group)),
                             passed=[r["case"] for r in group if r["delivered"]],
                             value=sum(r["value"] for r in group), cited=sum(r["cited"] for r in group),
                             median_s=round(statistics.median(r["wall_us"] for r in group)/1e6, 3),
                             peer_high_kib=max(r["peer_kib"]["VmHWM"] for r in group),
                             **tokens)
    return output


def metadata(probe):
    return dict(schema="bolt.launcher-reads/1", suite=sha(wire(PROBE)) if probe else SUITE, probe=probe,
                controller=BH, model=live.MODEL, peer=PEER, pins=PINS, method=source(), reuse=probe,
                threads=2, seed=None if probe else SEED)


def capture(args):
    require(sys.platform == "linux" and sys.version_info >= (3, 11)
            and ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0, "Linux subreaper required")
    require(len(os.sched_getaffinity(0)) == 2, "Pin this run to two CPUs")
    model = args.gguf.resolve(strict=True)
    homes = {k: getattr(args, k).resolve(strict=True) for k in PINS}
    for label, folder in homes.items():
        pins(folder, label)
    require(lab.sha(model) == live.MODEL, "Wrong model")
    cases = {PROBE["id"]: PROBE} if args.probe else read_suite()
    with args.capture.open("xb", buffering=0) as f:
        def record(value):
            message = wire(value)
            require(f.write(message) == len(message), "Short record")
            os.fsync(f.fileno())
        record(metadata(args.probe))
        order = [(PROBE["id"], "permissions")] if args.probe else schedule()
        for i, (name, label) in enumerate(order, 1):
            print(f"Trial {i}/{len(order)} {name} {label}", flush=True)
            case = cases[name]
            for row in run(label, homes[label], model, name, case["files"], case["question"], args.probe):
                record(row)
        for label, folder in homes.items():
            pins(folder, label)
        require(lab.sha(model) == live.MODEL, "Changed model")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", action="store_true", help="Two welcome turns with explicit prefix retention")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--audit", type=Path)
    group.add_argument("--capture", type=Path)
    for name in [*PINS, "gguf"]:
        parser.add_argument("--"+name, type=Path)
    args = parser.parse_args()
    if args.capture:
        if any(not getattr(args, k) for k in [*PINS, "gguf"]):
            parser.error("Provide both installs and the model")
        capture(args)
    print(json.dumps(validate(args.audit or args.capture, args.probe), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
