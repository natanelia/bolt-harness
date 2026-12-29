#!/usr/bin/env python3
"""Verify process launches and socket use on signed-out Linux command paths."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile

from compare import require, sha, terminal, tree


def idle(usage):
    # An empty receipt still describes the source and scope of counters.
    # Zero attempts are fully accounted for. Check the counters recursively.
    groups = {"transport": "request_bodies", "token_coverage": "attempts", "cache": "reporting_turns"}
    if not isinstance(usage, dict) or not {"api_key_calls", "chatgpt_requests", "billed_microusd",
                                           "codex_invocations", "decisions", "edits"} <= usage.keys():
        return False
    if not all(isinstance(usage.get(group), dict) and usage[group].get(count) == 0
               for group, count in groups.items()):
        return False
    metadata = {
        ("token_coverage", "complete"): True,
        ("token_coverage", "scope"): "reported turns only",
        ("token_coverage", "source"): "provider",
        ("transport", "scope"): "serialized bodies on measured attempts, excludes headers and framing",
    }

    def empty(path, value):
        if path in metadata:
            return type(value) is type(metadata[path]) and value == metadata[path]
        if not path or (len(path) == 1 and path[0] in groups):
            return all(empty((*path, key), item) for key, item in value.items())
        return value is None or (type(value) in (int, float) and value == 0)

    return empty((), usage)


def observe(binary, root):
    work, home, empty = root/"project", root/"home", root/"empty"
    for folder in (work, home, empty):
        folder.mkdir(mode=0o700)
    (work/"app.ts").write_bytes(b'const label = "Grey"\n')
    original = tree(work)
    env = dict(HOME=str(home), PATH=str(empty), LANG="C", CODEX_HOME=str(root/"missing"),
               OPENAI_API_KEY="fixture-unused", OPENAI_BASE_URL="https://unused.invalid")
    data = dict(schema="bolt.standalone/1", binary=sha(binary), script=sha(Path(__file__)),
                empty_path=True, live_account=False, cases=[])
    for name, args, code in (
        ("doctor", ["doctor"], 0),
        ("status", ["login","status"], 4),
        ("login", ["login"], 2),
        ("logout", ["logout"], 0),
        ("models", ["models"], 4),
        ("ask", ["ask","Locate label","--read","app.ts"], 4),
        ("fix", ["fix","Fix label","--file","app.ts"], 4),
        ("run", ["run","Fix label","--file","app.ts"], 4),
        ("ci", ["ask","Locate label","--read","app.ts"], 2),
        ("bedrock_consent", ["ask","Locate label","--read","app.ts","--provider","bedrock"], 2),
        ("bedrock_missing", ["ask","Locate label","--read","app.ts","--provider","bedrock",
                             "--aws-profile","missing","--model","anthropic.claude-3-haiku-20240307-v1:0",
                             "--region","us-east-1","--allow-metered"], 4),
    ):
        path = root/(name+".trace")
        cmd = ["/usr/bin/strace","-qq","-f","-e","trace=execve,execveat,%network",
               "-o",path,"--",binary,"--json","--state",root/"state",*args]
        p = subprocess.run(cmd,env=dict(env,CI="true") if name=="ci" else env,cwd=work,
                           stdin=subprocess.DEVNULL,capture_output=True,timeout=15)
        require(p.returncode==code and not p.stderr, f"Unexpected exit during {name} ({p.returncode})")
        # Count failed attempts too. A missing executable or a refused socket is still a dependency.
        calls = re.findall(r"^\d+\s+(\w+)\(",path.read_text(),re.M)
        require(calls==["execve"], f"Unexpected process or network call during {name} {calls}")
        require(b"fixture-unused" not in p.stdout and b"unused.invalid" not in p.stdout,
                "Unexpected environment disclosure")
        if name in ("ask","fix","run"):
            last = terminal(p.stdout)[-1]
        else:
            last, = map(json.loads,p.stdout.splitlines())
            require(last["seq"]==1 and last["event"]=="terminal" and last["schema"]=="bolt.event/1",
                    "Missing standalone terminal event")
        require(last["exit"]==code and last["status"]=={0:"answered",2:"blocked",4:"provider"}[code],
                "Wrong outcome")
        if name in ("ask","fix","run"):
            receipt = last["receipt"]
            require(receipt["provider"]=="chatgpt" and not receipt["host_changes"] and
                    not receipt["unresolved_effects"] and idle(receipt["usage"]),
                    "Unexpected charge, provider or mutation")
        if name == "bedrock_consent":
            require("--allow-metered" in last["reason"], "Missing billing consent")
        if name == "bedrock_missing":
            require("AWS profile unavailable" in last["reason"], "Unexpected profile fallback")
        data["cases"].append(dict(case=name,exit=code,observed=calls))
    require(tree(work)==original and not any(home.iterdir()) and not any(empty.iterdir())
            and not (root/"missing").exists() and sha(binary)==data["binary"],
            "Changed source, home, executable or CLI state")
    return data


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="bolt-offline-") as tmp:
        report = observe(args.binary.resolve(strict=True), Path(tmp))
    with args.out.open("x",encoding="utf-8") as stream:
        stream.write(json.dumps(report,indent=2,sort_keys=True)+"\n")
    print(len(report["cases"]), "entry points passed with no child executable or network system call.")
