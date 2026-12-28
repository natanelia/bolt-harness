#!/usr/bin/env python3
"""Exercise GuidedFinish edges in Linux PTYs with a scripted local connection."""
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
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from check_chat import PLAIN, receive, terminal
from check_chat_export import type_code
from check_chat_goal import BODY, SOURCE
from check_saved import outcome
from compare import require, sha

# Expected offers by model decision. The static schema alone cannot offer
# a pair. Two project files leave the first no-span turn without an example.
SUCCESS = {"claim", "second", "laterFinish", "boundary"}
CASES = {
    "claim": [True], "second": [False, True], "oldCue": [True, False],
    "laterFinish": [True, False], "noProgress": [True, False, False],
    "boundary": [True], "longLine": [False],
    "revoked": [True], "renewed": [True], "stale": [True], "null": [True], "overlap": [True],
    "same": [True], "long": [True], "largeEdit": [True], "newLF": [True],
}
HELD = {"revoked", "renewed", "stale"}
CLAIM = "All required tests passed."
FIX = "Changed one label."


def preimage(case):
    if case == "overlap":
        return BODY.replace(b"Grey", "äää".encode())
    if case in ("boundary", "longLine"):
        padding = 1024 + int(case == "longLine") - len(BODY.splitlines(keepends=True)[0])
        return b" "*padding + BODY
    return BODY


def replacement(case):
    return {"boundary": "ä"*512, "largeEdit": "ä"*512 + "x", "newLF": "Gray\n",
            "same": "Grey"}.get(case, "Gray")


def fixture(directory):
    sys.path.insert(0, str(ROOT / "integrations/local"))
    import peer

    turns = {}

    def decide(request, _checkpoint):
        ctx = peer.strict_object(request["prompt"].removesuffix("\n").rsplit("\n", 1)[-1])
        case = ctx["goal"].split()[1]
        turns[case] = i = turns.get(case, 0) + 1
        offered = "finish on success" in ctx.get("response", "")
        if i == 1 and case in ("second", "oldCue"):
            action = dict(op="inspect", path=SOURCE, start=1, end=1, query="")
        elif case == "laterFinish" and i == 2:
            action = dict(op="finish", answer=FIX, refs=[])
        else:
            old = "ää" if case == "overlap" else "Grey"
            report = {"claim": CLAIM, "null": None, "long": "é"*256 + "x",
                      "boundary": "é"*256}.get(case, FIX)
            edit = dict(span="s1", old=old, new=replacement(case))
            action = dict(op="change", base=ctx["base"], edits=[edit])
            # The no-progress case makes one valid private edit. Two
            # unoffered combinations then exhaust the intervention budget.
            if case not in ("laterFinish", "noProgress") or i > 1:
                action["finish"] = report
        with (directory / "observed").open("a", encoding="utf-8") as stream:
            print(json.dumps([case, offered, action["op"]]), file=stream)
        if case in HELD:
            # Do not race a timer. The terminal driver has to confirm the
            # competing edit or revocation before the response is sent.
            print(case, flush=True)
            require(select.select([sys.stdin], [], [], 10)[0] and sys.stdin.readline() == "go\n",
                    "Missing competing operation")
        return dict(input_tokens=30, output_tokens=10, action=action)

    peer.serve(directory, 128, peer.FIXTURE, decide, bytes.fromhex(os.environ["BOLT_LOCAL_SECRET"]))


def sync(proc, expected):
    require(select.select([proc.stdout], [], [], 8)[0] and proc.stdout.readline().strip() == expected,
            "Local peer did not reach the requested barrier")


