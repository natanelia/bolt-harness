#!/usr/bin/env python3
"""Cancel and exit a real Bolt Local chat during the first loaded model request on Linux."""
import argparse
import ctypes
import hashlib
import json
from math import ceil
import os
from pathlib import Path
import platform
import random
import select
from statistics import median
import sys
import tempfile
import time

HERE = Path(__file__).resolve()
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT/"scripts"))
import check_local_welcome as test
from check_local_welcome import session, Chat, terminal, watched, footprint, require
from compare import environment

CLOCK = time.monotonic_ns
SEED = 131942
TARGET = 2240000
CONTROLLER = "d144fa43158cc59c3a1118e4da124da20fbb8dfb75962005a26f8ef369493da9"
ARMS = {
    "before":"1e9a3dbeaed5dbf32ea5ec9e1789af40fffbe9560e7883709d2d62bbd6abb145",
    "after":"cc017605c88c39b07b9cb08198a7b3641efa633667fdcd1abfc4a7527690abe8",
}
GOAL = b"What value does color have? Cite the declaration.\r"
LABEL = b"export const color = 'Grey';\n"
READY = b"Cancelled"
CPUS = [2,3]


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def encode(obj):
    return (json.dumps(obj,sort_keys=True,allow_nan=False,separators=(",",":"))+"\n").encode()


def driver():
    return {str(f.relative_to(ROOT)):digest(f) for f in [HERE, *[
        ROOT/"scripts"/name for name in ("check_local_welcome.py","check_local_chat.py",
                                         "check_chat.py","check_statusline.py","compare.py")]]}


def inputs(root, arm):
    path = root / "integrations/local"
    require(digest(root/"bh")==CONTROLLER and digest(root/"bh-local")==ARMS[arm],"Different build")
    contents = (root/"bh-local").read_bytes()
    files = [path/name for name in ("chat.py","peer.py")]
    require(all(f.read_bytes() in contents for f in files), "Stale bridge")
    return {f.name:digest(f) for f in files}


