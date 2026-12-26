#!/usr/bin/env python3
"""Exercise grouped Code Mode searches without a model, network, project execution or history."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory

ROOT = {
    "a.py": "π = 1\r\nalpha = 'ababa'\r\n\ndef total():\n    return π\n",
    "b.py": "# alpha\n" + "value = 12\n" * 25 + "日本語 = 'ok'\n" + "z" * 160,
}
OUTSIDE = "missing = 'unselected sentinel'\n"
TOOL = "bundle.find"
QUERY = "return await tools.search(input);"
NESTED = "return await tools.extension({name:'bundle.find',input:input});"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def literal(query):
    hits = []
    for path, text in ROOT.items():
        start = 0
        while (i := text.find(query, start)) >= 0:
            hits.append(dict(path=path, line=text.count("\n", 0, i) + 1,
                             byte=len(text[:i].encode()), excerpt=text[i:i + 96].split("\n")[0]))
            start = i + len(query)
    return dict(hits=hits[:24], matches=len(hits), truncated=len(hits) > 24,
                scope="selected files only", edit="inspect the exact lines to obtain a span")


def inputs(folder):
    return {str(p.relative_to(folder)): (p.stat().st_mode, p.stat().st_mtime_ns,
                                         sha256(p.read_bytes()).digest() if stat.S_ISREG(p.lstat().st_mode) else None)
            for p in folder.rglob("*")}


def run(binary):
    require("BOLT_MANAGED_POLICY" not in os.environ, "Use an isolated fixture host with no managed policy.")
    calls = 0
    revision = None
    with TemporaryDirectory(prefix="bolt checks ") as name:
        folder = Path(name).resolve()
        root = folder / "selected project"
        root.mkdir()
        for file, body in {**ROOT, "other.py": OUTSIDE}.items():
            (root / file).write_bytes(body.encode())
        pack = folder / "two literals.json"
        pack.write_text(encode({"schema": "bolt.extension/1", "name": "bundle", "tools": [
            dict(name="find", description="Search the selected sources.", program=QUERY)
        ]}), encoding="utf-8")
        expected = inputs(folder)
        env = dict(HOME=str(folder), PATH=os.defpath, LANG="C.UTF-8", NO_COLOR="1")
        command = [binary, "--bare", "--json", "--no-history", "--state", folder / "state", "code",
                   "--base", root, "--read", "b.py", "--read", "a.py"]

        def probe(program, arg, *, exits=(0,), answered=None, charged=0, pack_selected=False):
            nonlocal calls, revision
            extra = ["--extension", pack] if pack_selected or program is None else []
            extra += ["--call", TOOL] if program is None else ["--program", program]
            p = subprocess.run([*command, *extra, "--input", encode(arg)], cwd=folder,
                               input=b"", capture_output=True, env=env, timeout=8)
            calls += 1
            label = f"Grouped search case {calls}"
            require(not p.stderr and p.returncode in exits, label + f" gave exit {p.returncode}, expected {exits}")
            require(inputs(folder) == expected, label + " modified the fixture or retained state")
            event = json.loads(p.stdout)
            require(event.get("schema") == "bolt.event/1" and event["seq"] == 1
                    and event["event"] == "terminal" and event["exit"] == p.returncode
                    and b"unselected sentinel" not in p.stdout, label + " has invalid terminal evidence")
            if p.returncode:
                require("result" not in event and event["status"] == {2:"blocked", 3:"exhausted", 5:"partial"}[p.returncode],
                        label + " exposed an answer after refusal")
                return
            data = event["result"]
            require(data["advisory"] is True and data["tool"] == ("extension" if program is None else "code")
                    and data["calls"] == charged and data["value"] == answered and event["status"] == "answered",
                    label + " returned the wrong result, accounting or status")
            if program is None:
                require(data["name"] == TOOL and data["addons"].get("code_mode", False) is False, label + " granted freeform access")
            revision = revision or data["revision"]
            require(data["revision"] == revision, "Source revision changed")

        for queries in (["alpha", "missing"], ["日本語", "aba", "π"], ["value", "total", "12", "z"*160],
                        ["missing", "missing2"], ["π", "α", "a", "αβ"], ["aba", "ab", "alpha", "α"]):
            answer = dict(results=[dict(query=q, **literal(q)) for q in queries])
            for query in queries:
                probe(QUERY, dict(query=query), answered=literal(query), charged=1)
            for code in (QUERY, None, NESTED):
                probe(code, dict(queries=queries), answered=answer, charged=len(queries)+int(code == NESTED),
                      pack_selected=code == NESTED)

        for bad in ([], ["x"], ["x"]*2, ["a", "b", "c", "d", "e"], ["x", ""], ["a", "b\nc"],
                    ["π", "x"*161], ["a", "π"*81]):
            probe(QUERY, dict(queries=bad), exits=(2,))
        for malformed in (["x", None], ["x", 1], "alpha", None):
            probe(QUERY, dict(queries=malformed), exits=(5,))
        for key, arg in (("path", ""), ("path", "other.py"), ("query", "x"), ("include_line", True),
                         ("unexpected", False)):
            probe(QUERY, dict(queries=["x", "z"], **{key: arg}), exits=(5,))
        four = dict(queries=["alpha", "total", "π", "aba"])
        two = "const a = await tools.search(input); const b = await tools.search(input); "
        probe(two + "return a.results[0].matches;", four, charged=8, answered=2)
        probe(two + "return await tools.checks({});", four, exits=(3,))
        nested = "const x = await tools.extension({name:'bundle.find',input:input}); "
        probe(nested + QUERY, four, pack_selected=True, exits=(3,))
        probe(NESTED, four, exits=(2,))
        probe("return true || await tools.search(input);", four, answered=True, charged=0)
    print(encode(dict(schema="bolt.search-groups/1", binary=sha256(binary.read_bytes()).hexdigest(),
                      cases=calls, literal_limit=24, call_limit=8, history=False, changes=False)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    run(parser.parse_args().binary.resolve(strict=True))
