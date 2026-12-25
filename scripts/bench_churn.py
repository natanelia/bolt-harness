#!/usr/bin/env python3
"""Linux quiescent memory after repeated, independently checked terminal reads."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import tempfile
import time

from bench_residency import measure
from check_chat import PLAIN, receive, terminal
from compare import distribution, environment, require, sha

MIB = 1024*1024
PAGE = 12288


def ambient():
    values = environment()
    # The controller shares its enclosing cgroup with the test driver and
    # other work. These cannot be attributed to Bolt or added to its PSS.
    for key in ["memory.current", "memory.peak", "memory.pressure", "memory.swap.current"]:
        path = Path("/sys/fs/cgroup")/key
        values[key] = path.read_text().strip() if path.is_file() else None
    return values


def child_snapshot(proc):
    stats = measure(proc)
    root = Path("/proc",str(proc.pid))
    status = dict(line.split(":",1) for line in (root/"status").read_text().splitlines())
    stats.update(fds=sum(1 for _ in (root/"fd").iterdir()), threads=int(status["Threads"]),
                 approx_hwm_kib=int(status["VmHWM"].split()[0]))
    children = [int(child) for task in (root/"task").iterdir() if (task/"children").exists()
                for child in (task/"children").read_text().split()]
    require(not children, "Unexpected helper or workload still running after read")
    return stats


def sample(peers):
    return [child_snapshot(p) for p,_ in peers]


def rounds(peers, expected, expected_size):
    # Measure each round from command submission to the last prompt.
    # All controllers receive one command before any reply is consumed.
    started = time.monotonic_ns()
    signatures = []
    for i, excerpt in enumerate(expected):
        command = b"/view large.py\r" if not i else b"/more\r"
        for _,fd in peers:
            require(os.write(fd, command) == len(command), "Incomplete input")
        identities = set()
        for _,fd in peers:
            block = receive(fd,PLAIN,60)
            require(block.count(excerpt) == 1 and f"{expected_size} bytes".encode() in block
                    and b"0 omitted" in block and b"live, rechecked" in block
                    and b"next page of this revision" in block, "Wrong page or changed read semantics")
            identities.add(hashlib.sha256(block).hexdigest())
        require(len(identities)==1,"Terminal responses differ")
        signatures.append(identities.pop())
    require(len(set(signatures)) == len(expected), "Repeated a page")
    return time.monotonic_ns()-started, signatures


def workload(exe, root, size_mib, sessions, count, emit, interval_ns=0, pages=1):
    project=root/"project"
    project.mkdir(exist_ok=True)
    line=b"    total = price + delivery - voucher  # keep shipping\n"
    data=(line*(MIB//len(line)+1))[:MIB]
    path=project/"large.py"
    if not path.exists():
        with path.open("xb") as body:
            for _ in range(size_mib):
                body.write(data)
    expected = [f"byte {i*PAGE} to {(i+1)*PAGE}\r\n".encode()
                +data[i*PAGE:(i+1)*PAGE].replace(b"\n",b"\r\n") for i in range(pages)]
    source=sha(path)
    signature=None
    with ExitStack() as children:
        peers=[]
        for i in range(sessions):
            proc,fd,_=children.enter_context(terminal(exe,root,["chat","--state",root/f"history{i}",
                                                          "--read","large.py","-p"]))
            require(b"large.py" in receive(fd,PLAIN),"Grant missing")
            peers.append((proc,fd))
        initial=sample(peers)
        for _ in range(5):
            _,response=rounds(peers,expected,path.stat().st_size)
            require(signature in (None,response),"Warmups disagree")
            signature=response
        warm=sample(peers)
        emit(dict(event="warm",sessions=sessions,initial=initial,warm=warm,source=source,reply=signature))
        times=[]
        peak=sum(p["Pss"] for p in warm)
        max_fd_delta=0
        started=time.monotonic_ns()
        for i in range(1,count+1):
            # Use absolute offsets so sampling and reads don't accumulate drift.
            offset=i*interval_ns
            if interval_ns:
                delay=started+offset-time.monotonic_ns()
                if delay>0:
                    time.sleep(delay/1e9)
            at=time.monotonic_ns()-started
            elapsed,reply=rounds(peers,expected,size_mib*MIB)
            require(reply==signature,"Result changed")
            values=sample(peers)
            peak=max(peak,sum(p["Pss"] for p in values))
            max_fd_delta=max(max_fd_delta,max(post["fds"]-pre["fds"] for post,pre in zip(values,warm,strict=True)))
            times.append(elapsed)
            emit(dict(event="prompt",sessions=sessions,round=i,at_ns=at,elapsed_ns=elapsed,processes=values,reply=reply))
        last=sample(peers)
        duration=time.monotonic_ns()-started
        for _,fd in peers:
            os.write(fd,b"/exit\r")
    require(sha(path)==source and not list(root.glob("history*")), "Unexpected local writes")
    def delta(key):
        return [post[key]-pre[key] for post,pre in zip(last,warm,strict=True)]
    result=dict(event="summary",sessions=sessions,duration_ns=duration,latency_ns=distribution(times),
                pss_warm_kib=sum(p["Pss"] for p in warm),pss_last_kib=sum(p["Pss"] for p in last),
                prompt_pss_peak_kib=peak, pss_growth_kib=delta("Pss"),fds_growth=delta("fds"),
                max_fd_delta=max_fd_delta, threads_growth=delta("threads"),
                approx_process_hwm_kib=[v["approx_hwm_kib"] for v in last], end=ambient())
    emit(result)
    print(sessions,"controllers",result["pss_warm_kib"],"to",result["pss_last_kib"],
          "KiB, max growth",max(result["pss_growth_kib"]),"KiB, max extra FDs",max_fd_delta,
          "p95 round ms",round(result["latency_ns"]["p95"]/1e6,3), flush=True)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary",type=Path)
    p.add_argument("--cycles",type=int,default=100)
    p.add_argument("--mib",type=int,default=4)
    p.add_argument("--sessions",type=int,default=10)
    p.add_argument("--pages",type=int,choices=(1,3),default=1,
                   help="Select the opening view alone or follow it with two checked /more commands.")
    p.add_argument("--interval-ms",type=int,default=0,
                   help="Pace the group only, starting one interval after warm-up. Zero runs both burst conditions.")
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    require(platform.system()=="Linux" and 1<=a.mib<=128 and 1<=a.cycles<=1000 and 2<=a.sessions<=16
            and 0<=a.interval_ms<=3600000,
            "Expected Linux and bounded read sizes and repetitions")
    exe=a.binary.resolve(strict=True)
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="bolt-churn-") as temp,a.out.open("x") as log:
        def emit(item):
            print(json.dumps(item,separators=(",",":")),file=log,flush=True)
        exe_hash=sha(exe)
        processor=re.search(r"^model name\s*:\s*(.+)",Path("/proc/cpuinfo").read_text(),re.M)
        emit(dict(schema="bolt.terminal-churn/1",binary=exe_hash,script=sha(Path(__file__)),
                  cpu=processor.group(1) if processor else None,threads=os.cpu_count(),
                  kernel=platform.release(),machine=platform.machine(),initial=ambient(),page_bytes=PAGE,
                  size_mib=a.mib,cycles=a.cycles,warmups=5,interval_ms=a.interval_ms,pages=a.pages,
                  scope="Independent plain terminal controllers, no provider or guest. Warm file. Prompt samples only. "
                        "HWM is approximate RSS per process. Cgroup counters include unrelated work. "
                        "Round latency covers all requests until the last prompt. Sampling is outside the round."))
        for sessions in ((a.sessions,) if a.interval_ms else (1,a.sessions)):
            result=workload(exe,Path(temp),a.mib,sessions,a.cycles,emit,a.interval_ms*1000000,a.pages)
            require(max(result["pss_growth_kib"])<2048 and max(result["fds_growth"])<=0
                    and max(result["threads_growth"])<=0
                    and result["duration_ns"]>=a.cycles*a.interval_ms*1000000,
                    "Investigate quiescent growth before promotion")
        require(sha(exe)==exe_hash, "Changed executable during capture")


if __name__=="__main__":
    main()
