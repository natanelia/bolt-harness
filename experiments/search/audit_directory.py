#!/usr/bin/env python3
"""Recompute the 4 MiB Linux directory study from its original JSONL and call counts."""
import hashlib
import json
import math
from pathlib import Path
import random
import re
from statistics import median
import sys


def need(ok):
    if not ok:
        raise SystemExit("Wrong shape, changed samples, counters, expected output or ordering")


def quantiles(seq):
    seq = sorted(seq)
    return dict(n=len(seq), p50=seq[(len(seq)-1)//2], p95=seq[math.ceil(.95*len(seq))-1])


def expected(count, tree):
    entries = []
    stride = 65536//count
    for i in (1,65536,0,32769):
        query = f"value{i:08}" if i else "value_absent"
        hits = []
        if i:
            index, row = divmod(i-1, stride)
            path = f"block{index:04}.ts" if count > 1 else "events.ts"
            hits = [dict(path=path, byte=row*64+13, line=row+1,
                         excerpt=f"{query} = {i};  // approved sample".ljust(50))]
        entries.append(dict(query=query, hits=hits, matches=len(hits), truncated=False))
    return dict(schema="bolt.scan/1", scope=".", directory=True, revision=tree, files=count,
                view="live, rechecked", omitted=0, bytes=4194304, host_changes=False,
                model_calls=0, results=entries)


def main(data, driver, calls):
    raw = [json.loads(line) for line in Path(data).read_text().splitlines()]
    header = raw[0]
    need(header["schema"] == "bolt.directory-cpu/1" and header["seed"] == 0x3C2815A0
         and header["script"] == hashlib.sha256(Path(driver).read_bytes()).hexdigest()
         and header["affinity"] == [1]
         and header["kib"] == 4096 and header["repeats"] == 100 and len(raw) == 305
         and header["binary"]["sha256"] == "d12e78683e241dd3fddfec77b4e6a18f39e59f68c93c24e01d0997180823bcbf")
    src = hashlib.sha256()
    for n in range(1,65537):
        src.update((f"export const value{n:08} = {n};  // approved sample".ljust(63)+"\n").encode())
    runs = {1:[],1024:[],8192:[]}
    keys = ("wall_ns","user_us","system_us","observed_us","recheck_us")
    for count in runs:
        result, body = header["inputs"][str(count)]
        need(body == src.hexdigest() and result == expected(count,result["revision"])
             and re.fullmatch("[0-9a-f]{64}", result["revision"]))
    order = random.Random(header["seed"])
    for trial in range(101):
        for pos, count in enumerate(order.sample(list(runs), 3)):
            row = raw[1+3*trial+pos]
            need(row["trial"] == trial and row["files"] == count
                 and row["revision"] == header["inputs"][str(count)][0]["revision"]
                 and all(type(row[key]) is int and row[key] >= 0 for key in keys)
                 and row["wall_ns"] > 0 and row["observed_us"] > 0 and row["recheck_us"] > 0
                 and row["system_us"]+row["user_us"] > 0)
            if trial:
                runs[count].append(row)
    stats = {str(n):{k:quantiles(r[k] for r in samples) for k in keys} for n,samples in runs.items()}
    need(raw[-1]["summary"] == stats and raw[-1]["final"]["time_ns"] >= header["initial"]["time_ns"])
    print(json.dumps(stats,sort_keys=True))
    for count, rows in runs.items():
        fractions = [r["system_us"]/(r["user_us"]+r["system_us"]) for r in rows]
        extra = median(r["system_us"]-base["system_us"] for r,base in zip(rows,runs[1],strict=True))
        print(count, "median system share",round(100*median(fractions),3),
              "system-majority rounds",sum(f > .5 for f in fractions), "median paired extra system us",extra)
    traces = {}
    for line in Path(calls).read_text().splitlines():
        if line in ("1", "128"):
            need(int(line) not in traces)
            group = traces[int(line)] = {}
        else:
            need(bool(traces))
            name, num = line.split()
            need(name not in group and num.isdigit())
            group[name] = int(num)
    need(set(traces) == {1, 128})
    for sample in traces.values():
        need(sum(sample.values()) == 2*sample["total"])
    counts = {k:(traces[128][k]-traces[1][k])/(2*127)
              for k in ("statx","fstat","openat2","read","close")}
    need(counts == dict(statx=2, fstat=2, openat2=1, read=2, close=1))
    print("Calls per extra file per pass in these categories",counts)


if __name__ == "__main__":
    main(*sys.argv[1:])
