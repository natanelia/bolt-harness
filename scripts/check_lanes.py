#!/usr/bin/env python3
"""Run the PRD witness through public bh check and bh fix on a disposable state."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from compare import ROOT, require, sha, terminal, tree
from measure_cli import change

FIXTURE = ROOT/"tests/fixtures/lanes"
CONTRACT = FIXTURE/"acceptance.json"
GOAL = "Remove links at either end of removed lanes. Preserve other links and the previous snapshot."
CORRECT = "return [edge for edge in links if edge[0] not in gone and edge[1] not in gone]"


def expectations():
    # Independent, finite oracle for the supplied examples. Never import graph.py.
    cases = json.loads(CONTRACT.read_bytes())["cases"]
    require(len(cases)==6 and len({c["name"] for c in cases})==6, "Changed case count")
    for case in cases:
        links, removed = case["args"]
        require(case["before"] == [pair for pair in links if pair[0] not in removed] and
                case["after"] == [pair for pair in links if set(pair).isdisjoint(removed)],
                "Unexpected witness")
    require(cases[0]["before"] == [["A","B"],["A","C"]] and cases[0]["after"] == [["A","C"]]
            and not cases[1]["args"][1], "Lost adjacent valid behavior")
    return cases


def client():
    actions = [
        dict(op="inspect",path="graph.py"),
        change("r0","s1","return [edge for edge in links if edge[0] not in gone]","return []"),
        change("r1","s2","return []",CORRECT),
    ]
    return b"".join(json.dumps(v).encode()+b"\n" for v in actions)


def inspect_outcome(rows, label):
    r = rows[-1]["receipt"]
    status, code = (("failed",1) if label in ("clear","mutate") else
                    ("stale",5) if label=="stale" else ("verified",0))
    decisions = {"agent":2,"scripted":3}.get(label,0)
    count = 3 if label=="scripted" else 0 if label=="stale" else 2
    require(rows[-1]["status"] == r["status"] == status and rows[-1]["exit"] == r["exit"] == code
            and r["checker"] == rows[0]["checker"] and r["contract"] == rows[0]["contract"]["id"]
            and r["usage"]["guest_attempts"] == r["usage"]["checks"] == count and
            r["usage"]["decisions"] == decisions and r["usage"]["edits"] == max(count-1,0)
            and not r["unresolved_effects"] and not r["host_changes"]
            and r["usage"]["api_key_calls"] == r["usage"]["codex_invocations"] == 0, "Invalid "+label)
    grades = [e["data"] for e in rows if e.get("operation") == "evidence"]
    require(len(grades) == count, "Wrong number of checks")
    if label == "stale":
        require(r["candidate"] is None and r["first_eligible_us"] is None, "Unexpected stale candidate")
        return r
    require(grades[0] == r["before"] and grades[-1] == r["after"]
            and grades[0]["revision"] == r["base"] and grades[-1]["revision"] == r["candidate"]
            and all(g["total"] == 6 and not g["skips"] and g["contract"] == r["contract"] for g in grades)
            and grades[0]["passed"] == 6 and grades[0]["example"]["actual"] == [["A","B"],["A","C"]]
            and grades[0]["example"]["arguments_unchanged"], "Wrong observed baseline")
    if label in ("clear","scripted"):
        require(grades[1]["passed"] == 2 and grades[1]["example"]["actual"] == [] and
                grades[1]["example"]["arguments_unchanged"], "Accepted missing neighbors")
    if label == "mutate":
        require(grades[1]["passed"] == 2 and grades[1]["example"]["actual"] == [["A","C"]] and
                not grades[1]["example"]["arguments_unchanged"], "Failed to detect modified input")
    if status == "verified":
        require(grades[-1]["passed"] == 6 and not grades[-1]["failures"] and
                grades[-1]["example"]["actual"] == [["A","C"]] and
                grades[-1]["example"]["arguments_unchanged"] and 0 < r["first_eligible_us"] <= r["elapsed_us"],
                "Missing valid candidate")
    else:
        require(r["first_eligible_us"] is None, "Incorrect eligibility")
    return r


def exercise(binary, root, out):
    initial = tree(FIXTURE)
    expectations()
    base = [binary, "--state",root/"state","--json"]
    scope = ["--base",FIXTURE,"--file","graph.py","--contract",CONTRACT,"--timeout","180"]
    deliveries = {}
    for label in ("clear","mutate","scripted","correct","stale"):
        if label == "scripted":
            args = ["fix",GOAL,"--provider","session"]+scope
        else:
            use = "clear" if label == "stale" else label
            args = ["check","--patch",FIXTURE/(use+".patch")]+scope
            if label in ("correct","stale"):
                args.extend(["--expected-revision",deliveries["scripted"]["candidate"]])
        p = subprocess.run(base+args, input=client() if label=="scripted" else b"",
                           capture_output=True, timeout=240)
        with (out/(label+".jsonl")).open("xb") as f:
            f.write(p.stdout)
        rows = terminal(p.stdout)
        require(rows[-1]["exit"] == p.returncode and tree(FIXTURE)==initial, "Changed source or wrong exit")
        r = deliveries[label] = inspect_outcome(rows,label)
        print(label,r["status"],r["usage"]["guest_attempts"],"guests",flush=True)
        if label in ("scripted","correct"):
            p = subprocess.run(base+["explain",r["task"]],capture_output=True,timeout=30,check=True)
            require(terminal(p.stdout,r["task"])[-1]["receipt"] == r,"Changed durable result")
            with (out/(label+".trace.jsonl")).open("xb") as f:
                f.write(p.stdout)
    require(all(deliveries["scripted"][k] == deliveries["correct"][k] for k in
                ("base","checker","contract","candidate","after","before","patch_digest")), "Different delivery")
    return dict(schema="bolt.lanes/1",binary=sha(binary),source=sha(FIXTURE/"graph.py"),contract=sha(CONTRACT),
                checker=deliveries["correct"]["checker"],script=sha(Path(__file__)),
                tasks={k:v["task"] for k,v in deliveries.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=False,mode=0o700)
    with tempfile.TemporaryDirectory(prefix="bh-lanes-") as tmp:
        root = Path(tmp)
        try:
            report = exercise(args.binary.resolve(strict=True),root,args.out)
        except BaseException:
            if (root/"state").exists():
                hold = Path(tempfile.mkdtemp(prefix="bh-investigate-",dir=root.parent))/"state"
                (root/"state").rename(hold)
                print(f"Private state preserved at {hold}",flush=True)
            raise
        (args.out/"report.json").write_text(json.dumps(report,indent=2,sort_keys=True)+"\n",encoding="utf-8")


if __name__ == "__main__":
    main()
