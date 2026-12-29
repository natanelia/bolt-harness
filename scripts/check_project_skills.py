#!/usr/bin/env python3
"""Exercise progressive skill loading, program limits and grants in a real NymCode terminal on Linux."""
import argparse
import json
import os
from pathlib import Path
import secrets
import select
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
from check_chat_addons import PACK, snapshot
from check_chat_export import type_code
from check_conversation import terminal, authorize
from compare import require

SOURCE = "def subtotal(): return 827\n"
PRICE = "The subtotal is 827."
ACTIVE = "Confirm the amount from a fresh definition."
INACTIVE = "This guide is for a different operation."
GOAL = "Explain the subtotal"
NAMED = "Use $amount to explain the subtotal"
PROGRAM = ('const page = await tools.workspace({offset:24,path_contains:"mod"}); '
           'const hit = await tools.extension({name:"source.definition",input:{query:"def subtotal("}}); '
           'return {page:page,hit:hit};')


def fixture(home):
    sys.path.insert(0, str(HERE.parents[1] / "integrations/local"))
    import peer
    folder = home / "model"

    def decide(request, checkpoint):
        prompt = request["prompt"]
        ctx = peer.strict_object(prompt.rstrip("\n").rsplit("\n", 1)[-1])
        recent = ctx["recent"]
        goal = ctx["goal"]
        require(INACTIVE not in prompt, "Unrequested advice leaked")
        branches = request["response_schema"]["properties"]["action"]["anyOf"]
        allowed, = [a["properties"]["name"]["enum"] for a in branches
                    if a["properties"]["op"]["enum"] == ["discover"]]
        if ctx["permissions"]["live"]:
            require("skills" not in ctx and "addons" not in ctx and "skill-1" not in allowed,
                    "A sealed project tool followed the agent into live host access")
            answer = peer.decide_fixture(request, checkpoint)
        else:
            skills = ctx["skills"]["documents"]
            require([d["discover"] for d in skills] == ["skill-1","skill-2"]
                    and [d["name"] for d in skills] == ["amount","unused"]
                    and allowed[-3:] == ["skill-1", "skill-2", "addons"]
                    and "mcp" not in ctx["addons"] and "code" in ctx["addons"]
                    and "extension" in ctx["addons"], "Unbound schema or missing add-ons")
            named = goal == NAMED
            require(("body" in skills[0])==named and "body" not in skills[1],
                    "Wrong advice disclosure")
            if named:
                require(ACTIVE in skills[0]["body"], "Explicit skill missing")
            if goal == "Revise the selected skill":
                path = home/"amount/SKILL.md"
                path.write_text(path.read_text() + "\nEdited by user\n")
            if not named and not recent:
                require(ACTIVE not in prompt and len(prompt.encode()) < 7200,
                        "Eager disclosure of skill text")
                action = dict(op="discover", name="skill-1")
            elif len(recent) == int(not named):
                if not named:
                    value = recent[0]["result"]
                    require(value["advisory"] and ACTIVE in value["body"] and value["name"]=="amount",
                            "Missing approved body")
                action = dict(op="run", name="code", input=PROGRAM)
            else:
                value = recent[-1]["result"]
                require(value["advisory"] and value["tool"] == "code" and value["calls"] == 4,
                        "Tool dispatch changed")
                page = value["value"]["page"]
                hit = value["value"]["hit"]
                require(page["offset"]==24 and page["matches"]==110 and page["partial"]
                        and page["next"]==48 and len(page["paths"])==24
                        and page["paths"][0]["path"]=="mod024.py" and hit["text"]==SOURCE,
                        "Incorrect project page or lost search hit")
                action = dict(op="finish", answer=PRICE, refs=[hit["span"]])
            answer = dict(input_tokens=0, output_tokens=0, action=action)
        with (folder / "trace").open("a") as f:
            print(answer["action"]["op"], len(prompt.encode()), file=f)
        return answer

    peer.serve(folder, 128, peer.FIXTURE, decide, bytes.fromhex(os.environ["NYMCODE_LOCAL_SECRET"]))


def skill(home, name, marker):
    folder = home / name
    folder.mkdir()
    path = folder/"SKILL.md"
    path.write_text(f"---\nname: {name}\ndescription: Inspect {name}.\n---\n{marker}\n" + "Keep each note private.\n"*240)
    return path


