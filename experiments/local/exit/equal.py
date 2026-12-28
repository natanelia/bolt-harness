#!/usr/bin/env python3
"""Apply the exact pilot method to both model workers with an equal two-second exit allowance."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0,str(HERE.parent))
import close

METHOD = "0ff99a8142de5881e7000f9940054b5ff1dafe8b7bf329f013a0ba0561c38593"
BUILDS = {
    "before":"c1a5091b3e442577de5c5dae6815faa9f6d8d36871f08aa1e23fb8ab66335707",
    "after":"dd3e9e255acf2d07f908513fcc0da4d9a906adba48692621df571f5ff9369572",
}
PEER = "6815ad820039c5df82c4388a61b5a2fc22b36047eb2ae4ea1e82d111f9fb17ae"
BINDINGS = {
    "before":{"chat.py":"d0916d33e7b8b43fadab7cf7d332a3d308349fe4fb67b160cb8c2f8f6633f096","peer.py":PEER},
    "after":{"chat.py":"cef6f6402eeccee64f0c0cbbc9ad1930bc02382347b5eb719eafb8affc58805e","peer.py":PEER},
}
pilot_files, check_pilot, watched = close.driver, close.audit, close.watched


def live_handles(proc):
    # The fixture may finish a model file read between listing fdinfo and
    # reading that temporary entry. Retry only the entire observation.
    for attempt in range(5):
        try:
            return watched(proc)
        except FileNotFoundError as exc:
            if (attempt == 4 or not exc.filename or Path(exc.filename).parent != proc/"fdinfo"
                    or not Path(exc.filename).name.isdecimal() or not (proc/"fdinfo").is_dir()):
                raise


def methods():
    return {**pilot_files(),str(HERE.relative_to(close.ROOT)):close.digest(HERE)}


def results(path):
    totals=check_pilot(path)
    head,*events,tail=map(json.loads,path.read_bytes().splitlines())
    close.require(head["pins"]==BINDINGS, "Wrong Python inputs")
    trials={k:[] for k in BUILDS}
    for item in events:
        if item["trial"]:
            trials[item["arm"]].append(item["result"])
    match=list(zip(trials["before"],trials["after"],strict=True))
    for field in ("cancel","terminal","close"):
        totals[field]=dict(wins=sum(b[field]<a[field] for a,b in match),
                           median_ratio=round(close.median(b[field]/a[field] for a,b in match),4))
    totals["warmup_failures"]=[e["arm"] for e in events if e["trial"]==0 and e["result"]["status"]]
    return totals


if __name__ == "__main__":
    close.require(close.digest(close.HERE)==METHOD,"Method changed")
    # Set the trial's two explicit launcher inputs and include this file in
    # both method checks. The observation and acceptance rules stay fixed.
    close.ARMS = BUILDS
    close.driver = methods
    close.watched = live_handles
    close.audit = results
    close.main()
