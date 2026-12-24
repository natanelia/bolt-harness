#!/usr/bin/env python3
"""Paired legacy command acknowledgements. Uses only the synthetic protocol peer."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

from check_streams import CLIENT, scope
from compare import require, sha, terminal


def observe(binary, mode):
    with scope("transcript",4) as (root, selection, marker):
        stub = marker.with_suffix("")
        peer = stub.with_name(mode)
        stub.rename(peer)
        selection[selection.index(str(stub))] = str(peer)
        command = [binary, "--json", "--state", root/"state", "ask", "Locate the label", *selection]
        out = subprocess.run(command, cwd=root/"project", stdin=subprocess.DEVNULL, capture_output=True,
                             env={"HOME":str(root),"PATH":"","LANG":"C.UTF-8","TERM":"dumb"}, timeout=15)
        result = terminal(out.stdout)[-1]
        receipt = result["receipt"]
        require(not out.stderr and result["exit"]==out.returncode and not receipt["host_changes"],
                "Unexpected subprocess outcome")
        require(b"withheld-message" not in out.stdout and
                all(b"withheld-message" not in p.read_bytes() for p in (root/"state").glob("*.bolt")),
                "Untrusted intermediate data persisted")
        return dict(status=receipt["status"], exit=out.returncode,
                    calls=len(peer.with_suffix(".audit").read_text().splitlines()),
                    reported=receipt["usage"]["reported_turns"],pending=len(receipt["unresolved_effects"]))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary",type=Path)
    p.add_argument("--control",type=Path)
    p.add_argument("--out",type=Path,required=True)
    a = p.parse_args()
    programs = dict(candidate=a.binary.resolve(strict=True))
    if a.control:
        programs["control"]=a.control.resolve(strict=True)
    cases = ["framed","auth","bad-id","unfinished","mismatch","failed-tail","failed-signal",
             "failed-zero","contradict-exit","dupe-field","deep","duplicate","tail","unexpected","oversize","lost"]
    report = dict(schema="bolt.cli-ack/1", peer=sha(CLIENT), binaries={k:sha(v) for k,v in programs.items()},
                  script=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  scope="Offline synthetic CLI. No model, credentials, guest or external network.", cases={})
    for i,mode in enumerate(cases):
        order = list(programs) if i%2 else list(reversed(programs))
        rows = {key:observe(programs[key],mode) for key in order}
        report["cases"][mode] = rows
        expected = {"framed":("answered",0,2,2,0),"auth":("provider",4,1,0,0)}.get(mode,("unresolved",6,1,0,1))
        require(tuple(rows["candidate"].values()) == expected, f"Unexpected {mode} record {rows!r}")
        print(mode,*(key+"="+row["status"] for key,row in rows.items()),flush=True)
    with a.out.open("x") as f:
        json.dump(report,f,indent=2)
        f.write("\n")


if __name__=="__main__":
    main()
