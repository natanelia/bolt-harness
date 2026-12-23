#!/usr/bin/env python3
"""Finish the unused slots of the interrupted TypeScript lab schedule. Never replay the lost trial."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import random
import struct
import zlib

from compare import ARMS, ROOT, SUCCESS, environment, guest, require, sha, summary, tree

LAB = ROOT/"evidence"/"optimization"/"interruption"
CASE = "typescript"
PREFIX = "e25b30bbaad9f20339947f5ad89d8366c866592f7716ee9f963ca50c03596801"


def journal_records(text):
    data = base64.b64decode(text.strip(),validate=True)
    previous = bytes(32)
    result = []
    while data:
        require(48<=len(data)<=1024,"Unexpected journal size")
        magic,sequence,size,link = struct.unpack("<4sII32s",data[:44])
        require(magic==b"BH3\0" and sequence==len(result)+1 and link==previous
                and size+48<=len(data),"Journal chain mismatch")
        frame = data[:size+48]
        require(zlib.crc32(frame[:-4])==int.from_bytes(frame[-4:],"little"),"Bad journal CRC")
        result.append(json.loads(frame[44:-4]))
        data = data[len(frame):]
        previous = hashlib.sha256(frame).digest()
    return result


def observe_loss(start,intent,events,explain,before):
    require(start["event"]=="start" and start["base"]==intent["revision"]==before["base"]
            and intent["event"]=="intent" and intent["operation"]=="guest"
            and start["task"]!=before["task"] and explain["task"]==start["task"]
            and explain["event"]=="terminal" and explain["exit"]==6 and explain["status"]=="unresolved"
            and intent["effect"] in explain["reason"],"The lost result has no matching pending intent")
    require([x["Action"] for x in events]==["create","attach","start","die","destroy"]
            and all(events[i]["timeNano"]<events[i+1]["timeNano"] for i in range(4))
            and len({x["Actor"]["ID"] for x in events})==1,"No complete local container lifecycle")
    for e in events:
        a = e["Actor"]["Attributes"]
        require(e["Type"]=="container" and e["scope"]=="local" and a["name"]=="bh-"+intent["effect"]
                and a["org.bolt.effect"]==intent["effect"] and a["image"]==before["runner"],
                "Wrong guest or missing effect ID")
    # The daemon observed teardown. Its exit code cannot recover the task's receipt.
    return dict(arm="control",position=1,pair=11,warmup=False,task=start["task"],base=start["base"],
                status="interrupted",interrupted=True,process_us=None,effect=intent["effect"],
                reasons=["Controller lost before receipt. Local guest destroyed. No replay."])


def preserved():
    prefix = LAB/"prefix.jsonl"
    require(sha(prefix)==PREFIX,"Original samples changed")
    data = list(map(json.loads,prefix.read_bytes().splitlines()))
    require(len(data)==24 and data[0]["case"]==CASE and data[0]["pairs"]==100 and data[0]["seed"]==5164
            and data[-1]["arm"]=="candidate" and data[-1]["position"]==0 and data[-1]["pair"]==11
            and data[1]["arm"]=="control","Mismatched stopped trial")
    start,intent = journal_records((LAB/"journal.b64").read_bytes())
    events=list(map(json.loads,(LAB/"guest.jsonl").read_bytes().splitlines()))
    explain,=list(map(json.loads,(LAB/"explain.jsonl").read_bytes().splitlines()))
    loss = observe_loss(start,intent,events,explain,data[1])
    return data+[loss]


def emit(out,row):
    out.write((json.dumps(row,sort_keys=True,separators=(",",":"))+"\n").encode())
    out.flush()


def finish(control,candidate,path,work):
    data = preserved()
    meta,*samples = data
    source = Path(__file__).with_name("compare.py")
    require(sha(source)==meta["benchmark_sha256"],"Measurement code changed")
    project=ROOT/"examples/catalog"
    original=tree(project)
    require(hashlib.sha256(json.dumps(original,sort_keys=True).encode()).hexdigest()==meta["project"],
            "Selection changed")
    binaries = dict(control=control,candidate=candidate)
    require({k:sha(p) for k,p in binaries.items()}==meta["binaries"],"Build changed")
    order = [i%2 for i in range(meta["pairs"])]
    random.Random(meta["seed"]).shuffle(order)
    work.mkdir(mode=0o700, exist_ok=False)
    with path.open("xb") as out:
        out.write((LAB/"prefix.jsonl").read_bytes())
        emit(out,samples[-1])
        resumed = environment()
        for pair in range(12,meta["pairs"]+1):
            for pos,arm in enumerate(ARMS[::-1] if order[pair-1] else ARMS):
                binary=binaries[arm]
                require(sha(binary)==meta["binaries"][arm],"Executable changed")
                # The original guest() owns both clocks, receipt checks and output capture.
                row = dict(arm=arm,position=pos,warmup=False,pair=pair)
                row.update(guest(binary,project,work/f"state-{pair}-{pos}",CASE))
                emit(out,row)
                samples.append(row)
                require(tree(project)==original,"Project changed")
                if row["status"] in SUCCESS:
                    require(all(row[k]==samples[1][k] for k in ("base","patch","revision","observable")),
                            "Different delivery after restart")
        require(len(samples)==202,"Wrong attempt count")
        emit(out,dict(summary=summary(samples[2:]),end=environment(),
                      continuation=dict(first_pair=12,resumed=resumed,prefix=PREFIX,program=sha(Path(__file__)))))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control",type=Path)
    parser.add_argument("candidate",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--work",type=Path,required=True)
    args=parser.parse_args()
    finish(args.control.resolve(strict=True),args.candidate.resolve(strict=True),args.out,args.work)
