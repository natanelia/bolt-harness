#!/usr/bin/env python3
"""Compare separate and grouped repair searches through a scripted loopback peer.
The unit binary is built with the isolated broker fixture. No live account is used.
"""
import argparse
import json
import os
from pathlib import Path
import tempfile
import threading

from check_login import AUTH, LOGIN, MARK, MODEL, RESPONSES, Service, interact
from compare import require, sha, tree

WORDS = ["Grey", "saved = 42", "approved", "missing"]
DENSE = ["north", "south", "east", "west"]
LABEL = 'export const label = "Grey"; // λ\r\n'
NEIGHBOR = "src/" + "a"*175 + "/" + "b"*179 + ".ts"


def byte_count(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())


class Fixture(Service):
    def response(self, request):
        self.sizes.append(byte_count(request))
        shapes = request["text"]["format"]["schema"]["properties"]["action"]["anyOf"]
        group, = [s for s in shapes if "queries" in s["properties"]]
        require(group["additionalProperties"] is False and
                sorted(group["required"]) == ["include_line", "op", "queries"],
                "Incomplete grouped action schema")
        multi, = [s for s in shapes if "ranges" in s["properties"]]
        part = multi["properties"]["ranges"]["items"]
        require(multi["additionalProperties"] is False and sorted(multi["required"]) == ["op","ranges"]
                and part["additionalProperties"] is False and sorted(part["required"]) == ["end","path","start"],
                "Incomplete range schema")
        change, = [s for s in shapes if "edits" in s["properties"]]
        edits = change["properties"]["edits"]["items"]["anyOf"]
        deletion = [s for s in edits if "delete" in s["properties"]]
        require(len(deletion) == int(self.mode == "remove"), "Deletion leaked into a different grant")
        if deletion:
            require(sorted(deletion[0]["required"]) == ["delete","span"]
                    and deletion[0]["properties"]["delete"]["enum"] == [True]
                    and not deletion[0]["additionalProperties"], "Inconsistent removal operands")
        return super().response(request)

    def decision(self, context):
        require(context["mode"] == "fix" and len(context["files"]) == 2, "Unexpected access")
        rows = [item["result"] for item in context["recent"]]
        if self.mode == "remove":
            file, = [row for row in context["files"] if row["path"] == "names.ts"]
            require("removal" in context and not file["editable"], "Removal grants are distinct")
            if context["base"] == "r0":
                require(file["deletable"] and not file["deleted"], "Missing explicit grant")
                if not rows:
                    return dict(op="inspect", path="names.ts", query="", start=1, end=0)
                view, = rows
                require(view["deletable"] and not view["editable"] and not view["more"]
                        and view["text"] == LABEL+"export const saved = 42;\r\n", "Incomplete deletion view")
                return dict(op="change",base="r0",edits=[dict(span=view["span"],delete=True)])
            require(file["deleted"] and not file["deletable"] and file["bytes"] == 0
                    and context["base"] == "r1" and len(rows)==1, "Stale file listing")
            tombstone, = rows[0]["fresh"]
            require(tombstone["deleted"] and tombstone["text"] == "" and not tombstone["deletable"]
                    and tombstone["span"] != "s1", "Old content still available")
            return dict(op="finish", refs=[tombstone["span"]], answer="The private revision omits names.ts.")
        require("removal" not in context, "A regular edit was given removal instructions")
        if context["base"] == "r1":
            if self.mode == "range_explain":
                retained = rows.pop(0)
                member, = retained["ranges"]
                require(retained["omitted_stale"] == 2 and member["path"] == NEIGHBOR
                        and not member["editable"] and member["text"] == "// approved\n"
                        and member["base"] == "r1" and member["span"] not in ("s1","s2","s3"),
                        "Unchanged range was missing or stale")
            require(self.mode in ("explain","range_explain") and len(rows) == 1 and "check" in rows[0],
                    "Superseded grouped result carried across revisions")
            current, = rows[0]["fresh"]
            require(current["base"] == "r1" and current["span"] != "s1"
                    and current["text"] == LABEL.replace("Grey", "Gray"), "Stale explanation span")
            return dict(op="finish", refs=[current["span"]], answer="The label uses Gray in names.ts.")
        require(context["base"] == "r0", "Unexpected private base")
        if self.mode.startswith("range_"):
            lines = [dict(path=path,start=index,end=index) for path,index in
                     [("names.ts",1), (NEIGHBOR,1), ("names.ts",2)]]
            if self.mode == "range_serial":
                if len(rows) < len(lines):
                    return dict(op="inspect", query="", **lines[len(rows)])
            elif not rows:
                require(self.mode != "range_focus", "Missing approved opening ranges")
                return dict(op="inspect", ranges=lines)
            else:
                rows, = rows
                rows = rows["ranges"]
            require([{k:row[k] for k in ("path","start","end")} for row in rows] == lines
                    and [row["text"] for row in rows] == [LABEL,"// approved\n","export const saved = 42;\r\n"]
                    and [row["editable"] for row in rows] == [True,False,True]
                    and [row["span"] for row in rows] == ["s1","s2","s3"],"Incomplete ranges")
            return dict(op="change", base="r0", edits=[dict(span="s1",old="Grey",new="Gray")])
        if self.mode == "dense":
            if not rows:
                return dict(op="inspect", queries=DENSE, include_line=True)
            dense = rows.pop(0)["results"]
            require([r["query"] for r in dense] == DENSE and
                    all(r["matches"] == 24 and r["truncated"] and 0 < len(r["hits"]) < 24
                        and byte_count(r["hits"]) <= 8192 and "citation" not in r
                        for r in dense), "A dense result lost a count or exceeded its preview")
        if self.mode == "separate":
            if len(rows) < len(WORDS):
                return dict(op="inspect", query=WORDS[len(rows)], path="", start=0, end=0)
        elif not rows:
            require(self.mode != "preselected", "Missing opening search decision")
            return dict(op="inspect", queries=WORDS, include_line=True)
        else:
            rows = rows[0]["results"]
            require([r["query"] for r in rows] == WORDS, "Group order changed")
        require([r["matches"] for r in rows] == [1, 1, 1, 0] and
                "citation" not in rows[-1] and not rows[2]["citation"]["editable"],
                "Missing preservation evidence or changed grants")
        line = rows[0]["citation"]
        require(line["text"] == LABEL and line["editable"] and line["path"] == "names.ts"
                and line["base"] == "r0" and line["span"] == "s1", "Bad preimage")
        return dict(op="change", base=line["base"],
                    edits=[dict(span=line["span"], old="Grey", new="Gray")])


