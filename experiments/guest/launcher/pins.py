#!/usr/bin/env python3
"""Display the stable outcomes. Reads reviewed records, never a fresh trial."""
import json
import sys
from pathlib import Path
from hashlib import sha256

sys.path.insert(0, str(Path(__file__).resolve().parent))
from report import digest, outcome


def derive(repo):
    evidence = repo/"evidence"
    file = evidence/"development/task-launchers/repairs/0-repair-per_check/run.jsonl"
    old = list(map(json.loads,file.read_bytes().splitlines()))
    checkout = json.loads((evidence/"alpha8/offline/repair.json").read_bytes())
    lanes = list(map(json.loads,(evidence/"alpha8/lanes/scripted.jsonl").read_bytes().splitlines()))
    pins = {}
    for phase in ("fix","check"):
        row = checkout[phase]
        pins["checkout-"+phase] = outcome(row,[row["before"],row["after"]])
    # Bind the earlier CPython behavior example to the alpha.8 checker,
    # using the same public, typed contract recipe as scripts/check_examples.py.
    def frame(domain, payload):
        h = sha256()
        for field in (domain.encode(), payload):
            h.update(len(field).to_bytes(8,"little"))
            h.update(field)
        return h.hexdigest()
    fixture = (repo/"tests/fixtures/cpython/acceptance.json").read_bytes()
    identity = frame("bolt.contract-file/1", fixture)
    checker = checkout["fix"]["checker"]
    def contract(controller):
        return frame("bolt.contract/1", json.dumps([identity,controller,json.loads(fixture)],
                     ensure_ascii=False,separators=(",",":")).encode())
    for case, rows in (("lanes",lanes),("cpython",old)):
        r = rows[-1]["receipt"]
        grades = [e["data"] for e in rows if e.get("operation")=="evidence"]
        if case == "cpython":
            if r["contract"] != contract(r["checker"]):
                raise ValueError("changed contract")
            r["checker"] = checker
            for item in [r,r["before"],r["after"],*grades]:
                item["contract"] = contract(checker)
        pins[case+"-run"] = outcome(r,grades)
    return pins, checkout["patch_sha256"]


def drivers(repo, lanes, checkout):
    scripts = repo/"scripts"
    folder = repo/"integrations/addons"
    shared = [scripts/"audit_lanes.py",scripts/"compare_task_launchers.py"]
    def manifest(files):
        return digest({p.name:sha256(p.read_bytes()).hexdigest() for p in files})
    old = json.loads((repo/"evidence/development/task-launchers/repairs/results.jsonl").read_bytes().splitlines()[0])
    return dict(lanes=manifest([lanes,*shared,scripts/"check_lanes.py"]),
                checkout=manifest([checkout,*shared,scripts/"check_addon_repair.py",scripts/"check_agent_addons.py",
                    scripts/"check_pricing8.py",folder/"handbook.py",folder/"handbook.json",
                    folder/"review-pricing/SKILL.md",repo/"examples/addons/source.json",repo/"evidence/alpha8/offline/repair.json"]),
                cpython=digest([sha256(shared[1].read_bytes()).hexdigest(), old["fixture"]]))


if __name__ == "__main__":
    root = Path.cwd()
    print(derive(root))
    print(drivers(root, *(Path(s) for s in sys.argv[1:])))
