#!/usr/bin/env python3
"""Offline audit for the recorded Bolt and official Codex file comparison."""
import argparse
from collections import defaultdict
import re
from pathlib import Path
import tempfile

import check_pages
from check_evidence import digest
from check_performance import DIR, ROOT, audit_support, read
from compare import distribution, require, sha
from compare_files import CASES, KINDS, SOURCES, arms, cycles
from search_fixtures import HIT, LINE, N, NAMES, SEED, identity, inputs

LAB = DIR/"search"
LABEL = dict(single="Find one literal and read the hit",reads="Nine files · 99,000 bytes",
             large="One file · 128 KiB",multiple="60 hits · read the first line",client="Official client calling Bolt")
TITLE = dict(preview="Bolt preview",ordinary="Pilot · ordinary",inline="Pilot · requested",codex="Codex file tools")


def reference(files,name,base):
    path="support/module00.ts" if name=="multiple" else HIT
    body=files[path]
    start=0
    for _ in range(LINE-1):
        start=body.index(b"\n",start)+1
    end=body.index(b"\n",start)+1
    return {"path":path,"revision":base,"line":LINE,"from":start,"to":end,
            "content":digest("bolt.span/1",body[start:end])}


def check_row(row,case,arm,index,fixture,ids,bases,checkers):
    require(row and (row["name"],row["arm"],row["trial"])==(case,arm,index) and row["match"] is True,
            "Missing, reordered or incorrect result")
    calls=row["calls_ns"]
    _,files,target=fixture
    kind=KINDS[case]
    require(calls and min(calls)>0 and row["wall_ns"]>0,"Incomplete call duration")
    if arm=="codex":
        expected=2 if case=="single" else len(files)
        require(len(calls)==expected and sum(calls)==row["wall_ns"] and
                row["bytes"]==(len(files[HIT]) if case=="single" else len(target)),
                "Changed Codex response or timing")
        return
    require(re.fullmatch("[0-9a-f]{32}",row["task"]) and row["task"] not in ids and
            re.fullmatch("[0-9a-f]{64}",row["base"]) and row["checker"]==checkers[arm] and
            row["base"]==bases.setdefault(kind,row["base"]), "Different task, selected bytes or checker")
    ids.add(row["task"])
    require(row["process_ns"]==sum(row[key+"_ns"] for key in ("open","wall","finish","exit")) and
            min(row["open_ns"],row["finish_ns"],row["exit_ns"],row["pss_kib"])>0,"Invalid task duration")
    if kind=="search":
        shortcut=arm=="inline" and case!="multiple"
        require(row["inline"] is shortcut and row["matches"]==(60 if case=="multiple" else 1)
                and len(calls)==row["decisions"]==(2 if shortcut else 3)
                and row["ref"]==reference(files,case,row["base"]) and
                row["wall_ns"]>=sum(calls[:-1]) and row["finish_ns"]>=calls[-1] and
                row["open_ns"]>row["initialize_ns"]>=0 and (row["initialize_ns"]>0)==(case=="client"),
                "Incorrect citation, missing decision or unsupported shortcut")
    else:
        expected=9 if kind=="reads" else (4 if arm=="inline" else 11)
        require(row["wall_ns"]>=sum(calls) and len(calls)==row["references"]==expected and
                row["bytes"]==len(target) and row["decisions"]==expected+1,"Missing byte range or reference")


def quick_check(h,fixtures,support):
    header,*samples,end=read(LAB/"quick.jsonl")
    require(header["identity"]=="metadata-only" and header["trials"]==3 and
            header["client_checks"]==0 and header["inputs"]==h["inputs"] and header["source"]==h["source"] and
            header["start"]["time_ns"]<end["end"]["time_ns"]<h["start"]["time_ns"] and
            all(v["version"]==h["executables"][k]["version"] and v["bytes"]>0
                for k,v in header["executables"].items()),"Incomplete quick trial")
    it=iter(samples)
    ids=set()
    bases={}
    for case in ("single","reads","large"):
        for i,arm in cycles(case,3,False):
            check_row(next(it,None),case,arm,i,fixtures[KINDS[case]],ids,bases,
                      {"preview":support["checkers"]["candidate"]})
    require(next(it,None) is None,"Unexpected quick trial")
    for label,first,last in (("quick",header,end),("extended",h,read(LAB/"files.jsonl")[-1])):
        match=re.search(r"Completed in ([\d.]+) s\.",(LAB/(label+".txt")).read_text())
        require(match and -0.01<=float(match[1])-(last["end"]["time_ns"]-first["start"]["time_ns"])/1e9<1,
                "Inconsistent total driver time")


