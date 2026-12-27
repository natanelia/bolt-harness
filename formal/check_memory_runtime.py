#!/usr/bin/env python3
"""Check follow-up payloads on the local fixture wire with a real Linux PTY."""
import argparse
import hashlib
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
from check_conversation import authorize, records, require, terminal

SAVE = "Update all four settings."
LIVE = "Inspect the value in the sibling folder."
READ = "Where was that second setting?"
PARTIAL = "Which changes remain current?"
OTHER = "Read the first setting again."
LOOK = "Explain the current setting."
RENAME = "What is still in scope?"
FRESH = "What is here now?"
NO_READ = "Try to cite an old handle."
MAX = "Report a boundary answer."
LARGE = "Report a longer answer."
MULTI = "Review all four files."
DETAIL = "Which of those came first?"
ANSWER = "The setting is here."
BEFORE = {"alpha.py": "flag = 1\n",
          "bravo.py": "keep = 0\nflag = 2\n",
          "charlie.py": "one = 1\ntwo = 2\ntail = 3\n",
          "delta.py": "flag = 4\n"}
AFTER = {"alpha.py": "flag = 9\n",
         "bravo.py": "keep = 0\nflag = 3\n",
         "charlie.py": "one = 1\ntwo = 2\n",
         "delta.py": "flag = 8\n"}
POINTS = [dict(path=name, line=line) for name, line in zip(BEFORE, (1, 2, 2))]
CITATIONS = ["renamed.py", "delta.py", "bravo.py", "charlie.py"]
LIMIT = "word " * 153 + "end"  # 768 bytes, inclusive


def fixture(directory):
    sys.path.insert(0, str(ROOT / "integrations/local"))
    import peer

    class Probe(peer.PrefixSession):
        def __init__(self):
            self.key = self.expiry = None

        def clear(self):
            self.key = None

        def retain(self):
            pass

        def remaining(self):
            return None

        def infer(self, request, checkpoint, pid, profile, key):
            prefix, raw = request["prompt"].removesuffix("\n").rsplit("\n", 1)
            ctx = peer.strict_object(raw)
            recent, goal = ctx["recent"], ctx["goal"]
            if goal == NO_READ:
                # No task-local span exists, even though the previous turn
                # happened to issue s1 for the same file and line.
                action = dict(op="finish", answer="This must fail.", refs=["s1"])
            elif goal == SAVE:
                if not recent:
                    action = dict(op="inspect", ranges=[
                        dict(path=name, start=1, end=len(text.splitlines()))
                        for name, text in BEFORE.items()])
                elif recent[-1]["op"] == "inspect":
                    ranges = recent[-1]["result"]["ranges"]
                    require({row["path"]: row["text"] for row in ranges} == BEFORE, "Wrong preimage")
                    action = dict(op="change", base=ctx["base"], edits=[
                        dict(span=item["span"], old=item["text"], new=AFTER[item["path"]])
                        for item in ranges])
                else:
                    require(recent[-1]["op"] == "change", "Unexpected edit response")
                    action = dict(op="finish", answer="Updated the settings.", refs=[])
            elif goal == MULTI:
                if not recent:
                    action = dict(op="inspect", ranges=[
                        dict(path=name, start=1, end=1) for name in sorted(CITATIONS)])
                else:
                    require(len(recent) == 1, "Expected one grouped inspection")
                    handles = {r["path"]: r["span"] for r in recent[0]["result"]["ranges"]}
                    action = dict(op="finish", answer=ANSWER, refs=[handles[p] for p in CITATIONS])
            elif not recent:
                path, line = "charlie.py", 2
                if goal == LIVE:
                    path, line = str(directory.parent / "outside" / "owner.py"), 1
                elif goal == READ:
                    path = "bravo.py"
                elif goal in (OTHER, LOOK):
                    path, line = "alpha.py", 1
                action = dict(op="inspect", path=path, start=line, end=line, query="")
            else:
                require(len(recent) == 1 and recent[0]["op"] == "inspect", "Missing fresh inspection")
                answer = {LIVE: "Sibling answer.", MAX: LIMIT, LARGE: LIMIT + "."}.get(goal, ANSWER)
                action = dict(op="finish", answer=answer, refs=[recent[0]["result"]["span"]])

            # Keep only synthetic prior messages, rights, action names and
            # digests of the local namespace and static prompt components.
            namespace = request["cache_scope"]
            require(namespace not in request["prompt"], "Namespace was inserted into a prompt")
            static = json.dumps([prefix, request["response_schema"]])
            row = dict(key=hashlib.sha256(namespace.encode()).hexdigest(),
                       prefix=hashlib.sha256(static.encode()).hexdigest(),
                       previous=ctx.get("conversation", {}).get("previous", []),
                       rights=ctx["permissions"], operation=action["op"])
            with (directory / "records").open("a", encoding="utf-8") as stream:
                print(json.dumps(row), file=stream)
            # No token cache claim. Only namespace continuity is observed.
            return dict(input_tokens=100, output_tokens=4, action=action)

    peer.serve(directory, 128, peer.FIXTURE, Probe(), bytes.fromhex(os.environ["BOLT_LOCAL_SECRET"]))