def schedule(n):
    require(type(n) is int and n%2==0 and 2<=n<=200,"Invalid pair count")
    starts = list(ARMS)*(n//2)
    random.Random(SEED).shuffle(starts)
    for i, first in enumerate([*list(ARMS)[:1],*starts]):
        yield i, [first, *[key for key in ARMS if key!=first]]


def read_until(fd, marker, seconds=4):
    buf = bytearray()
    deadline = CLOCK()+seconds*10**9
    while not (marker in buf and session.AT_INPUT.search(buf)):
        left = (deadline-CLOCK())/1e9
        require(left>0 and select.select([fd],[],[],left)[0],"Missing cancelled editor prompt")
        part = os.read(fd,8192)
        require(part and len(buf)+len(part)<65536, "Missing or large terminal result")
        buf.extend(part)
    return bytes(buf)


def rss(path):
    row, = [x for x in (path/"status").read_text().splitlines() if x.startswith("VmRSS:")]
    return int(row.split()[1])


def loaded(broker, app, gguf):
    deadline = CLOCK()+45*10**9
    while True:
        require(CLOCK() < deadline and app.poll() is None,"Model worker not ready")
        children = watched(broker)-{app.pid}
        if children:
            pid, = children
            proc = Path(f"/proc/{pid}")
            used = rss(proc)
            if used >= TARGET:
                require(watched(proc) == {app.pid,int(broker.name)}
                        and (proc/"exe").samefile(sys.executable)
                        and str(gguf) in (proc/"maps").read_text(), "Unexpected worker")
                active = footprint(proc)
                require(gguf.stat().st_size <= active["read_bytes"] < 2*gguf.stat().st_size,
                        "Unexpected data read")
                return proc, used, active
        time.sleep(.025)


def run(start, profile, root, model):
    broker_fd = child_fd = None
    try:
        with terminal(start, root, [profile]) as (app, fd, began):
            chat = Chat(fd,app,False)
            require("Local" in chat.prompt(b"", None)[-1],"No local model")
            opened = CLOCK()-began
            broker = session.child_process(app.pid)
            broker_fd = os.pidfd_open(int(broker.name))
            folder = (broker/"cwd").resolve(strict=True)
            require(watched(broker)=={app.pid} and (broker/"exe").samefile(start)
                    and folder.parent==Path("/tmp") and folder.name.startswith("bolt-chat-"),
                    "Unexpected listener")
            session.permission(chat,b"r","Read only")
            require(watched(broker)=={app.pid}, "Premature activation")
            began = CLOCK()
            require(os.write(fd,GOAL)==len(GOAL),"Short request")
            peer, used, active = loaded(broker,app,model)
            child_fd = os.pidfd_open(int(peer.name))
            # Give CPU evaluation time to start. This delay is outside both
            # cancellation and close. RSS is an admission signal, not a proof of eval.
            time.sleep(.3)
            data = bytearray()
            while select.select([fd],[],[],0)[0]:
                part = os.read(fd,4096)
                require(part and len(data)+len(part)<65536, "Unexpected terminal response")
                data.extend(part)
            require(not (data.count(session.START)>=2 and session.AT_INPUT.search(data)),
                    "Turn ended before interruption")
            interrupted = CLOCK()
            require(os.write(fd,b"\x03")==1,"Missing interrupt")
            read_until(fd,READY)
            closed = CLOCK()
            require(os.write(fd,b"\x15/exit\r")==7,"Short exit")
        editor = CLOCK()
        require(select.select([broker_fd],[],[],5)[0], "Supervisor survived")
        _, raw = os.waitpid(int(broker.name),0)
        ended = CLOCK()
        require(select.select([child_fd],[],[],0)[0] and not folder.exists(),
                "Remaining process or temporary directory")
        return dict(prompt=opened,work=interrupted-began,cancel=closed-interrupted,terminal=editor-closed,
                    close=ended-closed,status=os.waitstatus_to_exitcode(raw),
                    rss=used,active=active,removed=True,stopped=True)
    finally:
        for fd in (child_fd,broker_fd):
            if fd is not None:
                os.close(fd)


def prepare(folder, install, model):
    project = folder/"project"
    project.mkdir(parents=True)
    (project/"label.ts").write_bytes(LABEL)
    cfg = ["-IB",str(install/"integrations/local/chat.py"),str(install/"bh"),
           "--gguf",str(model),"--reuse-prefix","--guided","--sha256",session.MODEL]
    exe, (profile,) = session.prepare(install/"bh-local",cfg,folder,project)
    return exe, profile, folder, model


def capture(out, rounds, locations, model):
    require(sys.flags.isolated and sys.dont_write_bytecode and __debug__ and
            sorted(os.sched_getaffinity(0))==CPUS and ctypes.CDLL(None).prctl(36,1,0,0,0)==0,
            "Use isolated Python on the two test CPUs with subreaping")
    os.umask(0o077)
    pins = {arm:inputs(locations[arm],arm) for arm in ARMS}
    require(digest(model)==session.MODEL,"Unexpected GGUF")
    with tempfile.TemporaryDirectory(prefix="bolt-close-") as tmp, out.open("xb") as stream:
        chain = hashlib.sha256()

        def emit(x):
            data=encode(x)
            require(stream.write(data)==len(data), "Short record")
            stream.flush()
            chain.update(data)

        root = Path(tmp)
        before = environment()
        start=CLOCK()
        settings = {arm:prepare(root/arm,locations[arm],model) for arm in ARMS}
        prepare_ns=CLOCK()-start
        record = driver()
        emit(dict(schema="bolt.close/1", cpus=CPUS, python=platform.python_version(), kernel=platform.release(),
                  cpu=next(v.split(":",1)[1].strip() for v in Path("/proc/cpuinfo").read_text().splitlines()
                           if v.startswith("model name")), processors=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                  model=session.MODEL,size=model.stat().st_size,seed=SEED,build=ARMS,terminal=CONTROLLER,
                  pins=pins,driver=record,prepare_ns=prepare_ns,rounds=rounds,before=before))
        for index, sequence in schedule(rounds):
            for arm in sequence:
                result = run(*settings[arm])
                project = root/arm/"project"
                require(list(project.iterdir())==[project/"label.ts"] and (project/"label.ts").read_bytes()==LABEL,
                        "Original file changed")
                emit(dict(trial=index,arm=arm,unchanged=True,result=result))
            if index%5==0:
                print("Completed",index,"of",rounds,file=sys.stderr,flush=True)
        end = environment()
        require(driver()==record and {k:inputs(locations[k],k) for k in ARMS}==pins
                and digest(model)==session.MODEL,"Changed inputs")
        emit(dict(after=end,sha256=chain.hexdigest()))


def audit(path):
    require(path.stat().st_size <= 1<<20, "Large recording")
    data=path.read_bytes()
    head,*events,tail=map(json.loads,data.splitlines())
    body=b"".join(encode(e) for e in [head,*events])
    require(data==body+encode(tail) and hashlib.sha256(body).hexdigest()==tail["sha256"]
            and head["driver"]==driver() and head["schema"]=="bolt.close/1"
            and head["seed"]==SEED and head["cpus"]==CPUS and head["model"]==session.MODEL
            and head["terminal"]==CONTROLLER and head["build"]==ARMS and head["size"]==1117320768
            and head["before"]["cpu"] and tail["after"]["cpu"],"Changed or mismatched recording")
    iterator = iter(events)
    samples = {key:[] for key in ARMS}
    for index,sequence in schedule(head["rounds"]):
        for arm in sequence:
            item=next(iterator)
            v=item["result"]
            require(item["arm"]==arm and item["trial"]==index and item["unchanged"] is True
                    and v["removed"] is True and v["stopped"] is True
                    and type(v["status"]) is int and v["status"] in (0,2)
                    and all(type(v[k]) is int and 0<v[k] for k in ("cancel","terminal","close","work","prompt","rss"))
                    and v["close"]>=v["terminal"] and v["rss"]>=TARGET
                    and 0<v["active"]["pss_kib"]<=v["rss"]+1024*128
                    and head["size"] <= v["active"]["read_bytes"] < 2*head["size"],"Invalid observation")
            if index:
                samples[arm].append(v)
    require(len(events)==2*(head["rounds"]+1), "Unexpected record")

    def report(values):
        m=lambda x:round(x/1e6,3)
        def dist(k):
            a=sorted(row[k] for row in values)
            return [m(median(a)),m(a[ceil(len(a)*.95)-1]),m(a[-1])]
        return {name+"_ms":dist(name) for name in ("prompt","work","cancel","terminal","close")} | {
            "unclean":sum(v["status"]!=0 for v in values),"samples":len(values)}
    return {k:report(v) for k,v in samples.items()}


def main():
    args = argparse.ArgumentParser(description=__doc__)
    action = args.add_mutually_exclusive_group(required=True)
    action.add_argument("--audit",type=Path)
    action.add_argument("--capture",type=Path)
    args.add_argument("--rounds",type=int,default=100)
    args.add_argument("--before", type=Path)
    args.add_argument("--after", type=Path)
    args.add_argument("--gguf", type=Path)
    opts=args.parse_args()
    if opts.capture:
        if not (opts.before and opts.after and opts.gguf):
            args.error("Select both installations and the model")
        capture(opts.capture,opts.rounds,{k:getattr(opts,k).resolve(strict=True) for k in ARMS},
                opts.gguf.resolve(strict=True))
    print(json.dumps(audit(opts.audit or opts.capture),sort_keys=True))


if __name__ == "__main__":
    main()
