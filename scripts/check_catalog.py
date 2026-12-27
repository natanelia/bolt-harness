#!/usr/bin/env python3
"""Exercise model-visible pages and off-page search on a generated project.

Runs the real terminal, authenticated offline peer, sealing, citation and
historical review paths. File and token counts from this fake peer are not an
inference measurement.
"""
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
from check_chat import PLAIN, receive, terminal
from check_chat_export import type_code
from compare import require, sha, tree

HIDDEN = "z/archive.py"
MARK = "DispatchTarget"
ANSWER = "The target is in the archive."
BODY = f"class {MARK}: pass\n"


def member(i):
    return f"m/{i//128:03}/topic_{i:06}.py"


def worker(root, count):
    sys.path.insert(0, str(HERE.parents[1] / "integrations/local"))
    import peer
    nth = 0
    expected = sorted(member(i) for i in range(count-1))

    def inspect(request, checkpoint):
        nonlocal nth
        prompt = request["prompt"]
        state = json.loads(prompt.removesuffix("\n").rsplit("\n", 1)[-1])
        index = state["catalog"]
        require(index["total"] == count and index["partial"] and index["listed"] == 24,
                "Model did not receive bounded path coverage")
        require(HIDDEN not in str(state["files"]) and state["omissions"] > 0,
                "Missing negative control")
        require("NeverShared" not in prompt and ".env" not in prompt
                and "path_contains" in str(request["response_schema"]), "Scope or tool inventory drift")
        recent = state["recent"]
        observed = recent[-1]["result"] if recent else {}
        if nth == 0:
            action = dict(op="discover", name="workspace")
        elif nth == 1:
            require(observed["offset"] == 0 and observed["next"] == 24
                    and observed["matches"] == count, "Workspace discovery lost pagination")
            action = dict(op="inspect", path_contains="topic_", offset=0)
        elif nth in (2, 3):
            offset = (nth-2)*24
            require(observed["matches"] == count-1 and observed["offset"] == offset
                    and observed["next"] == offset+24
                    and [row["path"] for row in observed["paths"]] == expected[offset:offset+24]
                    and all(not row["editable"] for row in observed["paths"]),
                    "Page order, access, extent or coverage changed")
            if nth == 2:
                action = dict(op="inspect", path_contains="topic_", offset=observed["next"])
            else:
                action = dict(op="inspect", path_contains="TOPIC_", offset=0)
        elif nth == 4:
            require(observed["matches"] == 0 and observed["next"] is None and not observed["paths"],
                    "Filter lost exact case")
            action = dict(op="inspect", path="", query=MARK, start=0, end=0)
        else:
            require(nth == 5 and observed["matches"] == 1 and not observed["truncated"]
                    and observed["citation"]["path"] == HIDDEN and observed["citation"]["text"] == BODY,
                    "A path outside the first page was lost")
            action = dict(op="finish", answer=ANSWER, refs=[observed["citation"]["span"]])
        with (root / "sizes").open("a") as f:
            print(len(prompt.encode()), file=f)
        nth += 1
        return dict(input_tokens=0, output_tokens=0, action=action)

    peer.decide_fixture = inspect
    sys.argv[1:] = [str(root), "--memory-mib", "128", "--fixture"]
    peer.main()


def exercise(binary, root, count):
    work, model = root / "project", root / "model"
    profile = model / "profile.json"
    work.mkdir()
    (work / ".env").write_text("NeverShared\n")
    for i in range(count-1):
        path = work / member(i)
        if i % 128 == 0:
            path.parent.mkdir(parents=True)
        path.write_text(f"num = {i}\n")
    (work / "z").mkdir()
    (work / HIDDEN).write_text(BODY)
    original = tree(work)
    env = dict(BOLT_LOCAL_SECRET=secrets.token_hex(32))
    with subprocess.Popen([sys.executable, "-ISB", HERE, "--worker", model, str(count)],
                          cwd=root, stdout=subprocess.PIPE, env=env) as peer:
        try:
            require(select.select([peer.stdout], [], [], 8)[0]
                    and peer.stdout.readline().strip() == os.fsencode(profile), "Peer failed")
            state = root / "state"
            opts = ["chat", "--print", "--provider", "local", "--local-profile", profile,
                    "--state", state, "--help-level", "minimal"]
            with terminal(binary, root, opts, **env) as (proc, fd, _):
                receive(fd, PLAIN)
                os.write(fd, b"Where do we define the dispatch target?\r")
                receive(fd, b"then Enter")
                type_code(proc, fd, b"r")
                out = receive(fd, PLAIN, 80)
                require(ANSWER.encode() in out and HIDDEN.encode() in out,
                        f"Off-page reference failed {out[-500:]!r}")
                os.write(fd, b"/exit\r")
            journal, = state.glob("*.bolt")
            check = subprocess.run([binary, "--json", "--state", state, "review", journal.stem],
                                   env=env, cwd=work, capture_output=True, timeout=45)
            require(check.returncode == 0, f"Failed review {check.returncode}")
            lines = check.stdout.splitlines()
            events = list(map(json.loads, lines))
            require([e["seq"] for e in events] == list(range(1, len(events)+1))
                    and all(len(line) <= 95 * 1024 for line in lines)
                    and sum(e["event"] == "terminal" for e in events) == 1
                    and events[-1]["event"] == "terminal", "Invalid event sequence or budget")
            receipt = events[-1]["receipt"]
            pages = [e for e in events if e["event"] == "scope_page"]
            scope = receipt["scope"]
            if scope is None:
                require(receipt["scope_pages"] == dict(count=count, pages=len(pages)), "Missing pages")
                scope = []
                for page in pages:
                    require(page["offset"] == len(scope) and 0<len(page["paths"])<=64 and page["count"]==count
                            and page["task"] == receipt["task"] and page["base"] == receipt["base"],
                            "Scope continuity, revision or task mismatch")
                    scope.extend(page["paths"])
            else:
                require(not pages, "Unexpected duplicate scope")
            require([p["path"] for p in scope] == [member(i) for i in range(count-1)] + [HIDDEN]
                    and all(not p["editable"] for p in scope), "Incorrect full path set or changed permissions")
            refs = receipt["references"]
            require(receipt["status"] == "answered" and len(scope) == count
                    and len(refs) == 1 and refs[0]["path"] == HIDDEN and refs[0]["line"] == 1
                    and receipt["usage"]["local_requests"] == 6 and tree(work) == original,
                    "Incomplete scope, extra decision, broken citation or changed files")
            sizes = list(map(int, (model / "sizes").read_text().splitlines()))
            require(len(sizes) == 6 and sizes[0] < 5500 and max(sizes) < 15000, "Prompt budget exceeded")
            return dict(binary=sha(binary), script=sha(HERE), files=count, prompts_bytes=sizes,
                        journal_bytes=journal.stat().st_size, pages=len(pages), original_preserved=True,
                        scope="offline authenticated fixture, raw UTF-8 prompt, excludes tool schema")
        finally:
            peer.terminate()
            peer.wait(timeout=5)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(Path(sys.argv[2]), int(sys.argv[3]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("binary", type=Path)
        parser.add_argument("--files", type=int, default=1024)
        args = parser.parse_args()
        require(50 <= args.files <= 8192, "Use 50 to 8192 files")
        with tempfile.TemporaryDirectory(prefix="page-") as tmp:
            print(json.dumps(exercise(args.binary.resolve(strict=True), Path(tmp), args.files)))
