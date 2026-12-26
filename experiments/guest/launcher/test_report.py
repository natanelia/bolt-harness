#!/usr/bin/env python3
"""Use the public alpha.8 records plus synthetic timings. No Bolt execution."""
from copy import deepcopy
from hashlib import sha256
from itertools import count
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pins
import report as m

LAB = Path("evidence/alpha8")
LANES = m.records(LAB/"lanes/scripted.jsonl")
GRADES = [e["data"] for e in LANES if e.get("operation") == "evidence"]
TRACE = m.records(LAB/"lanes/scripted.trace.jsonl")
SPANS = [e["data"] for e in TRACE if e.get("operation") == "timing"]
WORK, = [e["data"] for e in TRACE if e.get("operation") == "check_work"]
FIX = json.loads((LAB/"offline/repair.json").read_bytes())


def save(path, *rows):
    raw = b"".join((json.dumps(r, sort_keys=True) + "\n").encode() for r in rows)
    path.write_bytes(raw)
    return sha256(raw).hexdigest()


def synthetic(folder, phase, task, held, policy, bad):
    """One two-guest checkout with invented host counters and unique task and effect IDs."""
    hashes = {}
    r = deepcopy(FIX[phase])
    r["task"] = task
    r["limits"]["policy_id"] = policy
    if held:
        r["limits"]["task_launcher"] = True
    grades = [r["before"], r["after"]]
    ops = ["isolation"] + ["launcher_open"]*held + ["baseline","grade","record_check"]
    if phase == "fix":
        ops += ["local","code","local"]
    ops += ["candidate","grade","record_check"] + ["launcher_cleanup"]*held
    spans, history = [], []
    for i, op in enumerate(ops):
        metric = dict(truncated=False)
        span = dict(seq=i+1,operation=op,task=task,start_us=i*100,finish_us=(i+1)*100,
                    parents=[i] if i else [],queue_us=i*100,decision_gap_us=0,outcome="complete",metrics=metric)
        spans.append(span)
        effect = f"{task[:-2]}{i:02x}"
        if op=="launcher_open":
            metric["effect_id"] = lease = effect
            history.append(dict(kind="launcher",effect=effect))
        if op=="launcher_cleanup":
            metric["effect_id"] = lease
            history.append(dict(kind="retired",effect=lease))
        if op in ("baseline","candidate","local","code"):
            metric["effect_id"] = effect
            operation = {"local":"local","code":"mcp"}.get(op,"guest")
            for kind in ("intent","settled"):
                history.append(dict(kind=kind,operation=operation,effect=effect))
        if op in ("baseline","candidate"):
            span["revision"] = grades[int(op=="candidate")]["revision"]
            g = dict(pack_us=7,attach_us=50,engine_check_us=10,cleanup_us=12,create_us=20)
            if held and op=="candidate":
                g.update(create_us=None,restart_check_us=2,restarted=True)
            metric.update(driver_exit=0,command_exit=0,qemu_elapsed_us=45,qemu_cpu_us=53,guest_driver_us=31,
                          qemu_rss_kib=190000,worker_rss_kib=8400,guest=g)
    for n, e in enumerate(history,1):
        e["sequence"]=n
    h = dict(state="complete",task=task,events=history,watermark=len(history),through=len(history),
             recorded="verified",pending=None,launcher=None,revision=r["candidate"],
             grants_restored=0,effects_replayed=0,more=False)
    elapsed = len(ops)*100
    host = dict(samples=2,restarts=int(held),pack_us=14,engine_check_us=20,create_us=20 if held else 40,
                restart_check_us=2 if held else 0,attach_us=100,cleanup_us=24+100*held)
    guest = 300+200*held
    r.update(first_eligible_us=elapsed,elapsed_us=elapsed,memory=dict(controller_pss_peak_sample_kib=2700,
             qemu_peak_rss_kib=190000,guest_worker_peak_rss_kib=8400),
             critical_path=dict(span_ids=list(range(1,len(ops)+1)),guest_host_intervals=host,
             dependent_work_us=elapsed,elapsed_us=elapsed,outside_path_us=0,post_eligible_us=0,
             decision_gaps_us=0,controller_us=elapsed-guest,model_request_us=0,client_wait_us=0,
             guest_stages_us=guest,included_in_guest=dict(qemu_us=90,driver_us=62)))
    if bad=="overlap":
        spans[1]["start_us"]-=1
    if bad=="grade":
        grades[-1]["passed"]=3
    if bad=="launcher":
        h["launcher"]="open"
    if bad=="pending":
        h["pending"]={}
    def write(label, *rows):
        name = phase+label+".jsonl"
        hashes[name] = save(folder/name,*(dict(row,schema="bolt.event/1",seq=i,task=task)
                                         for i,row in enumerate(rows,1)))
    terminal = dict(event="terminal",status="verified",exit=0,receipt=r)
    write("",dict(event="plan",limits=r["limits"]),
          *(dict(event="progress",operation="evidence",data=g) for g in grades),
          dict(terminal,exit=1,status="failed") if bad=="exit" else terminal)
    attempts = [dict(revision=g["revision"], recorded=True, baseline=i==0, dependent_us=300, grade="matched",
                     span_ids=[ops.index(op)+n for n in (1,2,3)])
                for i,(g,op) in enumerate(zip(grades, ("baseline","candidate")))]
    checks = dict(attempts=attempts, dependent_us=600, rejected_us=0)
    write("-explain",dict(event="progress",operation="check_work",data=checks),
          dict(event="progress",operation="critical_path",data=r["critical_path"]),
          dict(event="progress",operation="guest_timing",data=host),*(dict(event="progress",operation="timing",data=s) for s in spans),terminal)
    write("-recover",dict(event="terminal",exit=0,result=h))
    return hashes, elapsed+55