def audit(rows,work,support):
    header=rows[0]
    exes=header["executables"]
    require(header["group"]=="codex-files" and header["schema"]=="bolt.search/1" and
            header["seed"]==SEED and header["trials"]==N==100 and header["client_checks"]==3 and
            header["app_open_ns"]>0 and header["start"]["time_ns"]<rows[-1]["end"]["time_ns"] and
            header["source"]=={p.name:sha(p) for p in [ROOT/"scripts/search_fixtures.py",*SOURCES]} and
            header["inputs"]=={name:identity(b,t) for name,(_,b,t) in work.items()},
            "Changed comparators, fixtures or trial count")
    original=read(DIR/"codex.jsonl")[0]
    require(header["identity"]=="sha256" and set(exes)=={"preview","variant","codex","rg"} and
            all(i["version"] and re.fullmatch("[0-9a-f]{64}",i["sha256"]) for i in exes.values()) and
            exes["preview"]["sha256"]==support["binaries"]["candidate"] and
            exes["variant"]["sha256"]==check_pages.BINARY and
            exes["codex"]["sha256"]==original["codex_sha256"] and
            exes["codex"]["version"]==support["codex_version"], "Missing or mismatched executable identities")
    pilot=check_pages.checker(support)
    checkers=dict(preview=support["checkers"]["candidate"],inline=pilot,ordinary=pilot)
    require(checkers["preview"]!=pilot,"Pilot needs a distinct checker identity")
    data=defaultdict(list)
    ids=set()
    bases={k:read(DIR/f"{src}.jsonl")[1]["base"] for k,src in (("search","ask"),("reads","reads"))}
    items=iter(rows[1:-1])
    for case in CASES:
        count=header["client_checks"] if case=="client" else N
        for i,arm in cycles(case,count,True):
            row=next(items,None)
            check_row(row,case,arm,i,work[KINDS[case]],ids,bases,checkers)
            if i:
                data[case,arm].append(row)
        require(all(len(data[case,k])==count for k in arms(case,True)),"Incorrect schedule")
    require(next(items,None) is None,"Additional results")
    return data,check_pages.memory_samples(header,checkers,bases["large"],ids)


def times(rows,key="wall_ns",single=False):
    vals=distribution((key(r) if callable(key) else r[key]) for r in rows)
    return " / ".join(f"{vals[k]/1e6:.3f}" for k in (("p50",) if single else ("p50","p95")))


