#!/usr/bin/env python3
"""Test continuation after account renewal and alias replacement using only a local issuer."""
import argparse
import json
import os
from pathlib import Path
import tempfile
import threading

from check_login import AUTH, FIX, LOGIN, MARK, RESPONSES, Service, interact
from compare import require, sha, tree


class BranchService(Service):
    def tokens(self, params):
        status, data = super().tokens(params)
        if self.mode == "wrong_account" and status == 200:
            # This is a valid separate synthetic registration.
            self.access,self.refresh = data["access_token"],data["refresh_token"]
        return status,data

    def decision(self, context):
        if context["base"]=="r1":
            require(context["mode"]=="fix" and context["recent"], "Incomplete branch context")
            return dict(op="finish", refs=["s1"], answer="The private label uses Gray in names.ts.")
        return super().decision(context)


def exercise(root, peer, unit):
    work, home, state = root/"checkout", root/"home", root/"state"
    for entry in (work,home,root/"empty"):
        entry.mkdir(mode=0o700)
    (root/"temporary-fixture").touch()
    (work/"names.ts").write_text('export const label = "Grey";\nexport const saved = 42;\n')
    counts = [dict(name=n,path="names.ts",literal=t,before=b,after=a) for n,t,b,a in
              (("old","Grey",1,0),("new","Gray",0,1),("keep","saved",1,1))]
    (work/"cases.json").write_text(json.dumps(dict(kind="text",cases=counts)))
    initial = tree(work)
    events = []
    private = []

    def run(mode, args, rc, calls, returning=False):
        env = dict(HOME=str(home),PATH=str(root/"empty"),LANG="C",LC_ALL="C",
                   BOLT_UNIT_ARGS=json.dumps(["bh","--state",str(state),*args]),
                   BOLT_UNIT_PORT=str(peer.server_port))
        peer.mode = mode
        peer.calls.clear()
        code, rows, _ = interact([unit,"--ignored","--exact",MARK,"--nocapture"],
                                  env,work,peer,mode,returning,True,False)
        requests = peer.calls.count(RESPONSES)
        print(mode, "exit", code, "synthetic inference requests", requests, flush=True)
        require(not peer.failed and peer.calls==calls and code==rc, (mode,code,peer.failed,requests))
        require(tree(work)==initial and all(item not in json.dumps(rows) for item in private),
                "Changed source or exposed private identity")
        events.append(dict(mode=mode,exit=code,inference=requests))
        if "--json" in args:
            require(rows[-1]["exit"]==code and sum(item["event"]=="terminal" for item in rows)==1,
                    "Missing or repeated terminal outcome")
            return rows[-1]

    def identity():
        obj = json.loads((home/".bolt-auth/profile-default.json").read_bytes())
        private.extend([obj["identity"],obj["session"]["id"]])
        return obj["identity"], obj["session"]["id"]

    run("login",LOGIN,0,AUTH)
    principal, session = identity()
    parent = run("fix",FIX,0,[RESPONSES])["receipt"]
    require(parent["status"]=="verified", "No eligible starting point")
    journal = state/(parent["task"]+".bolt")
    before = sha(journal)
    fork = [*FIX,"--fork",parent["task"],"--explain-change"]
    run("reauthorize",[*LOGIN,"--reauthorize"],0,AUTH,True)
    same, renewed = identity()
    require(same==principal and renewed!=session, "Expected same user and a new grant")
    child = run("same_subject",fork,0,[RESPONSES])["receipt"]
    require(child["candidate"]==parent["candidate"] and child["parent"]["task"]==parent["task"]
            and child["references"] and child["status"]=="verified", "Renewed owner lost the branch")

    # Only the synthetic fixture's temporary registration is replaced. Keep
    # the host, alias, selected model, paths and source bytes unchanged.
    (home/".bolt-auth/profile-default.json").rename(root/"first-registration")
    run("wrong_account",LOGIN,0,AUTH)
    other, _ = identity()
    require(other!=principal, "Expected a distinct verified test subject")
    blocked = run("different_subject",fork,2,[])
    require(blocked["status"]=="blocked", "Different principal reused the branch")
    require(run("review",["review",parent["task"],"--json"],0,[])["receipt"]==parent,
            "A review requires only the original evidence")
    run("independent",FIX,0,[RESPONSES])
    require(sha(journal)==before, "Original task changed")
    return dict(schema="bolt.principal/1",unit=sha(unit),driver=sha(Path(__file__)),
                external_network=False,live_account=False,unchanged_parent=True,cases=events)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--unit",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    a = p.parse_args()
    os.umask(0o077)
    with BranchService() as server, tempfile.TemporaryDirectory(prefix="bolt-login-test-") as tmp:
        thread = threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            result=exercise(Path(tmp),server,a.unit.resolve(strict=True))
        finally:
            server.shutdown()
            thread.join()
    with a.out.open("x") as file:
        print(json.dumps(result,indent=2),file=file)


if __name__=="__main__":
    main()
