#!/usr/bin/env python3
"""Measure the first safe direct-response notice over a local scripted stream and PTY.

The peer sends one partial action and waits for a complete terminal status
line before releasing the second fragment. No live inference or account.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import random
import re
import tempfile
import threading
import time

from check_login import AUTH, FIX, LOGIN, MARK, RESPONSES, Service, interact
from chatgpt_server import Handler
from compare import distribution, environment, require, sha, tree


class SplitReply(Handler):
    def reply(self, status, data, stream=False):
        tag = b"event: response.output_text.delta\r\n"
        if not stream or tag not in data:
            return super().reply(status, data, stream)
        pos = data.index(tag)
        end = data.index(b"\r\n\r\n", pos)+4
        require(data.count(tag) == 2, "Expected two output fragments")
        self.send_response(status)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data[:pos])
        self.server.sent = time.monotonic_ns()
        self.wfile.write(data[pos:end])
        if not self.server.arrived.wait(3):
            self.server.failed.append("missing notice before completion")
        self.server.released = time.monotonic_ns()
        self.wfile.write(data[end:])


def exercise(peer, unit, root, samples):
    home, work, state = root/"home", root/"checkout", root/"private"
    for p in (home, work, root/"empty"):
        p.mkdir(mode=0o700)
    (root/"temporary-fixture").touch()
    (work/"names.ts").write_text('export const label = "Grey";\nexport const saved = 42;\n')
    rows = [dict(name=n,path="names.ts",literal=t,before=b,after=a) for n,t,b,a in
            (("old","Grey",1,0),("new","Gray",0,1),("keep","saved",1,1))]
    (work/"cases.json").write_text(json.dumps(dict(kind="text",cases=rows)))
    initial = tree(work)
    peer.arrived = threading.Event()
    cmd = [unit,"--ignored","--exact",MARK,"--nocapture"]

    def one(mode, output="json", expected=0):
        peer.mode = mode
        peer.sent = peer.released = None
        peer.arrived.clear()
        peer.calls.clear()
        args = LOGIN if mode=="login" else [a for a in FIX if a!="--json" or output=="json"]
        env = dict(HOME=str(home), PATH=str(root/"empty"), NO_COLOR="1", LANG="C", LC_ALL="C",
                   BOLT_UNIT_PORT=str(peer.server_port),
                   BOLT_UNIT_ARGS=json.dumps(["bh","--state",str(state),*args]))
        times = []

        def observed(ns):
            times.append(ns)
            peer.arrived.set()

        start = time.monotonic_ns()
        rc, events, browser = interact(cmd,env,work,peer,mode,False,True,False,on_notice=observed)
        elapsed = time.monotonic_ns() - start
        require(rc == expected and not peer.failed and browser == int(mode=="login"),
                (mode,output,rc,peer.failed))
        if mode=="login":
            require(not times and peer.calls==AUTH, "Unexpected login behavior")
            return None
        require(peer.calls==[RESPONSES] and tree(work)==initial, "Extra request or mutated checkout")
        if peer.sent is None:
            require(not times and expected!=0, "Unexpected status without a text fragment")
            delta = None
        else:
            require(len(times)==1 and peer.sent <= times[0] <= peer.released, "Late or duplicate status")
            delta = times[0] - peer.sent
        item = dict(case=mode,output=output,notice_ns=delta,elapsed_ns=elapsed,exit=rc)
        if output=="json":
            require(events and all(e["seq"]==i+1 and e["task"]==events[0]["task"]
                                   and (e["event"]=="terminal")== (i+1==len(events))
                                   for i,e in enumerate(events)), "Broken stream")
            r = events[-1]["receipt"]
            require(r["exit"]==rc and r["usage"]["edits"]==int(not expected)
                    and r["usage"]["chatgpt_requests"]==1 and not r["host_changes"], "Unexpected action")
            if expected==0:
                require(r["after"]["passed"]==3 and r["status"]=="verified", "No checked patch")
            if expected==6:
                require(r["unresolved_effects"], "Lost reply was treated as settled")
            notices = [e for e in events if e.get("operation")=="receiving"]
            require(len(notices)==len(times), "Notice count mismatch")
            if notices:
                note = notices[0]
                require(set(note["data"])=={"turn","first_text_us"} and note["data"]["turn"]==1
                        and note["data"]["first_text_us"]>=0 and note["event"]=="progress",
                        "Unexpected fields or content on status")
                require(all(e["seq"]>note["seq"] for e in events if e.get("operation")=="change"),
                        "Dispatched an edit early")
                item["first_text_us"] = note["data"]["first_text_us"]
        return item

    one("login")
    controls = [one(mode,"json",rc) for mode,rc in
                (("busy",4),("tool",6),("different_text",6),("lost",6))]
    arms = ("terminal","json")
    warmup = [one("fix",arm) for arm in arms]
    trials = []
    r = random.Random(119)
    start = environment()
    for i in range(samples):
        for arm in r.sample(arms,2):
            row = one("fix",arm)
            trials.append(dict(row, trial=i+1))
        if (i+1)%10==0:
            print("paired trials",i+1,flush=True)
    summary = {arm:distribution([s["notice_ns"] for s in trials if s["output"]==arm]) for arm in arms}
    cpu = Path("/proc/cpuinfo")
    model = re.search(r"^model name\s*:\s*(.+)",cpu.read_text(),re.M) if cpu.exists() else None
    return dict(schema="bolt.receiving/1",unit=sha(unit),driver=sha(Path(__file__)),
                processor=model.group(1) if model else platform.processor(),python=platform.python_version(),
                cpu_max=Path("/sys/fs/cgroup/cpu.max").read_text().strip()
                if Path("/sys/fs/cgroup/cpu.max").exists() else None,
                peer=sha(Path(__file__).resolve().parents[1]/"tests/fixtures/chatgpt_server.py"),
                fixture=sha(Path(__file__).with_name("check_login.py")),before=start,after=environment(),
                os=platform.system(),kernel=platform.release(),machine=platform.machine(),
                boundary="Local synthetic server before first text delta write to PTY read of complete notice. "
                         "Excludes login and time to the first delta. No display emulator or live inference.",
                controls=controls,warmup=warmup,trials=trials,summary_ns=summary)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--unit", required=True, type=Path)
    p.add_argument("--samples", type=int, default=3)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    require(1<=args.samples<=500, "Use 1 to 500 samples")
    os.umask(0o077)
    with Service() as peer, tempfile.TemporaryDirectory(prefix="bolt-login-test-") as folder:
        peer.RequestHandlerClass = SplitReply
        thread = threading.Thread(target=peer.serve_forever,daemon=True)
        thread.start()
        try:
            result = exercise(peer,args.unit.resolve(strict=True),Path(folder),args.samples)
        finally:
            peer.shutdown()
            thread.join()
    with args.out.open("x") as out:
        print(json.dumps(result,indent=2),file=out)
    print(result["summary_ns"])


if __name__=="__main__":
    main()