def exercise(case, binary, home, key, peer):
    project = home / "project"
    state = home / "tasks"
    path = project / SOURCE
    path.parent.mkdir(parents=True)
    original = preimage(case)
    path.write_bytes(original)
    other = project / "keep.ts"
    other.write_bytes(b"export const keep = 42;\n")
    protected = (sha(other), other.stat().st_ino)
    initial_id = path.stat().st_ino
    model = home.parent / "model"
    opts = ["chat", "--print", "--state", state, "--provider", "local",
            "--local-profile", model / "profile.json", "--max-decisions", str(len(CASES[case])),
            "--help-level", "guided"]
    expected = original
    if case in SUCCESS:
        expected = original.replace(b"Grey", replacement(case).encode())
    with terminal(binary, home, opts, BOLT_LOCAL_SECRET=key) as (child, fd, _):
        receive(fd, PLAIN)
        focus = "" if case == "second" else f" @{SOURCE}:1"
        os.write(fd, f"Replace {case} label{focus}\r".encode())
        receive(fd, b"then Enter")
        type_code(child, fd, b"y")
        if case in HELD:
            sync(peer, case.encode())
            if case == "stale":
                prior = path.stat()
                expected = original.replace(b"Grey", b"Blue")
                path.write_bytes(expected)
                os.utime(path, ns=(prior.st_atime_ns, prior.st_mtime_ns))
            else:
                with terminal(binary, home, opts, BOLT_LOCAL_SECRET=key) as (other_child, second, _):
                    receive(second, PLAIN)
                    if case == "renewed":
                        os.write(second, b"/permissions\r")
                        receive(second, b"then Enter")
                        type_code(other_child, second, b"y")
                        receive(second, PLAIN)
                    else:
                        os.write(second, b"/untrust\r")
                        require(b"Project trust removed" in receive(second, PLAIN), "Revocation failed")
                    os.write(second, b"/exit\r")
            peer.stdin.write(b"go\n")
            peer.stdin.flush()
        response = outcome(child, fd, 20)
        os.write(fd, b"\x15/exit\r")
    records = [json.loads(line) for line in (model / "observed").read_text().splitlines()]
    events = [row[1:] for row in records if row[0] == case]
    actions = {"second": ["inspect", "change"], "oldCue": ["inspect", "change"],
               "laterFinish": ["change", "finish"], "noProgress": ["change"]*3}.get(case, ["change"])
    require(events == [list(x) for x in zip(CASES[case], actions, strict=True)],
            f"{case} had unexpected actions or guidance {events}")
    require((sha(other), other.stat().st_ino) == protected and path.read_bytes() == expected,
            f"{case} changed the wrong bytes")
    saved = case in SUCCESS
    require((b"Saved to project" in response) == saved and (initial_id != path.stat().st_ino) == saved,
            f"{case} has inconsistent save status")
    (journal,) = state.glob("*.bolt")
    explained = subprocess.run([binary, "--json", "--state", state, "explain", journal.stem],
                               cwd=project, env=dict(PATH="", HOME=str(home)),
                               capture_output=True, timeout=15)
    output = [json.loads(line) for line in explained.stdout.splitlines()]
    receipt = output[-1]["receipt"]
    usage = receipt["usage"]
    changed = saved or case == "noProgress"
    require(receipt["host_changes"] is saved and usage["checks"] == usage["guest_attempts"] == 0
            and usage["decisions"] == len(events) and usage["edits"] == int(changed)
            and receipt["status"] not in ("answered", "verified")
            and receipt["contract"] is None and not receipt["unresolved_effects"],
            f"Unexpected grade for {case}")
    require(bool(receipt["candidate"]) == changed and (receipt["patch_bytes"] > 0) == changed
            and receipt["candidate"] != receipt["base"], f"Unexpected private revision in {case}")
    timings = [event["data"]["operation"] for event in output if event.get("operation") == "timing"]
    require(timings.count("finish_change") == int(saved and case != "laterFinish")
            and timings.count("project_save") == int(saved), f"Unexpected timing in {case}")
    if saved:
        require(b"Unverified patch" in response and receipt["status"] == "partial"
                and (state / (journal.stem + "-original") / "0.before").read_bytes() == original,
                f"Expected an unverified saved change with original for {case}")
        answer = {"claim": CLAIM, "boundary": "é"*256}.get(case, FIX)
        require(receipt["answer"] == answer, f"Conclusion mismatch in {case}")
        if case == "claim" and CLAIM.encode() in response:
            require(response.index(b"Unverified patch") < response.index(CLAIM.encode()),
                    "Model prose appeared ahead of its grade")
    else:
        require(not receipt.get("answer"), f"Rejected response adopted a conclusion in {case}")
        require(not list(state.glob("*-original")), f"Invalid pair reached publication in {case}")
    if case == "noProgress":
        require(receipt["status"] == "partial" and len(receipt["reasons"]) == 1
                and b"Two decisions produced no new information" in response,
                "A private edit must survive intervention exhaustion without a save")
    if case in ("revoked", "renewed"):
        require(b"trust was revoked" in response, "Missing permission change")
    return len(events)


def verify(binary, scratch):
    with tempfile.TemporaryDirectory(prefix="pair-", dir=scratch) as temp:
        root = Path(temp).resolve()
        key = secrets.token_hex(32)
        with subprocess.Popen([sys.executable, "-ISB", HERE, "--fixture", root / "model"],
                              cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              env=dict(BOLT_LOCAL_SECRET=key)) as proc:
            try:
                sync(proc, os.fsencode(root / "model/profile.json"))
                count = sum(exercise(case, binary, root / case, key, proc) for case in CASES)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        return dict(binary=sha(binary), scripted=True, requests=count, tasks=len(CASES),
                    partial_saves=sorted(SUCCESS), private_only=["noProgress"],
                    no_candidate=sorted(set(CASES) - SUCCESS - {"noProgress"}))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--fixture"]:
        fixture(Path(sys.argv[2]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("binary", type=Path)
        parser.add_argument("--scratch", required=True, type=Path)
        args = parser.parse_args()
        if not sys.platform.startswith("linux"):
            parser.error("Linux with Unix sockets and PTYs required")
        print(json.dumps(verify(args.binary.resolve(strict=True), args.scratch.resolve(strict=True))))
