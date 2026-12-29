#!/usr/bin/env python3
"""Select exact sources from an oversized tree in a real NymCode terminal and check actual model inputs."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import secrets
import select
import subprocess
import sys
import tempfile

from check_chat import PLAIN, receive, terminal
from check_chat_repair import PEER
from compare import require, sha

FILE = "src/label.ts"
PRIVATE = "notSelectedMarker"
HIDDEN_LINE = "hiddenCallerTail"
CALLER = "src/widget.ts"
TEST = "src/price.test.ts"
GROUP = [FILE, TEST, CALLER]
RANGES = [(CALLER, 2), (FILE, 2), (TEST, 1), (CALLER, 3)]
SPEC = ",".join(f"{p}:{n}" for p,n in RANGES)


def fixture(directory):
    spec = importlib.util.spec_from_file_location("local_peer", PEER)
    peer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(peer)
    previous = peer.decide_fixture

    def inspect(request, checkpoint=None):
        prompt = request["prompt"]
        context = json.loads(prompt.strip().splitlines()[-1])
        files = [f["path"] for f in context["files"]]
        require(PRIVATE not in prompt and HIDDEN_LINE not in prompt and "padding0.ts" not in prompt and "first comment" not in prompt
                and "later comment" not in prompt, "Unexpected source reached the peer")
        focus = context["recent"][-1]["result"]
        if files == GROUP:
            rows = focus["ranges"]
            require([(row["path"],row["start"]) for row in rows] == RANGES
                    and all(row["end"] == row["start"] for row in rows), "Wrong ranges or order")
            require(context["mode"] == "fix" and len(context["recent"]) == 1
                    and all(row["editable"] == (row["path"] != TEST)
                            for row in context["files"] + rows), "Unexpected authority")
            require([row["span"] for row in rows] == ["s1","s2","s3","s4"] and
                    [row["text"] for row in rows] == ["const fallback = 'Grey';\n",
                        "const color = 'Grey';\n","export const testCase = 1;\n",
                        "export const title = fallback;\n"], "Unexpected opening bytes")
            with (directory.parent/"requests.jsonl").open("a") as log:
                print(json.dumps(dict(mode="fix", files=files, ranges=RANGES,
                                      selected=sum(f["bytes"] for f in context["files"]),
                                      excerpt=sum(len(r["text"].encode()) for r in rows),
                                      bytes=len(prompt.encode()))), file=log)
            edits = [dict(span=r["span"], old="Grey", new="Gray") for r in rows[:2]]
            action = dict(op="change", base=context["base"], edits=edits)
            return dict(input_tokens=0, output_tokens=0, action=action)
        require(files == [FILE], "Wrong single file")
        require(focus["start"] == focus["end"] == 2 and "Grey" in focus["text"], "Unexpected focus")
        with (directory.parent/"requests.jsonl").open("a") as log:
            print(json.dumps(dict(mode=context["mode"], files=files, start=focus["start"],
                                  end=focus["end"], selected=context["files"][0]["bytes"],
                                  excerpt=len(focus["text"].encode()), bytes=len(prompt.encode()))), file=log)
        return previous(request, checkpoint)

    peer.decide_fixture = inspect
    sys.argv = [str(PEER), str(directory), "--memory-mib", "128", "--fixture"]
    peer.main()


def test(binary, root, witness=False, group=False, matches=False):
    project = root/"project"
    state, transport = root/"state", root/"peer"
    profile = transport/"profile.json"
    requests = root/"requests.jsonl"
    folder = project/"src"
    folder.mkdir(parents=True)
    original = b"// first comment\nconst color = 'Grey';\n// later comment\n"
    source = project/FILE
    source.write_bytes(original)
    (folder/"hidden.py").write_text("print('"+PRIVATE+"')\n")
    (folder/"large.ts").write_bytes(b"// input\n"*16000)
    (folder/"price.test.ts").write_text("export const testCase = 1;\n")
    for i in range(128):
        (folder/f"padding{i}.ts").write_text("// "+PRIVATE+"\n" + "// filler\n"*512)
    rule = root/"rule.json"
    rule.write_text(json.dumps(dict(kind="text",cases=[
        dict(name="old",path=FILE,literal="Grey",before=1,after=0),
        dict(name="new",path=FILE,literal="Gray",before=0,after=1),
        dict(name="keep",path=FILE,literal="const color",before=1,after=1)])))
    if witness:
        partial = json.loads(rule.read_text())
        del partial["cases"][1]["after"]
        rule.write_text(json.dumps(partial))
    contract = rule.read_bytes()
    if group:
        caller = project/CALLER
        body = ("// "+HIDDEN_LINE+"\nconst fallback = 'Grey';\nexport const title = fallback;\n// "+HIDDEN_LINE+"\n").encode()
        caller.write_bytes(body)
        (folder/"chunk.ts").write_text(("//"+"a"*6200+"\n") * 2)
        opening = folder/"opening.ts"
        opening_body = ("// start\n" + "// middle\n" * 98 + "// lastVisible\n// " + PRIVATE + "\n").encode()
        opening.write_bytes(opening_body)
        batch = root/"group.json"
        cases = [dict(name=tag+str(i),path=p,literal=token,before=n,after=1-n)
                 for i,p in enumerate([CALLER,FILE])
                 for tag,token,n in [("old","Grey",1),("new","Gray",0)]]
        cases.append(dict(name="preserved",path=TEST,literal="testCase",before=1,after=1))
        batch.write_text(json.dumps(dict(kind="text",cases=cases)))
    before = {p:sha(p) for p in folder.iterdir()}
    key = secrets.token_hex(32)
    env = dict(PATH=os.defpath, HOME=str(root), NYMCODE_LOCAL_SECRET=key)
    command = [sys.executable, "-EsB", Path(__file__).resolve(), "--serve", transport]
    peer = subprocess.Popen(command, cwd=root, env=env, stdout=subprocess.PIPE, text=True)
    names = []
    try:
        require(select.select([peer.stdout], [], [], 5)[0] and peer.stdout.readline().strip() == str(profile),
                "Offline fixture unavailable")
        args = ["chat","--print","--state",state,"--provider","local","--local-profile",profile]
        with terminal(binary, root, args, NYMCODE_LOCAL_SECRET=key) as (_, fd, _):
            receive(fd, PLAIN)

            def submit(name, command, *wanted, forbidden=PRIVATE):
                os.write(fd, command.encode()+b"\r")
                response = receive(fd, PLAIN, 15)
                require(key.encode() not in response, "Credential exposed")
                missing = [w for w in wanted if w.encode() not in response]
                require(not missing and forbidden.encode() not in response,
                        (name, missing, forbidden.encode() in response, response[-1400:]))
                names.append(name)
                return response

            submit("none", "/pick src/label.ts", "one /context")
            submit("tree", "/context src","read tree")
            submit("filter", "/glob *.ts","*.ts")
            submit("too_wide", "/ask Where is the color?", "Budget exhausted")
            submit("outside", "/pick src2/label.ts", "inside the selected")
            submit("filtered", "/pick src/hidden.py", "outside the filtered")
            submit("oversize", "/pick src/large.ts:1", "Budget exhausted")
            submit("range", "/pick src/label.ts:20", "range")
            submit("no_change", "/show", "read tree", "*.ts", forbidden="Require ")
            submit("search", '/find-all ["Grey","missingLabel"]', "src/label.ts:2", "0 matches")
            submit("tree_pin", "/require", "must match")
            submit("existing_pin", "/pick src/label.ts:2", "exact directory grant")
            submit("clear_pin", "/require clear", "cleared", "read tree")
            if matches:
                submit("consumed", "/pick matches", "First use /find")
                submit("empty_term", '/find-all ["Grey","missingLabel"]', "0 matches")
                submit("missing_term", "/pick matches", "Every term must match", forbidden="Grey")
                submit("truncated", "/find filler", "first 8 matches")
                submit("require_complete", "/pick matches", "no truncation", forbidden="whole file pinned")
                submit("mutable", "/find const color", "1 matches")
                stamp = source.stat().st_mtime_ns
                source.write_bytes(original.replace(b"later", b"other"))
                os.utime(source, ns=(stamp, stamp))
                submit("changed_match", "/pick matches", "Stale evidence", forbidden="Grey")
                source.write_bytes(original)
                submit("membership", "/find const color", "1 matches")
                new = folder/"new.ts"
                new.write_bytes(b"// no previous hit\n")
                submit("new_member", "/pick matches", "Stale evidence", forbidden="Grey")
                new.unlink()
                submit("retry", "/pick matches", "First use /find")
                submit("unchanged", "/show", "read tree", "*.ts", forbidden="Require ")
                submit("single", '/find-all ["const color","color ="]', "1 matches")
                require(not requests.exists(), "A local lookup reached the peer")
            submit("read_pick", "/pick matches" if matches else "/pick src/label.ts:2", "read only", "pinned", "Grey", forbidden="later comment")
            submit("selection", "/show", "read", "Require", "src/label.ts:2", forbidden="read tree")
            submit("no_promotion", "/file src/label.ts", "different grant")
            stamp = source.stat().st_mtime_ns
            source.write_bytes(original.replace(b"later",b"other"))
            os.utime(source, ns=(stamp, stamp))
            submit("changed_elsewhere", "/ask Where is the label?", "Stale evidence")
            require(not requests.exists(), "Unverified source reached the peer")
            source.write_bytes(original)
            submit("ask", "/ask Where is the label?", "Matched", "The label is defined")
            submit("clear", "/clear", "selection cleared")
            if group:
                submit("multi_context", "/context src", "read tree")
                submit("multi_glob", "/glob *.ts", "*.ts")
                for scenario, selector, message in [
                        ("outside", "src2/a.ts:1", "inside the selected"),
                        ("filtered", "src/hidden.py:1", "outside the filtered"),
                        ("range", CALLER+":7", "range"),
                        ("overlap", FILE+":1-2", "disjoint"),
                        ("oversized", "src/large.ts:1", "Budget exhausted"),
                        ("aggregate", "src/chunk.ts:1,src/chunk.ts:2", "12 KiB total"),
                        ("empty", "", "comma-separated approved paths"),
                        ("missing_line", TEST, "comma-separated approved paths"),
                        ("too_many", ",".join([TEST+":1"]*8), "comma-separated approved paths")]:
                    submit("batch_"+scenario, "/pick "+FILE+":2,"+selector, message, forbidden="Grey")
                submit("nothing_pinned", "/show", "read tree", "*.ts", forbidden="Require ")
                submit("multi_read", "/pick "+SPEC, "read only", "Opening lines 3", forbidden="private edits allowed")
                submit("no_multi_promote", "/file "+CALLER, "different grant")
                submit("multi_reset", "/clear", "selection cleared")
                submit("open_context", "/context src", "read tree")
                submit("open_mixed", "/pick "+FILE+",src/opening.ts:1", "comma-separated approved paths",
                       forbidden="whole file pinned")
                submit("open_repeated", "/pick "+FILE+","+FILE, "disjoint", forbidden="Grey")
                submit("open_overflow", "/pick "+FILE+",src/chunk.ts", "12 KiB total", forbidden="Grey")
                submit("open_failed", "/show", "read tree", forbidden="Require ")
                spec = "src/opening.ts,"+FILE
                result = submit("open_pair", "/pick "+spec, "lastVisible", "Opening lines 1–100",
                                "first comment", "later comment", "Opening lines 1–3", "read only")
                require(result.count(b"whole file pinned") == 2 and
                        result.index(b"lastVisible") < result.index(b"first comment") and
                        b"private edits allowed" not in result, "Opening changed order, grants or file identities")
                submit("open_show", "/show", "Require", "Focus", spec, forbidden="read tree")
                # Line 101 is outside the preview. Both whole-file identities still matter.
                stamp = opening.stat().st_mtime_ns
                opening.write_bytes(opening_body.replace(PRIVATE.encode(), b"X" * len(PRIVATE)))
                os.utime(opening, ns=(stamp, stamp))
                submit("open_stale", "/ask Where is the label?", "Stale evidence")
                require(len(requests.read_text().splitlines()) == 1, "Unseen change reached the model")
                opening.write_bytes(opening_body)
                submit("open_reset", "/clear", "selection cleared")
                submit("max_context", "/context src", "read tree")
                eight = ",".join(f"src/padding{i}.ts:2" for i in range(8))
                result = submit("max_pick", "/pick "+eight, "read only", "filler")
                require(result.count(b"whole file pinned") == 8, "Missing an exact file pin")
                submit("max_reset", "/clear", "selection cleared")
                submit("multi_scope", "/scope src", "edit tree")
                submit("multi_rule", "/contract ../group.json", "No check has run")
                if matches:
                    submit("joint", '/find-all ["const fallback","Grey","testCase","export const title"]',
                           "2 matches", "1 matches", "src/widget.ts:3")
                result = submit("multi_pick", "/pick matches" if matches else "/pick "+SPEC, "private edits allowed", "read only", "testCase", "fallback")
                require(HIDDEN_LINE.encode() not in result, "Unselected caller line in preview")
                submit("multi_show", "/show", "Require", CALLER, FILE, TEST, forbidden="edit tree")
                submit("multi_protected", "/file "+TEST, "read-only")
                stamp = caller.stat().st_mtime_ns
                caller.write_bytes(body[:-2]+b"X\n")
                os.utime(caller, ns=(stamp, stamp))
                submit("multi_stale", "/fix Change both labels", "Stale evidence")
                require(len(requests.read_text().splitlines()) == 1, "Changed peer file reached the model")
                caller.write_bytes(body)
                submit("multi_new", "/fix Change both labels", "Verified for this contract","checkout untouched")
                submit("multi_done", "/clear", "selection cleared")
            submit("scope", "/scope src", "edit tree")
            submit("protected", "/pick src/price.test.ts:1", "read only", "testCase")
            submit("reset", "/clear", "selection cleared")
            submit("editable", "/scope src", "edit tree")
            submit("checks", "/contract ../rule.json", "No check has run")
            submit("focus", "/focus-query Grey", "search")
            submit("conflict", "/pick src/label.ts", "Clear /focus")
            submit("unfocus", "/focus-query", "edit tree")
            submit("edit_pick", "/pick src/label.ts:2", "private edits allowed", "Grey")
            submit("preserved", "/checks", "rule.json")
            if witness:
                submit("missing_answer", "/fix Change Grey to Gray", "example 2 (new)", "/witness")
                submit("no_preview", "/expect 1", "Use /witness")
                submit("witness", "/witness", "literal count", "Gray", "Before", "/expect JSON")
                submit("invalid_json", "/expect {", "unambiguous JSON")
                submit("answered", "/expect 1", "one submission")
                submit("pending", "/checks", "answer selected")
                submit("drop", "/expect clear", "cleared")
                submit("preview_again", "/witness", "literal count")
                submit("pre_forget", "/expect 1", "one submission")
                submit("forget_answer", "/forget", "history cleared")
                submit("forget_review", "/expect 1", "Use /witness")
                submit("before_change", "/witness", "example 2 (new)")
                submit("bind", "/expect 1", "one submission")
                rule.write_bytes(contract+b"\n")
                submit("changed_contract", "/fix Change Grey to Gray", "Stale evidence", "reviewed contract changed")
                rule.write_bytes(contract)
                submit("consumed", "/fix Change Grey to Gray", "example 2 (new)", "/witness")
                require(len(requests.read_text().splitlines()) == 1+int(group), "Blocked repairs reached the peer")
                submit("fresh", "/witness", "example 2 (new)")
                submit("again", "/expect 1", "one submission")
            submit("repair", "/fix Change Grey to Gray", "Matched", "Verified for this contract",
                   "checkout untouched", *(["operator answer for example 2"] if witness else []))
            submit("private", "/fork", "Selected")
            submit("no_switch", "/pick src/label.ts", "Select /base")
            submit("recheck", '/find-all ["Grey","Gray"]', "Grey · 0 matches", "Gray · 1 matches")
            os.write(fd,b"/exit\r")
    finally:
        peer.terminate()
        peer.wait(timeout=5)
    calls = list(map(json.loads,requests.read_text().splitlines()))
    require([a["mode"] for a in calls] == ["ask"]+["fix"]*(1+int(group)), "Incorrect dispatch count")
    summaries = []
    for path in sorted(state.glob("*.nymcode")):
        result = subprocess.run([binary,"--state",state,"--json","explain",path.stem],
                                cwd=project,env=env,capture_output=True,check=True,timeout=6)
        r = json.loads(result.stdout.splitlines()[-1])["receipt"]
        multiple = len(r["matched_scans"]) > 1
        wanted = GROUP if multiple else [FILE]
        require(r["usage"]["local_requests"] == 1 and
                [(p["directory"],p["path"]) for p in r["matched_scans"]] == [(False,p) for p in wanted],
                "Missing reviewed file identity")
        if witness and not multiple:
            require(r.get("answered_case") == (2 if r["status"] == "verified" else None),
                    "Wrong witness origin")
        summaries.append(dict(status=r["status"], checks=r["usage"]["checks"], files=wanted,
                              answered_case=r.get("answered_case")))
    require(sum(s["files"] == GROUP for s in summaries) == int(group), "Multi-file receipt missing")
    require(rule.read_bytes() == contract, "Contract was rewritten")
    require(sorted((s["status"],s["checks"]) for s in summaries) == [("answered",0)]+[("verified",2)]*(1+int(group))
            and before == {p:sha(p) for p in folder.iterdir()}, "Unexpected outcome or changed checkout")
    return dict(binary=sha(binary), fixture="synthetic local peer", inference=False, file_count=len(before),
                bytes=sum(p.stat().st_size for p in before), prompts=calls,
                receipts=summaries, checks=names, unchanged=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--serve"]:
        fixture(Path(sys.argv[2]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("binary",type=Path)
        parser.add_argument("--out",type=Path)
        parser.add_argument("--witness",action="store_true",help="Fill one expectation interactively")
        parser.add_argument("--group",action="store_true",help="Pin and repair a mixed three-file selection")
        parser.add_argument("--matches",action="store_true",help="Choose exact lines from a live search")
        args = parser.parse_args()
        with tempfile.TemporaryDirectory(prefix="nymcode-pick-") as temp:
            report = test(args.binary.resolve(strict=True), Path(temp), args.witness, args.group, args.matches)
        if args.out:
            with args.out.open("x") as file:
                print(json.dumps(report,indent=2), file=file)
        print(f"Checked {len(report['checks'])} terminal operations and {len(report['prompts'])} local prompts")