def turn(goal, point=None, reply=None):
    result = dict(request=goal, outcome="answered")
    if point is not None:
        result["previous_locations"] = [POINTS[point]]
    if reply is not None:
        result["reply"] = reply
    return result


def saved(points):
    result = dict(request=SAVE, outcome="saved without checks")
    if points:
        result["saved_locations"] = points
    return result


def verify(binary, root, env):
    project = root / "project"
    observed = set()
    prompts = 0

    def ask(chat, goal, prior, access="r", new=False):
        nonlocal prompts
        prompts += 1
        before = records(root)
        body = {LIVE: "Sibling answer.", NO_READ: "Cite an exact inspected span"}
        # Clear a draft before sending. A failed request remains editable.
        chat.prompt(b"\x15" + goal.encode() + b"\r", None, body.get(goal))
        rows = records(root)[len(before):]
        expect = ["inspect", "finish"]
        if goal == SAVE:
            expect = ["inspect", "change", "finish"]
        if goal == NO_READ:
            expect = ["finish"]
        require([row["operation"] for row in rows] == expect, f"Wrong action sequence for {goal}")
        rights = dict(live=access == "f", project_edits=access == "y", host_commands=access == "f")
        require(all(row["rights"] == rights for row in rows), "A hint changed the current permissions")
        require(all(row["previous"] == prior for row in rows), f"Unexpected prior payload for {goal}")
        key = rows[0]["key"]
        require(all(row["key"] == key for row in rows), "Namespace drift during a turn")
        require(key not in observed if new else key == before[-1]["key"], "Wrong namespace transition")
        observed.add(key)

    def permit(chat, key):
        before = len(records(root))
        authorize(chat, key)
        require(len(records(root)) == before, "A permission change dispatched a request")

    with terminal(binary, root, env) as chat:
        permit(chat, "y")
        ask(chat, SAVE, [], "y", new=True)
        require({p.name: p.read_text() for p in project.glob("*.py")} == AFTER, "Incomplete save")
        permit(chat, "f")
        ask(chat, LIVE, [saved([])], "f")
        permit(chat, "r")
        ask(chat, READ, [saved(POINTS)])
        permit(chat, "r")  # fresh generation, same rights and same terminal
        ask(chat, READ, [saved(POINTS)])  # omit only the repeated last answer

        # A same-length replacement with the original mtime and a mode-only
        # change invalidate their locations separately. The third is fresh.
        path = project / "alpha.py"
        prior = path.stat()
        path.write_text("flag = 7\n")
        os.utime(path, ns=(prior.st_atime_ns, prior.st_mtime_ns))
        other = project / "bravo.py"
        require(other.stat().st_mode & 0o777 == 0o644, "Unexpected installed mode")
        other.chmod(0o600)
        ask(chat, PARTIAL, [saved(POINTS[2:]), turn(READ)])

        # A fourth, unrelated file affects answer prose but cannot invalidate
        # the current location in the third file.
        (project / "delta.py").write_text("flag = 0\n")
        ask(chat, OTHER, [turn(READ), turn(PARTIAL, 2)])
        ask(chat, LOOK, [turn(PARTIAL, 2), turn(OTHER, 0, ANSWER)])
        path.rename(project / "renamed.py")
        ask(chat, RENAME, [turn(OTHER), turn(LOOK)])
        ask(chat, NO_READ, [turn(LOOK), turn(RENAME, 2, ANSWER)])
        ask(chat, MAX, [turn(LOOK), turn(RENAME, 2, ANSWER)])
        ask(chat, LARGE, [turn(RENAME, 2, ANSWER), turn(MAX, 2, LIMIT)])
        ask(chat, FRESH, [turn(MAX, 2, LIMIT), turn(LARGE, 2)])
        ask(chat, MULTI, [turn(LARGE, 2), turn(FRESH, 2, ANSWER)])
        # Order is the submitted references, independent of the directory
        # order and of the order the spans were read in.
        group = turn(MULTI, reply=ANSWER)
        group["previous_locations"] = [dict(path=p, line=1) for p in CITATIONS[:3]]
        ask(chat, DETAIL, [turn(FRESH, 2, ANSWER), group])

        with terminal(binary, root, env) as peer:
            permit(peer, "r")  # same rights from a different process
        ask(chat, READ, [], new=True)
        chat.prompt("/forget", None)
        ask(chat, FRESH, [], new=True)
        chat.prompt("/untrust", None)
        permit(chat, "r")
        ask(chat, READ, [], new=True)
    with terminal(binary, root, env) as reopened:
        ask(reopened, FRESH, [], new=True)

    rows = records(root)
    # Three decisions for SAVE and one for NO_READ balance to two per prompt.
    require(len(rows) == 2 * prompts, "Unexpected background or command dispatch")
    require(len({row["prefix"] for row in rows}) == 1, "Instructions or schema changed")
    return dict(prompts=prompts, decisions=len(rows), namespaces=len(observed),
                static_prefixes=1, hit_rate=None, transport="synthetic local Unix socket")