def report():
    rows=read(LAB/"files.jsonl")
    h=rows[0]
    with tempfile.TemporaryDirectory() as tmp:
        fixtures={n:inputs(Path(tmp),n) for n in NAMES}
        support=audit_support()
        data,pss=audit(rows,fixtures,support)
        quick_check(h,fixtures,support)
    host=h["host"]
    lines=["# Bolt vs Codex file tools", "",
           "Elapsed **median / p95 in milliseconds**. Each condition has 100 interleaved trials after one warm-up, "
           "except the explicitly labeled three-cycle MCP check. All responses matched the generated sources. "
           "See [methods and quick command](../../docs/SEARCH.md).", "",
           f"{host['os']} {host['kernel']} · {host['arch']} · {host['model']} · CPU quota `{host['quota']}` · "
           f"`{h['executables']['codex']['version']}` · `{h['executables']['rg']['version']}`", "",
           "The [three-cycle diagnostic](search/quick.txt) finished in **2.18 s** on this host. "
           "The [extended comparison](search/extended.txt) took **98.96 s** including source checks, "
           "binary hashing, two Bolt builds and fresh MCP integration sessions. Memory sampling ran separately. "
           "Only the extended run supplies the tables below.", "",
           "## Open session", "",
           "Bolt has already selected its approved sources. Codex is an initialized official app-server. "
           "Each measurement ends when the caller has the requested content. There is no model turn or network request.", "",
           "| Operation | Bolt preview | Bolt pilot | Codex |", "| --- | ---: | ---: | ---: |"]
    for case in ("single","reads","large"):
        results=" | ".join(times(data[case,k]) for k in ("preview","inline","codex"))
        lines.append(f"| {LABEL[case]} | {results} |")
    lines+=["", "The search covers 61 files and 369,651 bytes. Codex runs the pinned ripgrep command in a read-only "
            "sandbox and reads the whole matching file via `fs/readFile`. The pilot returns an exact line with its "
            "search. The preview uses two tool requests. The Codex search alone already returns the matching line. "
            f"Its time excluding `fs/readFile` was **{times(data['single','codex'],lambda r:r['calls_ns'][0])} ms**. "
            "The direct file calls include base64 decoding. Bolt rechecks the approved selection and creates references.",
            "", "## Cost of a complete Bolt task", "",
            "Complete time includes process launch, selection, tool calls, the final cited answer, a durable receipt "
            "and exit. A separate review after timing must find the same receipt. The two pilot modes use the same binary.",
            "", "| Workload | Controller | Requests before answer | Open session | Complete |",
            "| --- | --- | ---: | ---: | ---: |"]
    for case in ("single","reads","large","multiple"):
        for arm in arms(case,True):
            if arm=="codex":
                continue
            r=data[case,arm]
            lines.append(f"| {LABEL[case]} | {TITLE[arm]} | {r[0]['decisions']-1} | {times(r)} | {times(r,'process_ns')} |")
    lines+=["", "A request for the exact matching line saves one decision only when there is a unique short match. "
            "With 60 hits all modes return 24 locations and a total, then read the first hit. "
            "The large file is 2,048 lines of 64 bytes. The preview needs 11 reads, the pilot four and Codex one.", "",
            "## Same binary with and without the request", "",
            "| Workload | Faster lookup | Faster complete task |", "| --- | ---: | ---: |"]
    for case in ("single","large","multiple"):
        pairs=list(zip(data[case,"ordinary"],data[case,"inline"]))
        counts=[sum(b[k]<a[k] for a,b in pairs) for k in ("wall_ns","process_ns")]
        lines.append(f"| {LABEL[case]} | {counts[0]}/{N} | {counts[1]}/{N} |")
    lines+=["", "## Codex calling Bolt through MCP", "",
            "Three measured fresh sessions per mode after one warm-up. These medians check integration. "
            "The whole process includes Codex launch, discovery, an ephemeral thread, all tool calls and shutdown. "
            "Each session used a fresh empty profile and never requested inference.", "",
            "| Controller | Client decisions | Lookup median, ms | Complete median, ms |",
            "| --- | ---: | ---: | ---: |"]
    for arm in arms("client",True):
        rows=data["client",arm]
        lines.append(f"| {TITLE[arm]} | {rows[0]['decisions']} | {times(rows,single=True)} | {times(rows,'process_ns',True)} |")
    lines+=["", "## Controller memory when reading 128 KiB", "",
            "Median / p95 KiB of proportional set size (PSS) across 100 further tasks in each mode. "
            "The pilot modes share ten distinct copies of the pilot executable. Each copy ran ten times per mode. "
            "The preview used its own ten copies. The controller peak is sampled. These figures exclude the client and the guest.", "",
            "| Build | First prompt | After last read | Anonymous after | Sampled peak |",
            "| --- | ---: | ---: | ---: | ---: |"]
    for arm,label in (("release","Preview"),("narrow","Pilot · 12 KiB"),("wide","Pilot · 32 KiB")):
        cells=[]
        for phase,key in (("open","Pss"),("after","Pss"),("after","Pss_Anon"),(None,"sampled_peak")):
            values=distribution((row[phase] if phase else row)[key] for row in pss[arm])
            cells.append(f"{values['p50']:,} / {values['p95']:,}")
        lines.append(f"| {label} | "+" | ".join(cells)+" |")
    lines+=["", "## Evidence", "",
            "- [All timing trials](search/files.jsonl), [quick check](search/quick.jsonl) and [memory observations](search/pages-memory.jsonl)",
            "- [Rust tests](search/pilot-tests.txt) and [offline comparison audit](../../scripts/check_search.py)",
            "- [Wider reads](../../experiments/read-window.patch) and [single-hit citations](../../experiments/search-citation.patch)",
            f"- Linux pilot SHA-256 `{check_pages.BINARY}`", "",
            "One host and synthetic selections. No model quality, end-to-end coding speed, billing or native Mac and Windows comparison."]
    return "\n".join(lines)+"\n"


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    opts=parser.parse_args()
    result=report()
    if opts.out:
        with opts.out.open("x",encoding="utf-8",newline="\n") as dest:
            dest.write(result)
    else:
        print(result,end="")
