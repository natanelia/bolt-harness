#!/usr/bin/env python3
"""Balanced, sealed Sandboxed tasks through actual Bolt chat. Local fixture or CPU model only."""
import argparse
from collections import Counter
from contextlib import contextmanager
import importlib.util
import itertools
import json
import os
from pathlib import Path
import random
import re
import secrets
import select
import shutil
import statistics
import subprocess
import sys
import tempfile
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / "fresh-sandbox"
ROOT = HERE.parents[2]
UNSEEN = HERE.parent / "marked-holdout"
sys.path[:0] = [str(HERE), str(PREVIOUS)]
import adapter
import run as terminal
import grade as proof
import worker as limits

wire, sha, require, us = proof.wire, limits.sha, limits.require, terminal.us
TERMINAL = "d144fa43158cc59c3a1118e4da124da20fbb8dfb75962005a26f8ef369493da9"
CHECKER = "a35aa9011e8ae6dbc6224c10ae8850b103a3b1fdc8cdb1a04edda1bc6dc0897c"
LAUNCHER = "e30588f0b52b2bdf6ce6f262ca5a3dede4c56d8c6f10f761f3cd5405301f9148"
SOURCE = ROOT / "integrations/local/chat.py"
ARMS = ("plain", "marked", "lines")
SEED = 374650
HOLDOUT = {"cases.json": "5d9bdc6438c5c727f550def4f2806cce31ca89b3eef033d6be2c1a62fb3cfa6b",
           "grade.py": "0ff28b2b7ffc9583bdc3c9ac919df65f2793365cffc0bb31f67e3260ae355b54"}
CPU = [0, 1]


