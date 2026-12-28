#!/usr/bin/env python3
"""Replay the four additional warm prompt trials and separate source-read transfer trial."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import report
from report import READER, measure, pair, require
import bench_8192 as files

EXTRA = ("two", "three", "four", "five")
SCREENS = ("start_ns", "elapsed_ns")


def trials(folder):
    seen = set()
    samples = {}
    out = {}
    original = HERE/"reader-wall.jsonl"
    with original.open("rb") as stream:
        base = pair.take(stream)
    seen.add(sha256(original.read_bytes()).hexdigest())
    match = ("schema", "binaries", "copies", "cycles", "fixture", "cpu", "platform", "quota", "seed")
    require(base["binaries"]["trial"] == READER and base["cycles"] == 300, "Different development screen")
    for j, label in enumerate(EXTRA):
        path = folder/f"reader-wall-{label}.jsonl"
        with path.open("rb") as stream:
            meta = pair.take(stream)
        digest = sha256(path.read_bytes()).hexdigest()
        require(digest not in seen and all(meta[k] == base[k] for k in match), "Repeat or mismatched header")
        seen.add(digest)
        table = pair.driver.audit(path, require_continuous=True)
        for key, entries in table.items():
            require(len(entries) == 300, "Incorrect trial size")
            samples.setdefault(key, []).extend(dict(row, cycle=row["cycle"] + j*300) for row in entries)
        out[label] = summarize(table)
    out["all"] = summarize(samples)
    return out


def summarize(table):
    def compact(stats):
        return dict(control=[round(stats["control"][q]/1e6, 4) for q in ("p50", "p95")],
                    trial=[round(stats["trial"][q]/1e6, 4) for q in ("p50", "p95")],
                    wins=stats["wins"], pairs=stats["control"]["n"],
                    paired_ratio=round(stats["paired_ratio"]["p50"], 4))
    return {f: {k: compact(measure(table, f, k)) for k in SCREENS} for f in pair.driver.FORMS}


def transfer(folder):
    path = folder/"search-reader-serial.jsonl"
    with path.open("rb") as stream:
        meta = json.loads(stream.readline())
    require(meta["cycles"] == 100 and meta["tools"]["bolt"]["sha256"] == READER
            and meta["tools"]["control"]["sha256"] == pair.CONTROL
            and meta["cases"] == list(files.CASES), "Changed comparison or coverage")
    return {name: {arm: [round(stats["wall_ns"][q]/1e6, 3) for q in ("p50", "p95")]
                   for arm, stats in result.items()} for name, result in files.audit(path).items()}



def small(folder, cross):
    """Run the complete transfer auditor first and keep the original arm names."""
    pattern = "cross" if cross else "smaller"
    switches = [True, False, False, True, False, True, True, False] if cross else [False] * 4
    tags = ("release", "trial")
    observed = {}
    attempts, seen = [], set()
    for no, switch in enumerate(switches, 1):
        path = folder/f"search-reader-serial-{pattern}{no}.jsonl"
        raw = path.read_bytes()
        digest = sha256(raw).hexdigest()
        require(digest not in seen and len(raw) < 512*1024, "Repeat or oversized small-file trial")
        seen.add(digest)
        records = list(map(json.loads, raw.splitlines()))
        header = records[0]
        arm = {"trial": "control" if switch else "bolt", "release": "bolt" if switch else "control"}
        require(header["cycles"] == 100 and header["cases"] == ["smaller"]
                and header["tools"][arm["trial"]]["sha256"] == READER
                and header["tools"][arm["release"]]["sha256"] == pair.CONTROL,
                "Arms moved or a workload is missing")
        results = files.audit(path)["smaller"]
        attempts.append({n: round(results[arm[n]]["wall_ns"]["p95"]/1e6, 4) for n in tags})
        for row in records[3:103]:
            require(1 <= row["round"] <= 100, "Missing pair")
            for n in tags:
                v = row["rows"][arm[n]]
                chosen = [n, "label_"+arm[n], n+("_after_rg" if row["order"].index(arm[n]) > 0 and
                          row["order"][row["order"].index(arm[n])-1] == "rg" else "_other")]
                for key in chosen:
                    observed.setdefault(key, []).append(v)
    def summarize_set(entries):
        d = {k:report.distribution([r[k] for r in entries]) for k in ["cpu_us", "wall_ns","maxrss_kib"]}
        return dict(n=len(entries), cpu_ms=[round(d["cpu_us"][q]/1e3, 3) for q in ("p50","p95")],
                    wall_ms=[round(d["wall_ns"][q]/1e6, 4) for q in ("p50","p95")],
                    peak_kib=d["maxrss_kib"]["p50"])
    if cross:
        for name in tags:
            require(len(observed[name+"_after_rg"]) == len(observed[("trial" if name=="release" else "release")+
                                                                    "_after_rg"]), "Different ordering")
    return dict(per_run_wall_p95=attempts, pooled={k:summarize_set(v) for k,v in observed.items()})


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=HERE/"followup")
    p.add_argument("--wall-only", action="store_true")
    args = p.parse_args()
    result = {"wall_ms": trials(args.root)}
    if not args.wall_only:
        result["source_ms"] = transfer(args.root)
        result["smaller"] = small(args.root, False)
        result["counterbalanced"] = small(args.root, True)
    print(json.dumps(result, indent=2, sort_keys=True))
