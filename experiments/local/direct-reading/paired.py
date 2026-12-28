"""Compare sealed, marked lookups in two real terminals. Only grade finished observations."""
from collections import Counter
import argparse
from hashlib import sha256
import json
from pathlib import Path
import platform
import random
import re
import statistics
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import choice
import materialize
from probe import DIRECT, environment, register, run
from compare_reads import require, sha, wire

SEED = 640913
TAGS = ("standard", "direct")
KEY = "bdc865e459acd7083543a8e2e9c1b312d48cf0d5d449337dbf7563d3283745c7"
PRIVATE = HERE.parent/"lookup-held/cases.json"
register()


def dataset():
    raw = PRIVATE.read_bytes()
    require(sha(raw) == KEY, "Changed case set")
    rows = json.loads(raw)
    require(len(rows) == 24 and sum(r["expected"] is None for r in rows) == 6, "Unexpected design")
    result = {}
    for c in rows:
        require(set(c) == {"files", "id", "question", "expected", "line", "path"}
                and len(c["files"]) in (1, 2) and c["path"] in c["files"]
                and c["question"].count("@./"+c["path"]) == 1 and not c["question"].startswith("/")
                and 0 < len(c["question"].encode()) <= 1024 and c["question"].isprintable()
                and all(re.fullmatch(r"[a-zA-Z0-9_-]+\.(py|js|ts)", k) and 0 < len(v.encode()) <= 4096
                        for k, v in c["files"].items()), "Unrecognized task envelope")
        if c["expected"] is None:
            require(c["line"] is None, "Unexpected line")
        else:
            parts = c["files"][c["path"]].splitlines()
            require(isinstance(c["expected"], str) and c["expected"]
                    and 1 <= c["line"] <= len(parts) and c["expected"] in parts[c["line"] - 1],
                    "Bad witness")
        result[c["id"]] = c
    require(sorted(result) == [f"h{n:02d}" for n in range(1, 25)], "Missing identities")
    return result


def schedule():
    order = sorted(f"h{n:02d}" for n in range(1, 25))
    gen = random.Random(SEED)
    gen.shuffle(order)
    first = [0, 1] * 12
    gen.shuffle(first)
    return [(name, TAGS[pos ^ j]) for name, pos in zip(order, first, strict=True) for j in (0, 1)]


def metadata():
    base = run.metadata(False)
    files = ["choice.py", "materialize.py", "probe.py", "fixture.py", "paired.py", "example.json"]
    sources = {**base["drivers"], **{str((HERE/k).relative_to(run.ROOT)): sha((HERE/k).read_bytes()) for k in files}}
    return dict(schema="bolt.direct-reading/1", model=base["model"], backend=base["backend"], base=base["base"],
                builds={t:list(run.PINS[t]) for t in TAGS}, terminal=base["terminal"], peer=base["peer"],
                cpu=[0, 1], threads=2, memory_mib=4096, deadline_s=240, context=16384, guided=False,
                reuse=True, projects=KEY, drivers=sources, seed=SEED)


def capture(out, installs, model):
    environment()
    plan = metadata()
    require(plan["model"] == choice.LOOKUP_MODEL and plan["builds"]["direct"] == list(DIRECT), "Stale adapter")
    run.check_installs(installs)
    bridge = installs["direct"]/"integrations/local/chat.py"
    require(bridge.read_bytes() == materialize.create(materialize.load("chat.py")), "Changed installation")
    inputs = dataset()
    with out.open("xb") as stream:
        chain = sha256()

        def record(row):
            raw = wire(row)
            stream.write(raw)
            stream.flush()
            chain.update(raw)

        record(dict(plan=plan, host=dict(kernel=platform.release(), machine=platform.machine(),
                                        cpu=next(r.split(": ", 1)[1] for r in Path("/proc/cpuinfo").read_text().splitlines()
                                                 if r.startswith("model name")),
                                        quota=Path("/sys/fs/cgroup/cpu.max").read_text().strip())))
        for i, (name, tag) in enumerate(schedule(), 1):
            # No answer, label, requested line or expectations enter the project or peer.
            c = inputs[name]
            facts = run.run(tag+"-reuse", installs[tag], model, name, c["files"], c["question"])
            record(facts)
            print(i, "of 48 observed", flush=True)
        run.check_installs(installs)
        require(metadata() == plan and dataset() == inputs, "Changed inputs")
        record(dict(sha256=chain.hexdigest(), sessions=48))


