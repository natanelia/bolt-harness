"""Offline validation for the optional, read-only large span experiment."""
import re
from pathlib import Path

import page_memory
from check_performance import DIR, ROOT, read
from compare import require, sha
from package import check_fingerprint
from search_fixtures import N, SEED

HERE = Path(__file__).resolve().parent
EXPERIMENT = ROOT/"experiments"/"read-window.patch"
BINARY = "4ce8e7f149a8ad7b534c7b46f8a0de586bc72238d6c8b244b41a4d192bbce07e"
CITATION = ROOT/"experiments"/"search-citation.patch"
CITE_HASH = "41299615ed676997e600ae38a682556bc6c138d7021bfdf9c47ba3a0484a78af"


def apply_exact(source,patch,files):
    """Reconstruct these specific proposals in memory, with exact positions and original bytes."""
    chunks = patch.read_bytes().split(b"--- a/")
    require(len(chunks)==len(files)+1 and chunks[0]==b"", "Unexpected number of proposed files")
    for path,chunk in zip(files,chunks[1:]):
        header,*hunks = chunk.split(b"@@ -")
        require(header==f"{path}\n+++ b/{path}\n".encode() and hunks, "Unknown proposed path")
        original = source[path].splitlines(True)
        built, offset = [],0
        for hunk in hunks:
            info,*changes = hunk.splitlines(True)
            start,n,new_start,m = map(int,re.fullmatch(rb"(\d+),(\d+) \+(\d+),(\d+) @@\n",info).groups())
            built.extend(original[offset:start-1])
            before = [x[1:] for x in changes if x[:1] in (b"-",b" ")]
            after = [x[1:] for x in changes if x[:1] in (b"+",b" ")]
            require(offset<=start-1 and new_start==len(built)+1 and len(before)==n and len(after)==m and
                    before==original[start-1:start-1+n], "Range or original bytes changed")
            offset = start-1+n
            built.extend(after)
        source[path] = b"".join(built + original[offset:])
    return source


def window_sources():
    require(sha(EXPERIMENT)=="f404ae0262f12203acafbb5c58946e8878bef42d84685f6fa1367f2931ec9cb1",
            "Different proposed change")
    files = ["src/agent.rs","src/edit.rs","src/mcp.rs","tests/agent_cli.rs","tests/mcp.rs"]
    names = ["Cargo.toml","Cargo.lock","build.rs","guest/suite.py","guest/suite.mjs",*files[-2:]]
    names.extend(p.relative_to(ROOT).as_posix() for p in (ROOT/"src").rglob("*") if p.is_file())
    source = {name:(ROOT/name).read_bytes() for name in names}
    return apply_exact(source,EXPERIMENT,files)


def combined_source():
    require(sha(CITATION)==CITE_HASH,"Citation proposal changed")
    paths = ["src/agent.rs","src/edit.rs","src/mcp.rs","src/provider.rs","tests/agent_cli.rs","tests/mcp.rs"]
    return apply_exact(window_sources(),CITATION,paths)


def checker(support):
    source = combined_source()
    log = (DIR/"search"/"pilot-tests.txt").read_text()
    totals = re.findall(r"test result: ok\. (\d+) passed; 0 failed; (\d+) ignored;", log)
    require(sum(int(n) for n,_ in totals)==71 and sum(int(i) for _,i in totals)==1, "Incomplete pilot tests")
    tests = re.findall(rb"^\+fn (\w+)\(\) \{",EXPERIMENT.read_bytes()+CITATION.read_bytes(),re.M)
    require(len(set(tests))==9 and all(f"test {name.decode()} ... ok" in log for name in tests),
            "Missing pilot regression")
    return check_fingerprint(source,support["runners"]["candidate"],True)[1]


def memory_samples(header,checkers,base,seen):
    rows=read(DIR/"search/pages-memory.jsonl")
    first=rows[0]
    files = [HERE/f for f in ("search_fixtures.py","page_memory.py","search_sessions.py")]
    require(first["schema"]=="bolt.search/1" and first["group"]=="memory" and first["seed"]==SEED and
            first["inputs"]=={"large":header["inputs"]["large"]} and first["unit"]=="KiB" and
            first["source"]=={f.name:sha(f) for f in files} and first["host"]==header["host"] and
            first["copies"]==first["repeats"]==10 and first["copies"]*first["repeats"]==N and
            first["binaries"]==dict(release=header["executables"]["preview"]["sha256"],variant=BINARY) and
            first["start"]["time_ns"]<rows[-1]["end"]["time_ns"],"Changed memory experiment")
    snapshots=iter(rows[1:-1])
    pss={k:[] for k in page_memory.ARMS}
    for repeat,copy,arm in page_memory.positions():
        r=next(snapshots,None)
        require(r and (r["repeat"],r["copy"],r["arm"])==(repeat,copy,arm),"Missing or reordered sample")
        require(r["checker"]==checkers["preview" if arm=="release" else "inline"] and
                r["base"]==base and r["task"] not in seen and re.fullmatch("[0-9a-f]{32}",r["task"]),
                "Unexpected task or checker")
        seen.add(r["task"])
        for phase in ("open","after"):
            s=r[phase]
            require(set(s)=={"Pss","Pss_Anon","Pss_File","Pss_Shmem","Rss"} and
                    all(type(value) is int and value>=0 for value in s.values()) and
                    0<s["Pss"]<=s["Rss"] and
                    abs(s["Pss"]-s["Pss_Anon"]-s["Pss_File"]-s["Pss_Shmem"])<=2 and
                    r["sampled_peak"]>0, "Inconsistent memory observations")
        pss[arm].append(r)
    require(next(snapshots,None) is None,"Extra memory observation")
    return pss