def exercise(root, server, unit):
    work, home, state = root/"repo", root/"home", root/"state"
    for entry in (work, home, root/"empty"):
        entry.mkdir(mode=0o700)
    (root/"temporary-fixture").touch()
    (work/"names.ts").write_bytes((LABEL + "export const saved = 42;\r\n").encode())
    neighbor = work/NEIGHBOR
    neighbor.parent.mkdir(parents=True)
    neighbor.write_text("// approved\n" + "".join(("// " + w + "Ω"*94 + "\n")*24 for w in DENSE))
    checks = [dict(name=n, path="names.ts", literal=t, before=b, after=a) for n,t,b,a in
              (("old","Grey",1,0),("new","Gray",0,1),("keep","saved = 42",1,1))]
    (root/"checks.json").write_text(json.dumps(dict(kind="text", cases=checks)))
    original = tree(work)

    def run(mode, args, routes):
        server.mode, server.sizes = mode, []
        server.calls.clear()
        env = dict(HOME=str(home), PATH=str(root/"empty"), LC_ALL="C", LANG="C",
                   BOLT_UNIT_PORT=str(server.server_port),
                   BOLT_UNIT_ARGS=json.dumps(["bh", "--state", str(state), *args]))
        code, events, _ = interact([unit,"--ignored","--exact",MARK,"--nocapture"], env, work,
                                   server,mode,False,True,False)
        require(code == 0 and not server.failed and server.calls == routes,
                (mode,code,server.failed,len(server.calls)))
        require(tree(work) == original, "Modified host project")
        if "--json" in args:
            require(sum(e["event"] == "terminal" for e in events) == 1 and
                    events[-1]["event"] == "terminal", "Missing terminal event")
        return events

    run("login", LOGIN, AUTH)
    trials = {}
    reference = None
    for mode, count in (("separate",5), ("grouped",2), ("preselected",1), ("dense",3), ("explain",3),
                        ("range_serial",4), ("range_group",2), ("range_focus",1), ("range_explain",3)):
        args = ["fix","Use Gray in the label","--file","names.ts","--read",NEIGHBOR,
                "--json","--contract",str(root/"checks.json"),"--model",MODEL,"--max-decisions","5"]
        if mode in ("explain","range_explain"):
            args.append("--explain-change")
        if mode == "preselected":
            for word in WORDS:
                args.extend(["--focus-query", word])
        if mode == "range_focus":
            args.extend(["--focus", f"names.ts:1,{NEIGHBOR}:1,names.ts:2"])
        events = run(mode, args, [RESPONSES]*count)
        receipt = events[-1]["receipt"]
        sizes = [e["data"]["bytes"] for e in events if e.get("operation")=="decision"]
        require(receipt["status"] == "verified" and receipt["provider"] == "chatgpt" and
                receipt["usage"]["decisions"] == receipt["usage"]["chatgpt_requests"] == len(sizes) == count
                and sizes == server.sizes and not receipt["host_changes"] and not receipt["unresolved_effects"]
                and receipt["usage"]["checks"] == 2 and receipt["after"]["passed"] == 3,
                "Incomplete repair")
        result = {k:receipt[k] for k in ("base","candidate","before","after")}
        if reference is None:
            reference = result
        require(result == reference and result["candidate"] != result["base"], "Different artifact or grade")
        require(run("review",["--json","review",receipt["task"]],[])[-1]["receipt"] == receipt,
                "Replay changed the evidence")
        trials[mode] = dict(requests=count, body_bytes=sizes, total_bytes=sum(sizes),
                            checks=receipt["usage"]["checks"], passed=receipt["after"]["passed"])
        print(mode, count, "requests,", sum(sizes), "request body bytes", flush=True)
    contract = root/"retire.json"
    contract.write_text(json.dumps(dict(kind="text",cases=[
        dict(name="remove file",path="names.ts",measure="presence",before=1,after=0),
        dict(name="preserve",path=NEIGHBOR,literal="approved",before=1,after=1)])))
    events = run("remove", ["fix","Retire names and keep approved code","--delete","names.ts",
                 "--read",NEIGHBOR,"--contract",str(contract),"--json","--explain-change","--model",MODEL],
                 [RESPONSES]*3)
    removed=events[-1]["receipt"]
    require(removed["status"]=="verified" and removed["usage"]["edits"]==1
            and removed["usage"]["checks"]==2 and removed["after"]["passed"]==2
            and removed["references"][0]["absent"] and not removed["host_changes"]
            and not removed["unresolved_effects"], "No current verified removal")
    extra=dict(requests=3, body_bytes=server.sizes, checks=2, absence_cited=True, host_changes=False)
    require(run("review",["--json","review",removed["task"]],[])[-1]["receipt"]==removed,
            "Replayed removal changed")
    print("Private removal with an absence citation passed",flush=True)
    return dict(schema="bolt.repair-search/1", unit=sha(unit), driver=sha(Path(__file__)), removal=extra,
                peer=sha(Path(__file__).resolve().parents[1]/"tests/fixtures/chatgpt_server.py"),
                external_network=False,live_account=False, scripted=True,
                same_revision_and_grade=True,reviewed_offline=True, trials=trials)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--unit",required=True,type=Path)
    parser.add_argument("--out",required=True,type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    with Fixture() as server, tempfile.TemporaryDirectory(prefix="bolt-login-test-") as root:
        thread = threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            report = exercise(Path(root),server,args.unit.resolve(strict=True))
        finally:
            server.shutdown()
            thread.join()
    with args.out.open("x") as output:
        print(json.dumps(report,indent=2),file=output)


if __name__=="__main__":
    main()
