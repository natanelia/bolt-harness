#!/usr/bin/env python3
"""Recalculate reader statistics without starting a binary or trusting the summaries."""
import argparse
from itertools import permutations
import json
from pathlib import Path
import random
import re
import statistics

import bench_bulk as bulk
import bench_languages as words
from compare import require


def unique(items):
    result = {}
    for k, v in items:
        require(k not in result, "Duplicate field")
        result[k] = v
    return result


def record(stream):
    raw = stream.readline(2 << 20)
    require(raw.endswith(b"\n"), "Incomplete or oversized record")
    return json.loads(raw, object_pairs_hook=unique)


def number(n, low=1, high=10**14):
    return type(n) is int and low <= n <= high


def digest(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)


def percentiles(values, mean_middle=False):
    ordered = sorted(values)
    n = len(ordered)
    p95 = ordered[(95*n-1)//100]
    if mean_middle:
        return dict(p50_ns=statistics.median(ordered), p95_ns=p95)
    return dict(n=n, p50=ordered[(n-1)//2], p95=p95)


def classifier(data):
    cycles = data["samples"]
    require(number(cycles, 6, 1200) and cycles % 6 == 0 and data["seed"] == words.SEED
            and data["warmups"] == 3 and data["controls"] == 84931
            and data["profile"] in ("baseline", "native") and data["cpp"] == "avx2"
            and all(digest(data[key]) for key in ("driver", "source"))
            and digest(data["sources"]["words_x86.rs"]), "Unexpected classifier trial")
    require(set(data["builds"]) == set(words.ARMS)
            and all(digest(b["artifact"]) and number(b["object_text_bytes"])
                    for b in data["builds"].values()), "Missing object identity")
    rng = random.Random(words.SEED)
    expected = ["python", "typescript", "identifier", "boundaries", "last_block"]
    require([row["case"] for row in data["results"]] == expected, "Different workloads")
    size = data["results"][0]["size"]
    require(number(size, words.MIB+7, 32*words.MIB+7) and size % words.MIB == 7, "Wrong size")
    result = {}
    for group in data["results"]:
        name = group["case"]
        require(group["size"] == size and digest(group["workload"])
                and group["expected"] == (2 if name == "last_block" else 0), "Wrong workload")
        schedule = list(permutations(words.ARMS)) * (cycles // 6)
        rng.shuffle(schedule)
        rows = group["observations"]
        require(len(rows) == cycles, "Missing timing")
        for row, order in zip(rows, schedule, strict=True):
            require(row["order"] == list(order) and set(row) == {*order, "order"}
                    and all(number(row[arm]) for arm in order), "Different order or invalid timing")
        result[name] = {arm:percentiles([r[arm] for r in rows], True) for arm in words.ARMS}
        require(result[name] == group["timings"], "Changed classifier statistics")
    return result


def commands(head, stream):
    cycles = head["cycles"]
    arms = ["control", "candidate"]
    require(number(cycles, 1, 1000) and head["seed"] == bulk.SEED and digest(head["script"])
            and set(head["binaries"]) == set(arms) and all(map(digest, head["binaries"].values())),
            "Unexpected command trial")
    inputs = head["inputs"]
    cases = {"python", "typescript", "mixed", "identifier", "python_tools", "punctuation", "dense",
             *bulk.UNICODE, *bulk.NEAR_MARKERS}
    require(inputs and set(inputs).issubset(cases) and all(
            digest(v["sha256"]) and number(v["bytes"], 1, 34 * words.MIB) for v in inputs.values()),
            "Different workload")
    rng = random.Random(bulk.SEED)
    times = {case:{k:[] for k in arms} for case in inputs}
    for trial in range(cycles+1):
        plan = list(inputs)
        rng.shuffle(plan)
        for case in plan:
            order = list(arms)
            rng.shuffle(order)
            for arm in order:
                row = record(stream)
                require(row["trial"] == trial and row["case"] == case and row["arm"] == arm,
                        "Invalid command order")
                wall = row["wall_ns"]
                require(number(wall) and all(number(row[k], 0, wall // 1000)
                        for k in ("observed_us", "recheck_us")), "Invalid command time")
                if trial:
                    times[case][arm].append(wall)
    last = record(stream)
    require(stream.read(1) == b"" and "end" in last and set(last["results"]) == set(times)
            and all(map(digest, last["results"].values())), "Missing results or trailing records")
    result = {}
    for name, data in times.items():
        wins = sum(a < b for a, b in zip(data["candidate"], data["control"], strict=True))
        result[name] = dict(control=percentiles(data["control"]), candidate=percentiles(data["candidate"]),
                            candidate_faster=wins)
    require(result == last["summary"], "Changed command statistics")
    return result



def tree_matches(count, filtered, flat=False):
    """Reconstruct the seven sparse locations from the fixture layout."""
    positions = ([n for n in range(count) if n % 64 < 2] if filtered else range(count))
    require(len(positions) >= 7, "Unusable source population")
    hits = []
    for i in range(7):
        n = positions[(len(positions)-1)*i//6]
        root = "focus" if filtered else "source"
        suffix = "ts" if n % 2 else "py"
        prefix = "" if flat else f"pkg{n//64:03}/"
        path = f"{prefix}{root}_{n:06}.{suffix}"
        offset = len(f"model_id = {n}\n") + (2*len("export const ") if n % 2 else 0)
        hits.append([f"answer_cost_{i:02}",path,2,offset])
    return hits


def tree(head, stream):
    count, width, cycles = head["files"], head["width"], head["cycles"]
    require(number(count,8,25000) and number(width,96,65536) and count*width <= 128 << 20
            and number(cycles,1,500) and head["seed"] == 62457
            and head["queries"] == [f"answer_cost_{i:02}" for i in range(8)]
            and head["globs"] in ([],["focus_*"]) and digest(head["source"])
            and digest(head["script"]), "Unexpected tree experiment")
    filtered = bool(head["globs"])
    flat = head["schema"] == "bolt.tree-search/3"
    require((flat and count <= 8192 and head.get("layout") == "flat")
            or (not flat and "layout" not in head), "Unknown tree layout")
    hits = tree_matches(count, filtered, flat)
    require(head["expected"] == hits and head["selected"] == (count//32 if filtered else count)
            and (not filtered or (count >= 256 and count%64==0)), "Wrong synthetic source")
    binaries = head["binaries"]
    measured = head.get("wait4",False)
    require("bolt" in binaries and set(binaries) <= {"bolt","control","rg","codex"}
            and all(digest(row["sha256"]) for row in binaries.values())
            and type(measured) is bool and (("rg" in binaries) != measured)
            and (not measured or digest(head["launcher"])), "Unexpected comparator")
    helpers = head["workers"]
    require(all(number(v,2,4) and k == "bolt"+str(v) for k,v in helpers.items()),"Wrong reader count")
    arms = head["arms"]
    require(len(set(arms))==len(arms) and [k for k in arms if k not in helpers] ==
            (["bolt"] + (["control"] if "control" in binaries else [])
             + ([] if measured else ["rg1","rg4"])
             + (["codex1","codex4"] if "codex" in binaries else []))
            and set(arms).issuperset(helpers), "Wrong trial arms")
    require(("codex" not in binaries and head["codex_ready_ns"] is None) or
            ("codex" in binaries and not measured and number(head["codex_ready_ns"])), "Wrong startup")
    rng = random.Random(head["seed"])
    samples = {a:[] for a in arms}
    revision = None
    for trial in range(cycles+1):
        for arm in rng.sample(arms,len(arms)):
            row = record(stream)
            require(row["arm"]==arm and row["trial"]==trial and number(row["trial"],0)
                    and row["locations"] == hits and number(row["wall_ns"]), "Changed timing or result")
            if arm in helpers or arm in {"control","bolt"}:
                revision = revision or row["revision"]
                require(digest(revision) and row["revision"]==revision
                        and all(number(row[k],0) for k in ("observed_us","recheck_us"))
                        and (row["observed_us"]+row["recheck_us"])*1000 <= row["wall_ns"],
                        "Wrong source revision or internal timing")
            if measured:
                require(number(row["cpu_us"]) and number(row["maxrss_kib"])
                        and all(number(row[k],0) for k in ("minor_faults","forced_switches","voluntary_switches")),
                        "Invalid wait4 observations")
            if trial:
                samples[arm].append(row["wall_ns"])
    last = record(stream)
    require(not stream.read(1) and last["source"]==head["source"] and "end" in last,
            "Incomplete or changed tree")
    summary = {arm:percentiles(values) for arm,values in samples.items()}
    require(summary == last["summary"], "Changed tree statistics")
    return summary


def audit(path):
    with path.open("rb") as stream:
        if path.suffix == ".json":
            require(path.stat().st_size <= 4 << 20, "Oversized experiment")
            data = json.load(stream, object_pairs_hook=unique)
            require(data["schema"] == "bolt.word-classifier/1", "Unexpected classifier schema")
            return classifier(data)
        header = record(stream)
        if header["schema"] in ("bolt.tree-search/2", "bolt.tree-search/3"):
            return tree(header,stream)
        require(header["schema"] == "bolt.bulk/1", "Unexpected command schema")
        return commands(header, stream)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args()
    for path in args.files:
        result = audit(path)
        print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