def exercise(binary, home, env, docs):
    before = snapshot(home/"project")
    log = home/"model/trace"

    def calls():
        return [row.split()[0] for row in log.read_text().splitlines()] if log.exists() else []

    def select_tools(chat):
        for path in docs:
            chat.prompt(f"/skill {path}", None)
        chat.prompt(f"/extension {PACK}", None)
        chat.prompt("/code-mode on", None)

    with terminal(binary, home, env) as chat:
        authorize(chat, "r")
        select_tools(chat)
        prompt = chat.step((GOAL+"\r").encode(), b"then Enter")
        require(all(s in prompt for s in (b"Trust this project?", b"amount", b"unused", b"source", b"Code Mode"))
                and not calls(), "Project access silently inherited new tools")
        type_code(chat.child, chat.fd, b"r")
        chat.prompt(b"", None, PRICE)
        require(calls()==["discover","run","finish"], "Unexpected first task")
        chat.prompt(NAMED, None, PRICE)
        require(calls()[3:]==["run","finish"], "An explicitly named skill cost a decision")
        authorize(chat,"f")
        chat.prompt("Inspect this folder", None, "fixture inspected")
        require(calls()[5:]==["inspect","finish"], "Add-ons leaked into live tools")
        authorize(chat,"r")
        chat.prompt(GOAL, None, PRICE)
        require(calls()[7:]==["discover","run","finish"], "Project tools failed to return")
    with terminal(binary, home, env) as chat:
        select_tools(chat)
        chat.prompt(NAMED, None, PRICE)
        require(calls()[10:]==["run","finish"], "An exact re-selection lost its grant")
        chat.prompt("Revise the selected skill", None, "selected add-on changed")
        require(calls()[12:]==["discover"], "A tool changed while the provider was running")
        chat.prompt(b"\x15Explain the subtotal\r", None, "selected add-on changed")
        require(len(calls())==13, "Stale advice reached the peer")
        chat.prompt(b"\x15/addons clear\r", None)
        select_tools(chat)
        prompt = chat.step((GOAL+"\r").encode(), b"then Enter")
        require(b"Trust this project?" in prompt and len(calls())==13, "Changed bytes retained approval")
        type_code(chat.child, chat.fd, b"n")
        chat.prompt(b"", None)
    require(before == snapshot(home/"project"), "User files changed")
    for path in (home/"state").rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            require(all(s.encode() not in data for s in (ACTIVE, INACTIVE, PROGRAM, env["NYMCODE_LOCAL_SECRET"])),
                    "Private input retained")
    return dict(requests=len(calls()), skills="on demand", project_files=111, regrant=True, stale="blocked",
                calls=calls(), prompt_bytes=[int(r.split()[1]) for r in log.read_text().splitlines()])


def run(binary, home):
    env = dict(NYMCODE_LOCAL_SECRET=secrets.token_hex(32), PATH=os.defpath, HOME=str(home),
               TERM="xterm-256color", LANG="C.UTF-8")
    project = home/"project"
    project.mkdir()
    (project/"total.py").write_text(SOURCE)
    for n in range(110):
        (project/f"mod{n:03}.py").write_text(f"n = {n}\n")
    docs = [skill(home,"amount",ACTIVE), skill(home,"unused",INACTIVE)]
    with subprocess.Popen([sys.executable, "-ISB", HERE, "--fixture", home],
                          cwd=home, stdout=subprocess.PIPE, env=env) as peer:
        try:
            require(select.select([peer.stdout], [], [], 8)[0]
                    and peer.stdout.readline().strip() == os.fsencode(home/"model/profile.json"), "Peer failed")
            return exercise(binary, home, env, docs)
        finally:
            peer.terminate()
            peer.wait(timeout=5)


if __name__ == "__main__":
    if sys.argv[1:2]==["--fixture"]:
        fixture(Path(sys.argv[2]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("binary", type=Path)
        args = parser.parse_args()
        with tempfile.TemporaryDirectory(prefix="selection-") as tmp:
            print(json.dumps(run(args.binary.resolve(strict=True), Path(tmp))))
