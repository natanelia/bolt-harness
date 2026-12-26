#!/usr/bin/env python3
"""Linux alpha.8 history microbenchmark. No account, network, project code or saved store.

Both builds see the same 10 genuine top rows per store. Older entries are empty
regular files, so this measures warm directory selection and top-page reading
only. One excluded warm-up per arm per shape. Wall time covers a fresh command
through collected output. CPU is child user + system. Rows are always in A,B
column order, regardless of the recorded execution order. Use --audit FILE to
recompute schedules and distributions without executing either binary.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import re
import resource
import stat
import subprocess
import sys
import tempfile
from time import monotonic_ns as now

TOP, OLD, STEP = 1_790_000_000_000_000_000, 1_780_000_000_000_000_000, 1_000_000
PAGE, SEED, VERSION = 10, 5218, "bh 5.0.0-alpha.8"
CASES = ("journals", "mixed_tasks", "mixed_sessions")
COLUMNS = "case order A_wall_ns A_user_us A_system_us B_wall_ns B_user_us B_system_us".split()
BODY = b'{"op":"inspect","path":"entry.py"}\n{"op":"finish","answer":"Look here","refs":["s1"]}\n'
SOURCE = b"def entry(): return 1\n"


def check(ok, message):
    if not ok:
        raise ValueError(message)


def encode(x):
    return json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(x):
    return hashlib.sha256(encode(x)).hexdigest()


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def schedule(pairs):
    rng = random.Random(SEED)
    for i in range(pairs + 1):
        if i % 2:
            first = {key:rng.choice(("AB", "BA")) for key in CASES}
        for key in rng.sample(CASES, len(CASES)):
            yield key, ("AB" if i == 0 else first[key] if i % 2 else first[key][::-1])


def stats(values):
    s = sorted(values)
    return {f"p{p}":s[(len(s)*p+99)//100-1] for p in (50, 95)}


def summary(rows):
    results = {}
    for case in CASES:
        group = [r for r in rows if r[0] == case]
        out = results[case] = {}
        for metric, get in (("wall_ns", lambda r, i:r[i]), ("cpu_us", lambda r, i:r[i+1]+r[i+2])):
            a, b = ([get(r,i) for r in group] for i in (2,5))
            ratios = [y/x for x,y in zip(a,b)]
            out[metric] = dict(control=stats(a), candidate=stats(b),
                               paired_ratio=stats(ratios), faster=sum(r < 1 for r in ratios))
    return results


def snapshot(root, files):
    check(set(root.rglob("*")) == set(files) | {root/p for p in ("p", "mixed", "journals")},
          "Unexpected project or state entries")
    h = hashlib.sha256()
    for path, expected in sorted(files.items()):
        st = path.lstat()
        check(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and
              (expected is None or (stat.S_IMODE(st.st_mode) == 0o600 and
               st.st_mtime_ns == expected and (st.st_size > 0) == (expected >= TOP))),
              "Wrong history rank, size, mode or file type")
        h.update(encode([str(path.relative_to(root)), st.st_mode, st.st_mtime_ns, st.st_ctime_ns,
                         st.st_ino, st.st_size, sha(path) if st.st_size else None]))
    check((root / "removed.py").read_bytes() == SOURCE, "Source changed")
    return h.hexdigest()


def system():
    quota = Path("/sys/fs/cgroup/cpu.max")
    model = next((s.split(":",1)[1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                  if s.startswith("model name")), "unknown")
    return dict(kernel=platform.release(), arch=platform.machine(), python=platform.python_version(),
                affinity=sorted(os.sched_getaffinity(0)), model=model,
                quota=quota.read_text().strip() if quota.is_file() else "unknown")


def run(root, tools, count, pairs):
    project = root/"p"
    for p in (project, root/"journals", root/"mixed"):
        p.mkdir(mode=0o700)
    source = project/"entry.py"
    source.write_bytes(SOURCE)
    env = dict(HOME=str(root), PATH="", LANG="C", NO_COLOR="1")
    if "BOLT_MANAGED_POLICY" in os.environ:
        env["BOLT_MANAGED_POLICY"] = os.environ["BOLT_MANAGED_POLICY"]

    def invoke(arm, store, *args, body=b""):
        command = [tools[arm], "--bare", "--state", root/store, "--json", *args]
        before = resource.getrusage(resource.RUSAGE_CHILDREN)
        t0 = now()
        p = subprocess.run(command, input=body, cwd=project, env=env, capture_output=True, timeout=20)
        wall = now()-t0
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        check(not p.returncode and not p.stderr, f"{arm} {args[0]} exited {p.returncode}")
        events = [json.loads(line) for line in p.stdout.splitlines()]
        check(events and all(e["schema"] == "bolt.event/1" and e["seq"] == n and
              (e["event"] == "terminal") == (n == len(events)) for n,e in enumerate(events,1))
              and events[-1]["exit"] == 0 and events[-1]["status"] == "answered", "Bad events")
        return events[-1], [wall, round((after.ru_utime-before.ru_utime)*1e6),
                            round((after.ru_stime-before.ru_stime)*1e6)]

    def provenance():
        return {arm:dict(sha256=sha(bh), version=subprocess.check_output(
                [bh,"--version"], cwd=root, env=env, timeout=10, text=True).strip()) for arm,bh in tools.items()}

    executables = provenance()
    check(all(e["version"] == VERSION for e in executables.values()), "Expected alpha.8")
    t0 = now()
    ask = ["ask","Find entry","--provider","session","--read","entry.py"]
    checkers = {a:invoke(a,"none",*ask,"--no-history",body=BODY)[0]["receipt"]["checker"] for a in tools}
    files, pages, sessions = {}, {}, []
    for store in ("journals", "mixed"):
        rows = pages[store] = []
        folder = root/store
        for i in range(count):
            # Spread the genuine rows across the creation order. The extra files
            # affect enumeration and stat calls only. They must never win a rank.
            genuine = i * PAGE // count == len(rows)
            if genuine:
                sid = invoke("A",store,"session","new")[0]["result"]["session"] if store=="mixed" else None
                extra = ["--session",sid] if sid else []
                r = invoke("A",store,*ask,*extra,body=BODY)[0]["receipt"]
                tid = r["task"]
                check(r["checker"] == checkers["A"] and not r["host_changes"] and not r["unresolved_effects"]
                      and r["usage"]["decisions"] == 2 and len(r["references"]) == 1
                      and r.get("session") == (dict(id=sid,turn=1) if sid else None), "Bad generated journal")
                rows.insert(0, dict(files=1, first_path="entry.py", intent="ask", patch_bytes=0,
                                    pending=False, provider="session", recorded="answered",
                                    started_ms=r["started_ms"], task=tid))
                if sid:
                    sessions.insert(0, dict(session=sid, turns=1, latest=tid, recorded="answered"))
            else:
                tid, sid = (digest([store,i,k])[:32] for k in ("t","s"))
            stamp = (TOP if genuine else OLD) + i * STEP
            names = [f"{tid}.bolt"] + ([f"session-{sid}.bin"] if store=="mixed" else [])
            for name in names:
                path = folder/name
                if not genuine:
                    path.touch(mode=0o600, exist_ok=False)
                os.utime(path, ns=(stamp,stamp), follow_symlinks=False)
                files[path] = stamp
    check(len(files)==3*count and all(len(rows)==PAGE for rows in [*pages.values(), sessions]),
          "Overlapping or missing fixture records")
    files[source.rename(root/"removed.py")] = None
    initial = snapshot(root, files)
    setup = now()-t0
    expected = dict(schema="bolt.sessions/1", sessions=sessions, window=50, incomplete=False,
                    context_restored=False, effects_replayed=0, grants_restored=0, current=False,
                    freshness="historical")
    rows = []
    for case, order in schedule(pairs):
        store = "journals" if case == "journals" else "mixed"
        command = "sessions" if case == "mixed_sessions" else "tasks"
        samples = {}
        for arm in order:
            e, samples[arm] = invoke(arm,store,command,"--limit",str(PAGE))
            want = expected if command == "sessions" else dict(freshness="historical", project_access=False,
                    tasks=[dict(row,same_build=checkers[arm]==checkers["A"]) for row in pages[store]])
            check(e["seq"] == 1 and encode(e["result"]) == encode(want), f"Wrong {case} rows")
        rows.append([case,order,*samples["A"],*samples["B"]])
    final = snapshot(root, files)
    check(provenance()==executables and initial==final, "Store or executable changed")
    return dict(schema="bolt.history-candidates/1", driver=sha(Path(__file__)), tools=executables,
                checkers=checkers, names=count, genuine=PAGE, pairs=pairs, setup_ns=setup,
                host=system(),
                seed=SEED, columns=COLUMNS, initial=initial, final=final, checked_pages=2*len(rows),
                warmup=rows[:3], samples=rows[3:], summary=summary(rows[3:]))


def audit(r, opts):
    check(r["schema"]=="bolt.history-candidates/1" and r["driver"]==sha(Path(__file__))
          and r["seed"]==SEED and r["columns"]==COLUMNS and r["genuine"]==PAGE
          and type(r["names"]) is int and type(r["pairs"]) is int
          and PAGE <= r["names"] <= 10000 and 1 <= r["pairs"] <= 10000 and r["setup_ns"]>0
          and all(r["host"].values()) and set(r["tools"])==set(r["checkers"])=={"A","B"}
          and r["initial"] == r["final"] and re.fullmatch("[a-f0-9]{64}", r["initial"])
          and len(r["warmup"])==3 and len(r["samples"])==r["pairs"]*3
          and r["checked_pages"]==6*(r["pairs"]+1), "Unexpected history run")
    for arm,path in zip("AB",(opts.control,opts.candidate)):
        tool = r["tools"][arm]
        check(tool["version"]==VERSION and all(re.fullmatch("[a-f0-9]{64}", v)
              for v in (tool["sha256"],r["checkers"][arm])) and
              (not path or sha(path)==tool["sha256"]), "Unexpected executable")
    for row,(case,order) in zip(r["warmup"]+r["samples"],schedule(r["pairs"]),strict=True):
        check(row[:2]==[case,order] and len(row)==8 and all(type(n) is int and n>=0 for n in row[2:])
              and min(row[2],row[5],sum(row[3:5]),sum(row[6:]))>0, "Bad schedule or measurement")
    check(encode(r["summary"])==encode(summary(r["samples"])), "Bad statistics")
    print(json.dumps(r["summary"],sort_keys=True))


def unique(items):
    record = dict(items)
    check(len(record)==len(items), "Duplicate keys")
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("control","candidate"):
        parser.add_argument("--"+key,type=Path)
    parser.add_argument("--names","--sessions",type=int,default=10000)
    parser.add_argument("--pairs","--cycles",type=int,default=100)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--audit",type=Path)
    group.add_argument("--out",type=Path)
    opts = parser.parse_args()
    if opts.audit:
        with opts.audit.open("rb") as stream:
            raw = stream.read(4_194_305)
        check(len(raw)<=4_194_304, "Oversized report")
        report = json.loads(raw, object_pairs_hook=unique)
        check(report.pop("sha256")==digest(report), "Damaged report")
    else:
        check(sys.platform=="linux" and opts.control and opts.candidate and not opts.out.exists()
              and PAGE<=opts.names<=10000 and 1<=opts.pairs<=10000, "Choose binaries, size and fresh output")
        tools = {"A":opts.control.resolve(strict=True),"B":opts.candidate.resolve(strict=True)}
        with tempfile.TemporaryDirectory(prefix="bh-page-") as tmp:
            report = run(Path(tmp).resolve(),tools,opts.names,opts.pairs)
    audit(report,opts)
    if opts.out:
        with opts.out.open("xb") as f:
            f.write(encode(dict(report,sha256=digest(report)))+b"\n")


if __name__=="__main__":
    main()