def run(binary, scratch):
    with tempfile.TemporaryDirectory(prefix="memory-", dir=scratch) as temp:
        root = Path(temp).resolve()
        env = dict(PATH=os.defpath, HOME=str(root), BOLT_LOCAL_SECRET=secrets.token_hex(32),
                   LANG="C.UTF-8", TERM="xterm-256color")
        (root / "project").mkdir()
        for name, text in BEFORE.items():
            path = root / "project" / name
            path.write_text(text)
            path.chmod(0o644)
        (root / "outside").mkdir()
        (root / "outside" / "owner.py").write_text("value = 49\n")
        with subprocess.Popen([sys.executable, "-ISB", HERE, "--fixture", root / "model"],
                              cwd=root, env=env, stdout=subprocess.PIPE) as proc:
            try:
                require(select.select([proc.stdout], [], [], 6)[0] and
                        proc.stdout.readline().strip() == os.fsencode(root / "model/profile.json"),
                        "Local fixture failed to start")
                return verify(binary, root, env)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--fixture"]:
        fixture(Path(sys.argv[2]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("binary", type=Path)
        parser.add_argument("--scratch", required=True, type=Path)
        args = parser.parse_args()
        if not sys.platform.startswith("linux"):
            parser.error("Requires Linux, an interactive terminal and Unix socket support.")
        print(json.dumps(run(args.binary.resolve(strict=True), args.scratch.resolve(strict=True))))