class Replay(unittest.TestCase):
    def test_lane_stream_inventory(self):
        manifest = {name: sha256(name.encode()).hexdigest() for name in ("run","explain","recover")}
        self.assertEqual(m.lane_hashes(manifest), {k+".jsonl":v for k,v in manifest.items()})
        for wrong in (dict(manifest, extra=""), m.lane_hashes(manifest), {"run":manifest["run"]}):
            with self.assertRaises(ValueError):
                m.lane_hashes(wrong)
        with tempfile.TemporaryDirectory(dir=HERE) as temp:
            path = Path(temp)/"run.jsonl"
            manifest["run"] = save(path, dict(phase="run"))
            self.assertEqual(m.records(path, m.lane_hashes(manifest)), [dict(phase="run")])
            save(path, dict(phase="changed"))
            with self.assertRaises(ValueError):
                m.records(path, m.lane_hashes(manifest))

    def checkout(self,bad=None):
        with tempfile.TemporaryDirectory(dir=HERE) as temp:
            d = Path(temp)
            save(d/"study.json",dict(schema="bolt.checkout-launcher/1",binary=m.BINARY,seed=59250,
                human_review_ms=None,pairs=2,inference=False,scripts={}))
            ids = count(1)
            for n in range(2):
                for arm in m.ARMS:
                    omit = bad if n==0 and arm==m.ARMS[1] else None
                    if omit=="missing":
                        continue
                    folder = d/f"{n}-{arm}"
                    folder.mkdir()
                    policy = str(n)*64
                    info = dict(streams={},policy=policy,arm=arm,reviewed=True,checkout_unchanged=True,
                                export=m.EXPORT,before=dict(time_ns=1),after=dict(time_ns=2))
                    for phase in ("fix","check"):
                        task = f"{next(ids):030x}ff"
                        streams, wall = synthetic(folder, phase, task, arm==m.ARMS[1] and phase=="fix",
                                                  policy, omit if phase=="fix" else None)
                        info.update({phase:task,phase+"_us":wall})
                        info["streams"].update(streams)
                    save(folder/"summary.json",dict(info,total_us=info["fix_us"]+info["check_us"]+25,review_export_us=15))
            if bad!="stamp":
                save(d/"complete.json",dict(trials=4,pairs=2,identifiers=38))
            with patch.dict(m.DRIVERS,checkout=(m.digest({}),)):
                return m.report(d)

    def test_offline_pins(self):
        self.assertEqual(pins.derive(Path.cwd()), (m.PINS,m.EXPORT))

    def test_published_lanes(self):
        r = LANES[-1]["receipt"]
        d = m.intervals(r,SPANS,False,GRADES,r["elapsed_us"]+5,WORK)
        self.assertEqual(d["repeated_create_us"],5329399)
        self.assertEqual(d["rejected_us"],11749757)
        self.assertEqual(d["outside_receipt_us"],5)
        self.assertEqual(sum(d[k] for k in m.SPLIT),d["wall_us"])

    def test_bad_guest(self):
        r = LANES[-1]["receipt"]
        for key,value in (("qemu_elapsed_us",10**12),("qemu_cpu_us",None),("qemu_rss_kib",True)):
            spans = deepcopy(SPANS)
            spans[4]["metrics"][key] = value
            with self.assertRaises(ValueError):
                m.intervals(r,spans,False,GRADES,r["elapsed_us"],WORK)

    def test_paired(self):
        result = self.checkout()
        self.assertTrue(result["comparable"],result)
        self.assertEqual(result["arm_stats"]["per_task"]["fix_cleanup_us"]["p50"],124)
        self.assertEqual(result["arm_stats"]["per_task"]["check_cleanup_us"]["p50"],24)
        self.assertEqual(result["paired"]["primary_us"]["p50"],2035/1835)

    def test_incomplete(self):
        for bad in ("missing","stamp","grade","launcher","pending","overlap","exit"):
            with self.subTest(bad=bad):
                result = self.checkout(bad)
                self.assertFalse(result["comparable"])
                self.assertNotIn("paired",result)
                if bad!="stamp":
                    bucket = {"missing":"missing","exit":"failed"}.get(bad,"invalid")
                    self.assertEqual(result["counts"]["per_task"][bucket],1)


if __name__ == "__main__":
    unittest.main()
