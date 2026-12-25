#!/usr/bin/env python3
"""Select one source from an oversized tree in a real Bolt terminal and check actual model inputs."""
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


def fixture(directory):
    spec = importlib.util.spec_from_file_location("local_peer", PEER)
    peer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(peer)
    previous = peer.decide_fixture

    def inspect(request):
        prompt = request["prompt"]
        context = json.loads(prompt.strip().splitlines()[-1])
        files = [f["path"] for f in context["files"]]
        require(files == [FILE] and PRIVATE not in prompt and "padding0.ts" not in prompt,
                "Unexpected source reached the peer")
        focus = context["recent"][-1]["result"]
        require(focus["start"] == focus["end"] == 2 and "Grey" in focus["text"]
                and "first comment" not in prompt and "later comment" not in prompt,
                "Unexpected focus")
        with (directory.parent/"requests.jsonl").open("a") as log:
            print(json.dumps(dict(mode=context["mode"], files=files, start=focus["start"],
                                  end=focus["end"], bytes=len(prompt.encode()))), file=log)
        return previous(request)

    peer.decide_fixture = inspect
    sys.argv = [str(PEER), str(directory), "--memory-mib", "128", "--fixture"]
    peer.main()


def test(binary, root, witness=False):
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
    before = {p:sha(p) for p in folder.iterdir()}
    key = secrets.token_hex(32)
    env = dict(PATH=os.defpath, HOME=str(root), BOLT_LOCAL_SECRET=key)
    command = [sys.executable, "-EsB", Path(__file__).resolve(), "--serve", transport]
    peer = subprocess.Popen(command, cwd=root, env=env, stdout=subprocess.PIPE, text=True)
    names = []
    try:
        require(select.select([peer.stdout], [], [], 5)[0] and peer.stdout.readline().strip() == str(profile),
                "Offline fixture unavailable")
        args = ["chat","--print","--state",state,"--provider","local","--local-profile",profile]
        with terminal(binary, root, args, BOLT_LOCAL_SECRET=key) as (_, fd, _):
            receive(fd, PLAIN)

            def submit(name, command, *wanted, forbidden=PRIVATE):
                os.write(fd, command.encode()+b"\r")
                response = receive(fd, PLAIN, 15)
                require(key.encode() not in response, "Credential exposed")
                require(all(w.encode() in response for w in wanted) and forbidden.encode() not in response,
                        (name, response[-365:]))
                names.append(name)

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
            submit("read_pick", "/pick src/label.ts:2", "read only", "pinned", "Grey", forbidden="later comment")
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
                require(len(requests.read_text().splitlines()) == 1, "Blocked repairs reached the peer")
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
    require([a["mode"] for a in calls] == ["ask","fix"], "Incorrect dispatch count")
    summaries = []
    for path in sorted(state.glob("*.bolt")):
        result = subprocess.run([binary,"--state",state,"--json","explain",path.stem],
                                cwd=project,env=env,capture_output=True,check=True,timeout=6)
        r = json.loads(result.stdout.splitlines()[-1])["receipt"]
        require(r["usage"]["local_requests"] == 1 and
                [(p["directory"],p["path"]) for p in r["matched_scans"]] == [(False,FILE)],
                "Missing reviewed file identity")
        if witness:
            require(r.get("answered_case") == (2 if r["status"] == "verified" else None),
                    "Wrong witness origin")
        summaries.append(dict(status=r["status"], checks=r["usage"]["checks"]))
    require(rule.read_bytes() == contract, "Contract was rewritten")
    require(sorted((s["status"],s["checks"]) for s in summaries) == [("answered",0),("verified",2)]
            and before == {p:sha(p) for p in folder.iterdir()}, "Unexpected outcome or changed checkout")
    return dict(binary=sha(binary), fixture="synthetic local peer", inference=False, file_count=len(before),
                bytes=sum(p.stat().st_size for p in before), selected=len(original), prompts=calls,
                receipts=summaries, checks=names, unchanged=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--serve"]:
        fixture(Path(sys.argv[2]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("binary",type=Path)
        parser.add_argument("--out",type=Path)
        parser.add_argument("--witness",action="store_true",help="Fill one expectation interactively")
        args = parser.parse_args()
        with tempfile.TemporaryDirectory(prefix="bh-pick-") as temp:
            report = test(args.binary.resolve(strict=True), Path(temp), args.witness)
        if args.out:
            with args.out.open("x") as file:
                print(json.dumps(report,indent=2), file=file)
        print(f"Checked {len(report['checks'])} terminal operations and {len(report['prompts'])} local prompts")
