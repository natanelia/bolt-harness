#!/usr/bin/env python3
"""Check explicit revision-bound feedback in a Unix terminal, with synthetic task data."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from check_chat import PLAIN, PROMPT, receive, terminal
from check_chat_export import QUESTION, type_code
from compare import require, sha, terminal as events


def exercise(exe, root):
    project, state = root/"project", root/"state"
    project.mkdir()
    source = project/"view.ts"
    original = b"const color = 'Grey';\nconst keep = 3;\n"
    source.write_bytes(original)
    contract = root/"cases.json"
    contract.write_text(json.dumps(dict(kind="text", cases=[
        dict(name=name, literal=name, path="view.ts", before=a, after=b)
        for name, a, b in [("Grey", 1, 0), ("Gray", 0, 1), ("keep", 1, 1)]
    ])))
    expected = contract.read_bytes()
    cases = []
    challenges = set()
    saved = {}
    decisions = []

    def run(args, status="verified", action=None, cwd=project):
        data = (json.dumps(action)+"\n").encode() if action else b""
        proc = subprocess.run([exe, "--state", state, "--json", *args], cwd=cwd,
                              input=data, capture_output=True, timeout=10, env=dict(HOME=str(root),PATH=""))
        final = events(proc.stdout)[-1]
        require(final["status"] == status and final["exit"] == proc.returncode and not proc.stderr,
                (args[0], final.get("reason"), proc.returncode))
        return final["receipt"]

    def fix(color="Gray"):
        edit = dict(op="change",base="r0",edits=[dict(span="s1",old="Grey",new=color)])
        status = "verified" if color=="Gray" else "failed"
        r = run(["fix","Change the label","--provider","session","--contract",contract,
                 "--max-edits","1","--file","view.ts","--focus","view.ts"], status, edit)
        journal = state/(r["task"]+".nymcode")
        saved[journal] = sha(journal)
        return r

    def note(r):
        return state/(r["task"]+".review")

    def record(r, action, method="prompt_elapsed"):
        new = run(["explain",r["task"]],r["status"])
        feedback = new["review"]
        require(new["candidate"] == r["candidate"] and feedback == json.loads(note(r).read_bytes())
                and feedback["task"] == r["task"] and feedback["revision"] == r["candidate"]
                and feedback["time_source"] == method and feedback["review_ms"] > 0
                and feedback["action"] == action, "Incorrect stored decision")
        decisions.append(dict(action=action,method=method,verdict=new["status"],
                              prompt_ms=feedback["review_ms"] if method=="prompt_elapsed" else None))

    def trial(plain):
        task = fix()
        wrong = fix("Blue")
        command = ["chat","--state",state]
        marker = PLAIN if plain else PROMPT
        if plain:
            command.append("--print")
        with terminal(exe, root, command) as (proc,fd,_):
            receive(fd, marker)

            def send(s):
                os.write(fd,s.encode()+b"\r")

            def expect(needed):
                body = receive(fd, marker,10)
                require(needed in body, (needed,body[-430:]))
                return body

            def preview(r, label, current=False):
                send("/"+label + ("" if current else " "+r["task"]))
                body = receive(fd, QUESTION,10)
                token, = re.findall(rb"Type ([0-9a-f]{8}) and press Enter", body)
                require(token not in challenges and not note(r).exists() and
                        all(text.encode() in body for text in
                            [r["task"],r["candidate"],"Record "+label, "verdict unchanged", "Grey",
                             "Gray" if r["status"]=="verified" else "Blue"]), "Incomplete review or early write")
                challenges.add(token)
                # The receipt records milliseconds. Give the simulated reader a
                # measurable dwell even when the entire input fits in one tick.
                time.sleep(.005)
                return token

            send("/accept")
            expect(b"Select a full task ID")
            send("/review "+task["task"])
            expect(b"Verified for this contract")
            code = preview(task,"accept",current=True)
            os.write(fd, b"\x1b[200~"+code+b"\r/exit\r\x1b[201~\r")
            expect(b"Review cancelled")
            require(not note(task).exists(), "Pasted acceptance")
            cases.append("rejected_paste")
            preview(task,"reject")
            os.write(fd,b"\x03")
            expect(b"Review cancelled")
            require(not note(task).exists(), "Cancelled decision persisted")
            cases.append("cancelled")
            preview(task,"accept")
            type_code(proc,fd,code)
            expect(b"Review cancelled")
            require(not note(task).exists(), "Previous challenge accepted")
            cases.append("expired_code")
            for file, content, label in [(source, original, "source"),(contract, expected, "contract")]:
                code = preview(task,"accept")
                file.write_bytes(content+b"\n")
                type_code(proc,fd,code)
                expect(b"Stale evidence")
                require(not note(task).exists() and file.read_bytes()==content+b"\n", "Stale review accepted")
                file.write_bytes(content)
                cases.append(label+"_changed")
            code = preview(task,"accept")
            start = time.monotonic()
            type_code(proc,fd,code)
            screen = expect(b"Recorded accept")
            elapsed = time.monotonic()-start
            require(b"Verified for this contract" in screen and b"checkout untouched" in screen,
                    "Missing original verdict")
            record(task,"accept")
            require(decisions[-1]["prompt_ms"] <= elapsed*1000+500, "Review timer started too early")
            cases.append("confirmed")
            before = sha(note(task))
            send("/reject")
            expect(b"already has a review")
            require(before == sha(note(task)), "Review overwritten")
            cases.append("single_note")
            action = "reject" if plain else "revise"
            code = preview(wrong,action)
            type_code(proc,fd,code)
            expect(b"Recorded "+action.encode())
            record(wrong,action)
            send("/review")
            data = expect(b"at confirmation prompt")
            require(b"Required assertion failed" in data, "Review changed a failed verdict")
            cases.append("verdict_preserved")
            if plain:
                contested = fix()
                code = preview(contested,"accept")
                run(["review",contested["task"],"--record","revise","--revision",contested["candidate"],
                     "--review-ms","1220"])
                type_code(proc,fd,code)
                expect(b"already has a review")
                record(contested,"revise","reported")
                cases.append("competing_note")
                other = root/"second"
                other.mkdir()
                (other/"view.ts").write_bytes(original)
                foreign = run(["fix","Other project","--provider","session","--contract",contract,
                               "--file","view.ts","--focus","view.ts"],
                              action=dict(op="change",base="r0",edits=[dict(span="s1",old="Grey",new="Gray")]),
                              cwd=other)
                send("/accept "+foreign["task"])
                denied = expect(b"this project")
                require(b"Grey" not in denied and not note(foreign).exists(),"Wrong project was reviewed")
                cases.append("other_project")
            send("/exit")

    trial(True)
    trial(False)
    expires = fix()
    with terminal(exe,root,["chat","--print","--timeout","1","--state",state]) as (_,fd,_):
        receive(fd,PLAIN)
        os.write(fd, ("/accept "+expires["task"]+"\r").encode())
        receive(fd,QUESTION)
        require(b"Budget exhausted" in receive(fd,PLAIN) and not note(expires).exists(), "Expired review saved")
        cases.append("deadline")
        os.write(fd,b"/exit\r")
    require(all(sha(p)==v for p,v in saved.items()) and contract.read_bytes()==expected
            and list(project.iterdir())==[source] and source.read_bytes()==original, "Modified source or journal")
    require(len(list(state.glob("*.review")))==len(decisions), "Unexpected review artifact")
    return dict(binary=sha(exe), fixture="scripted local decisions, no human study", cases=cases,
                prompts=len(challenges)+1, reviews=decisions, checkout_unchanged=True, journals_unchanged=True)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--out",type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nymcode-review-") as tmp:
        report = exercise(args.binary.resolve(strict=True), Path(tmp))
    if args.out:
        with args.out.open("x") as target:
            print(json.dumps(report,indent=2), file=target)
    print(f"Checked {len(report['cases'])} review cases, {len(report['reviews'])} recorded decisions")