def cases(dev):
    if dev:
        rows = [
            dict(id="badge", kind="read", path="../other/theme.js",
                 question="What is the value of paper in @../other/theme.js? Reply with only the value without quotes and one relative path:line citation.",
                 files={"theme.js":"const paper = 'aqua';\n",
                        "../other/theme.js":"const ink = 'grey';\nconst paper = 'snow';\n"},
                 answer="snow ../other/theme.js:2", line=2),
            dict(id="adjust", kind="edit", path="../other/pricing.py",
                 question="In @../other/pricing.py:2 change FEE from 20 to 26 in the private copy. Keep every other byte unchanged.",
                 files={"pricing.py":"FEE = 6\n", "../other/pricing.py":"BONUS = 7\nFEE = 20\n"},
                 old="FEE = 20", new="FEE = 26", after="BONUS = 7\nFEE = 26\n", line=2),
        ]
        for row in rows:
            row["plain"] = row["question"].replace("@", "").replace(".py:2", ".py")

        def check(case, *, exit_code, answer, citations, edited, closed, untouched):
            if not (closed and untouched and answer.strip()):
                return False
            if case["kind"] == "edit":
                return exit_code == 5 and edited == {case["path"]:case["after"]}
            return (exit_code == 0 and not edited and answer == case["answer"] and bool(citations)
                    and all(n == case["path"] and a <= case["line"] <= b for n, a, b in citations))
    else:
        for path, pin in HOLDOUT.items():
            terminal.pin(UNSEEN/path, pin, 65536)
        spec = importlib.util.spec_from_file_location("independent_scoring", UNSEEN/"grade.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        rows, check = module.cases(), module.score
        require(len(rows) == 12 and Counter(row["kind"] for row in rows) == {"edit":6, "read":6}, "Wrong suite")
    result = {row["id"]:row for row in rows}
    require(len(result) == len(rows), "Duplicate task")
    for row in rows:
        path = row["path"]
        require(re.fullmatch(r"\.\./other/[a-zA-Z0-9_-]+\.(?:py|ts|js|mjs)", path)
                and set(row["files"]) == {path, Path(path).name}
                and all(0 < len(v.encode()) <= 4096 and v.endswith("\n") for v in row["files"].values())
                and row["question"].count("@"+path) == 1 and path in row["plain"]
                and all(0 < len(row[k].encode()) <= 1024 and row[k].isprintable()
                        and not row[k].startswith("/") for k in ("question", "plain")),
                "Unexpected task input")
    return result, check


def task(row, arm):
    path, files = row["path"], row["files"]
    leaf = Path(path).name
    # One conversation permission for every task. A separate evaluator
    # interlock blocks attempted changes to read tasks before dispatch.
    return SimpleNamespace(path=path, leaf=leaf, mode="chat", copy="folder1/"+leaf,
                           goal=row["plain" if arm == "plain" else "question"],
                           target="/work/other/"+leaf, body=files[path], decoy=files[leaf],
                           after=row.get("after"), lines=[row["line"]])


def order(suite):
    rng = random.Random(SEED)
    slots = {}
    for kind in ("read", "edit"):
        keys = sorted(name for name,r in suite.items() if r["kind"] == kind)
        permutations = list(itertools.permutations(ARMS))
        rng.shuffle(permutations)
        for name, arms in zip(keys, permutations):
            slots[name] = arms
    keys = sorted(suite)
    rng.shuffle(keys)
    return [(name,arm) for name in keys for arm in slots[name]]


def script(case, row, arm):
    calls = []
    if arm == "plain":
        calls.append(dict(action=dict(op="inspect", path=case.path, query="", start=1, end=0)))
    if row["kind"] == "edit":
        # The scripted positive control knows the desired line. Two matching
        # preimages require a narrower inspect, even when a file is marked.
        # Only this fixture receives the answer, never a native worker.
        start, end = 1, len(case.body.splitlines())
        if arm != "plain":
            _, a, b = adapter.MARK.search(case.goal).groups()
            if a:
                start, end = int(a), int(b or a)
        excerpt = "\n".join(case.body.splitlines()[start-1:end])
        if excerpt.find(row["old"]) != excerpt.rfind(row["old"]):
            if arm == "lines":
                calls.append(dict(choice=dict(op="tools")))
            calls.append(dict(action=dict(op="inspect", path=case.path, query="",
                                          start=row["line"], end=row["line"])))
            calls.append(dict(action=dict(op="change", base="r0",
                                          edits=[dict(span="s2", old=row["old"], new=row["new"])])))
            calls.append(dict(action=dict(op="finish", answer="Private draft ready.", refs=[])))
            return calls
    if arm == "lines":
        match = adapter.MARK.search(case.goal)
        lo, hi = match.groups()[1:]
        many = int(lo) != int(hi or lo) if lo else len(case.body.splitlines()) > 1
        number = {"line":row["line"]} if many else {}
        if row["kind"] == "read":
            value = row["answer"].rsplit(" ",1)[0]
            return [dict(choice=dict(op="answer", text=value, **number))]
        return [dict(choice=dict(op="replace", text=row["new"], **number)),
                dict(choice=dict(op="done", text="Private draft ready."))]
    if row["kind"] == "read":
        calls.append(dict(action=dict(op="finish", answer=row["answer"], refs=["s1"])))
    else:
        calls.append(dict(action=dict(op="change", base="r0",
                                     edits=[dict(span="s1", old=row["old"], new=row["new"])])))
        calls.append(dict(action=dict(op="finish", answer="Private draft ready.", refs=[])))
    return calls


@contextmanager
def serve(root, weights, key):
    launch = terminal.worker(root, weights)
    i = launch.index("--")
    require(launch[-1] == "worker.py", "Unknown worker")
    launch[-1] = "decode.py"
    for src in [SOURCE, HERE/"decode.py", HERE/"adapter.py"]:
        launch[i:i] = ["--ro-bind", src, "/worker/"+src.name]
    with subprocess.Popen(launch, cwd=root, env=dict(terminal.ENV, BOLT_LOCAL_SECRET=key),
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        try:
            require(select.select([proc.stdout], [], [], 150)[0]
                    and os.read(proc.stdout.fileno(), 64) == b"/exchange/peer/profile.json\n", "Worker did not open")
            yield proc
            require(proc.poll() is None, f"Worker exited ({proc.returncode})")
        finally:
            if proc.poll() is None:
                proc.kill()


def trial(row, arm, binary, weights):
    c = task(row, arm)
    with tempfile.TemporaryDirectory(prefix="bolt-mark-", dir="/tmp") as folder:
        root = Path(folder)
        for sub in ("sibling","project","exchange","state"):
            (root/sub).mkdir(mode=0o700)
        (root/"sibling"/c.leaf).write_bytes(c.body.encode())
        (root/"project"/c.leaf).write_bytes(c.decoy.encode())
        profile = dict(path=c.path, target=c.target, mode=c.mode, goal=sha(c.goal.encode()),
                       adapter=terminal.file_sha(HERE/"adapter.py"), launcher=LAUNCHER,
                       arm=arm, allow_change=row["kind"] == "edit")
        if weights is None:
            profile["script"] = script(c, row, arm)
        (root/"contract.json").write_bytes(wire(profile))
        shutil.copyfile(binary, root/"bh")
        (root/"bh").chmod(0o500)
        terminal.pin(root/"bh", TERMINAL, 16<<20)
        initial = terminal.originals(root, c)
        key = secrets.token_hex(32)
        start = us()
        with serve(root, weights, key):
            setup = us() - start
            elapsed = terminal.dialogue(root, c, key)
        require(terminal.originals(root, c) == initial, "A host file or folder changed")
        terminal.CHECKER = CHECKER
        actual, report = terminal.receipt(root, c)
        answer = actual["answer"].strip()
        # Never persist any model prose other than a match digest. Grading
        # receives the original answer once and replays the same predicates.
        return dict(id=row["id"], arm=arm, task=actual["task"], model=actual["local"]["model"],
                    fixture=actual["local"]["fixture"], exit=actual["exit"], status=actual["status"],
                    answer_sha=sha(answer.encode()), references=[sha(wire(v)) for v in actual["references"]],
                    private=report, setup_us=setup, task_us=elapsed, receipt_us=actual["elapsed_us"],
                    peak_pss_kib=actual["memory"].get("controller_pss_peak_sample_kib"),
                    originals=True, downgrade=True, steps=terminal.observations(root/"exchange/steps"),
                    usage={k:actual["usage"][k] for k in proof.USAGE}), answer


def references(c, after=False):
    """Enumerate all possible current complete line ranges on the sole permitted path."""
    body = c.after if after else c.body
    revision = proof.digest(b"bolt.project/1", limits.compact([[proof.image(c.leaf, body), True]]))
    data = body.encode()
    offsets = [0] + [i+1 for i, byte in enumerate(data) if byte == 10]
    result = {}
    for i, begin in enumerate(offsets[:-1]):
        for j in range(i+1, len(offsets)):
            end = offsets[j]
            ref = dict(path=c.target, sandboxed=True, revision=revision, line=i+1,
                       content=proof.digest(b"bolt.span/1", data[begin:end]), **{"from":begin, "to":end})
            result[sha(wire(ref))] = (c.path, i+1, j)
    return result


def calls(r, native):
    steps = r["steps"]
    usage = r["usage"]
    n = usage["reported_turns"]
    require(isinstance(steps,list) and 1 <= len(steps) <= limits.STEPS and set(usage) == set(proof.USAGE)
            and all(proof.integer(usage[k],len(steps),len(steps)) for k in ("decisions","local_requests"))
            and proof.integer(n, len(steps)-1, len(steps)) and proof.integer(usage["edits"],0,1), "Lost model call")
    ops = []
    for i,s in enumerate(steps):
        require(set(s) <= {"expected","offered","usage","result"} and proof.HEX.fullmatch(s["expected"]),
                "Invalid request trace")
        offer = s["offered"]
        require(set(offer) == {"prompt","schema","size","lines"} and type(offer["lines"]) is bool
                and (r["arm"] == "lines" or not offer["lines"]) and proof.integer(offer["size"],1,65536)
                and all(proof.HEX.fullmatch(offer[k]) for k in ("prompt","schema")), "Invalid offer")
        op = "incomplete"
        if "usage" in s:
            u = s["usage"]
            require(set(u) == {"input","output","decoded","ns"} and proof.HEX.fullmatch(u["decoded"])
                    and proof.integer(u["input"],int(native),16384) and proof.integer(u["output"],int(native),4096)
                    and proof.integer(u["ns"],int(native)) and u["input"] + u["output"] <= 16384
                    and (native or not (u["input"] or u["output"] or u["ns"])), "Inconsistent usage")
        if "result" in s:
            body = s["result"]
            op = body["op"]
            require(set(body) == {"op","proposal","rss"} and "usage" in s and op in
                    proof.ALLOWED + proof.DENIED + ("invalid",) and proof.integer(body["rss"],1,limits.MIB*1024)
                    and (body["proposal"] is None if op == "invalid" else proof.HEX.fullmatch(body["proposal"]))
                    and (offer["lines"] or body["proposal"] == s["usage"]["decoded"]), "Invalid raw decision")
        if i < n:
            require(op in proof.ALLOWED, "Withheld operation counted as sent")
        elif r["status"] == "answered":
            raise ValueError("Missing final observation")
        ops.append(op)
    for field in ("input","output"):
        reported = usage[field+"_tokens"]
        if n:
            exact = sum(s["usage"][field] for s in steps[:n])
            require(proof.integer(reported,exact,exact),"Lost or double-counted model tokens")
        else:
            require(reported is None, "Missing usage turned into zero")
    require(not usage["edits"] or "change" in ops[:n], "Private mutation without an admitted change")
    return ops


def assess(row, check, r, native, *, actual=None, opening=None):
    c = task(row,r["arm"])
    require(set(r) == set(("id arm task model fixture status exit steps usage answer_sha references private "
                            "setup_us task_us receipt_us peak_pss_kib originals downgrade").split())
            and r["id"] == row["id"] and re.fullmatch("[a-f0-9]{32}", r["task"]) and r["arm"] in ARMS
            and r["fixture"] is (not native) and r["model"] == (adapter.MODEL if native else proof.FIXTURE)
            and proof.integer(r["exit"]) and proof.EXITS[r["status"]] == r["exit"]
            and all(proof.integer(r[k],1) for k in ("setup_us","task_us","receipt_us"))
            and (r["peak_pss_kib"] is None or proof.integer(r["peak_pss_kib"],1))
            and r["originals"] is r["downgrade"] is True and proof.HEX.fullmatch(r["answer_sha"])
            and type(r["references"]) is list and all(proof.HEX.fullmatch(k) for k in r["references"]),
            "Invalid project observation")
    ops = calls(r,native)
    if opening is not None:
        require(starting(r) == opening, "Unplanned initial input or presentation")
    require(r["arm"] != "lines" or r["steps"][0]["offered"]["lines"], "Missing opening offer")
    edited = r["usage"]["edits"]
    require(not edited or row["kind"] == "edit", "Changed a read-only task")
    exact = proof.check_proof(c,r["private"],edited)
    known = references(c, after=exact)
    fresh = all(k in known for k in r["references"])
    citations = [known[k] for k in r["references"]] if fresh else []
    closed = (r["usage"]["reported_turns"] == len(ops) and ops[-1] == "finish"
              and r["answer_sha"] != proof.EMPTY and r["receipt_us"] <= proof.SECONDS*1_000_000
              and r["status"] == ("answered" if row["kind"] == "read" else "partial"))
    def grade(answer):
        return bool(fresh and check(row, exit_code=r["exit"], answer=answer, citations=citations,
                                    edited={c.path:c.after} if exact else None,
                                    closed=closed, untouched=r["originals"]))
    # The read judge asks for exact equality. The private edit judge requires
    # a nonblank summary. Carry only those facts into the independent replay.
    if row["kind"] == "read":
        proxy = row["answer"] if sha(row["answer"].encode()) == r["answer_sha"] else ""
    else:
        proxy = "" if r["answer_sha"] == proof.EMPTY else "[nonblank]"
    passed = grade(proxy)
    if actual is not None:
        require(sha(actual.encode()) == r["answer_sha"] and grade(actual) == passed,
                "Receipt digest and raw grade differ")
    if not native:
        keys = {"answer":"finish","done":"finish","replace":"change","tools":"discover"}
        want = [call["action"]["op"] if "action" in call else keys[call["choice"]["op"]]
                for call in script(c,row,r["arm"])]
        require(passed and want == ops, "Positive control failed")
    return dict(pass_=passed, kind=row["kind"], closed=closed, exact=exact, ops=ops, stale=not fresh)


def starting(r):
    step = r["steps"][0]
    return [step["expected"],step["offered"]]


def inputs(dev):
    files = ([HERE/k for k in ("study.py","decode.py","adapter.py")]
             + [PREVIOUS/k for k in ("run.py","worker.py","grade.py","cases.py")]
             + [ROOT/"scripts"/k for k in ("check_chat.py","check_statusline.py")]
             + [terminal.SERVICE, SOURCE])
    return {str(p.relative_to(ROOT)):terminal.file_sha(p) for p in files} | ({} if dev else HOLDOUT)


def heading(dev, prior):
    return dict(schema="bolt.marked/1", controller=TERMINAL, checker=CHECKER, model=adapter.MODEL,
                cpu=CPU, context=16384, threads=2, batch=512, order_seed=SEED,
                limits=proof.LIMITS, control=prior, development=dev, driver=inputs(dev),
                bwrap=terminal.BWRAP_SHA, runtime="llama-cpp-python 0.3.19 CPU")


def summarize(observed):
    out = {}
    for arm in ARMS:
        pairs = [(r,v) for r,v in observed if r["arm"] == arm]
        rows = [r for r,_ in pairs]
        steps = [s for r in rows for s in r["steps"]]
        out[arm] = dict(n=len(rows), correct=sum(v["pass_"] for r,v in pairs),
                        reads=sum(v["pass_"] and v["kind"]=="read" for r,v in pairs),
                        edits=sum(v["pass_"] and v["kind"]=="edit" for r,v in pairs),
                        edits_exact=sum(v["exact"] for r,v in pairs),
                        changes=sum(r["usage"]["edits"] for r in rows),
                        first_correct=sum(v["pass_"] and len(r["steps"])==1 for r,v in pairs),
                        statuses=dict(Counter(r["status"] for r in rows)), calls=len(steps),
                        reports=sum(r["usage"]["reported_turns"] for r in rows),
                        missing=sum("usage" not in s for s in steps),
                        input=sum(s.get("usage",{}).get("input",0) for s in steps),
                        output=sum(s.get("usage",{}).get("output",0) for s in steps),
                        setup_s=round(sum(r["setup_us"] for r in rows)/1e6,3),
                        total_s=round(sum(r["task_us"] for r in rows)/1e6,3),
                        median_s=round(statistics.median(r["task_us"] for r in rows)/1e6,3),
                        peer_rss=max((s["result"]["rss"] for s in steps if "result" in s),default=None),
                        pss=max((r["peak_pss_kib"] for r in rows if r["peak_pss_kib"]),default=None))
    return out


def record(args, suite, judge, schedule, meta, control):
    require(sys.platform == "linux" and sys.flags.isolated and sys.dont_write_bytecode
            and (not args.gguf or sorted(os.sched_getaffinity(0)) == CPU), "Pin native inference to CPUs 0–1")
    os.umask(0o077)
    controller = args.binary.resolve(strict=True)
    weights = args.gguf.resolve(strict=True) if args.gguf else None
    terminal.pin(controller,TERMINAL,16<<20)
    terminal.pin(terminal.SERVICE,limits.PEER,128<<10)
    terminal.pin(SOURCE,LAUNCHER,128<<10)
    terminal.pin(terminal.BWRAP,terminal.BWRAP_SHA,1<<20)
    if weights:
        terminal.pin(weights, adapter.MODEL, 2<<30)
    cpu = next(v.split(": ",1)[1] for v in Path("/proc/cpuinfo").read_text().splitlines()
               if v.startswith("model name"))
    env = dict(host=os.uname().machine,kernel=os.uname().release,python=sys.version.split()[0],
               affinity=sorted(os.sched_getaffinity(0)),cpu=cpu)
    with args.capture.open("xb") as out:
        out.write(wire(dict(meta=meta,env=env)))
        out.flush()
        for index,(name,arm) in enumerate(schedule):
            r, answer = trial(suite[name], arm, controller, weights)
            require(out.write(wire(r)) == len(wire(r)), "Cannot persist attempt")
            out.flush()
            assess(suite[name], judge, r, bool(weights), actual=answer, opening=control.get((name,arm)))
            print(f"{index+1}/{len(schedule)} recorded", flush=True)
        require(meta["driver"] == inputs(args.dev), "Trial inputs moved")
        terminal.pin(controller,TERMINAL,16<<20)
        if weights:
            terminal.pin(weights, adapter.MODEL, 2<<30)
        out.write(wire(dict(sha256=terminal.file_sha(args.capture))))
        out.flush()
        os.fsync(out.fileno())


def audit(path, suite, judge, schedule, meta, control):
    require(path.is_file() and path.stat().st_size <= 2<<20, "Unexpected capture")
    raw = path.read_bytes()
    head, *rows, tail = list(map(json.loads,raw.splitlines()))
    require(wire(head["meta"]) == wire(meta) and set(head) == {"meta","env"}
            and head["env"]["host"] == "x86_64" and (not control or head["env"]["affinity"] == CPU)
            and len(rows) == len(schedule) == 3*len(suite) == len(set(r["task"] for r in rows))
            and raw == b"".join(map(wire,[head,*rows,tail]))
            and tail == {"sha256":sha(raw[:-len(wire(tail))])}, "Damaged or missing observation")
    findings, openings = [], {}
    for r,(name,arm) in zip(rows,schedule,strict=True):
        require(r["arm"] == arm and r["id"] == name, "Schedule changed")
        value = assess(suite[name],judge,r,bool(control),opening=control.get((name,arm)))
        findings.append((r,value))
        openings[name,arm] = starting(r)
    for name in suite:
        require(openings[name,"marked"][0] == openings[name,"lines"][0], "Different marked user input")
    return openings, summarize(findings)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    task_mode = parser.add_mutually_exclusive_group(required=True)
    task_mode.add_argument("--audit", type=Path)
    task_mode.add_argument("--capture", type=Path)
    parser.add_argument("--dev", action="store_true")
    parser.add_argument("--binary",type=Path)
    parser.add_argument("--gguf",type=Path)
    parser.add_argument("--scripted",type=Path)
    args = parser.parse_args()
    require(bool(args.binary)==bool(args.capture) and (not args.capture or bool(args.gguf)==bool(args.scripted))
            and not (args.gguf and args.audit), "Use a binary for capture and scripted evidence for native runs")
    suite, judge = cases(args.dev)
    schedule = order(suite)
    control = {}
    if args.scripted:
        control,_ = audit(args.scripted,suite,judge,schedule,heading(args.dev,None),{})
    meta = heading(args.dev,terminal.file_sha(args.scripted) if args.scripted else None)
    if args.capture:
        record(args,suite,judge,schedule,meta,control)
    _,result = audit(args.audit or args.capture,suite,judge,schedule,meta,control)
    print(json.dumps(result,indent=2))


if __name__ == "__main__":
    main()