def verify(row, case):
    missing = case["expected"] is None
    # A missing case has no target line. Only use the placeholder to
    # validate work, state and usage. No value gets credit on a missing case.
    expected = dict(case, expected=choice.NO_VALUE, line=1) if missing else case
    score = run.original.check(row, expected)
    require(len(row["sample"]) == 3 and row["unchanged"] is True
            and all(type(row[k]) is int and row[k] > 0 for k in ("open_us", "setup_us", "close_us"))
            and all(type(x[k]) is int and x[k] > 0 for x in row["sample"] for k in ("pss_kib","read_bytes"))
            and 1117320768 <= row["sample"][-1]["read_bytes"] < 2*1117320768, "Missing worker observations")
    answered = row["status"] == "answered"
    declined = answered and row["exit"] == 0 and row["answer"] == sha(choice.NO_VALUE.encode())
    require(answered == (row["exit"] == 0), "Conflicting status")
    if missing:
        outcome = "abstained" if declined else "needs_review" if answered else "unfinished"
    else:
        outcome = "delivered" if score["delivered"] else "abstained" if declined else (
            "wrong" if answered else "unfinished")
    return dict(missing=missing, outcome=outcome)


def audit(path):
    require(path.stat().st_size < 2**20, "Observation too large")
    raw = path.read_bytes()
    header, *rows, end = list(map(json.loads, raw.splitlines()))
    require(header["plan"] == metadata() and raw == b"".join(wire(row) for row in (header,*rows,end))
            and end == dict(sessions=48, sha256=sha(raw[:-len(wire(end))]))
            and len(set(row["receipt"] for row in rows)) == 48
            and [(r["case"], r["label"]) for r in rows] == [(name, tag+"-reuse") for name, tag in schedule()],
            "Lost, repeated or incompatible observation")
    cases = dataset()
    for row in rows:
        row.update(verify(row, cases[row["case"]]))
    stats = {}
    for tag in TAGS:
        group = [r for r in rows if r["label"] == tag + "-reuse"]
        totals = Counter()
        for r in group:
            totals.update({k:v for k,v in r["usage"].items() if v is not None})
        calls = [call for r in group for call in r["calls"] if call]
        seen = [c["cached_input"] for c in calls if c["cached_input"] is not None]
        outcomes = {}
        for r in group:
            key = "missing" if r["missing"] else "present"
            outcomes.setdefault(key, {}).setdefault(r["outcome"], []).append(r["case"])
        stats[tag] = dict(outcomes=outcomes, usage=dict(totals), reported=len(seen), hits=sum(v>0 for v in seen),
                          p50_wall_s=round(statistics.median(r["wall_us"] for r in group)/1e6, 3),
                          p95_wall_s=round(sorted(r["wall_us"] for r in group)[22]/1e6, 3),
                          worker_peak_kib=max(r["peer_kib"]["VmHWM"] for r in group),
                          controller_sample_kib=max(r["controller_pss_kib"] for r in group),
                          totals_s={k:round(sum(r[k+"_us"] for r in group)/1e6, 3)
                                    for k in ("setup", "open", "wall", "close")})
    return stats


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
        capture(args.capture, {key:getattr(args, key) for key in TAGS}, args.gguf)
    print(json.dumps(audit(args.capture or args.audit), sort_keys=True))


if __name__ == "__main__":
    main()
