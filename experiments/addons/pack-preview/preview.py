#!/usr/bin/env python3
"""Compare extension previews for a bounded grammar. Uses only the offline catalog command."""
import argparse
from collections import Counter
from hashlib import sha256
from itertools import product
import json
import os
from pathlib import Path
import subprocess
import tempfile

SHAPES = ("direct", "dead", "lazy", "tail", "argument", "literal")
METHODS = ("workspace", "extension", "mcp")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def call(method, index):
    args = {"workspace": "{}", "mcp": "{name:'external-rule'}",
            "extension": "{name:'demo.t%d',input:{}}" % index}
    return f"await tools.{method}({args[method]})"


def program(shape, method, index):
    op = call(method, index)
    text = {
        "direct": f"return {op};",
        "dead": f"if (false) {{ return {op}; }} return null;",
        "lazy": f"return true || {op};",
        "tail": f"return [await tools.checks({{}}),{op}];",
        "argument": "return await tools.search({query:" + op + " ? 'a' : 'b'});",
        "literal": f"return {json.dumps(op)};",
    }[shape]
    return text, method if shape != "literal" and method != "workspace" else None


def corpus():
    forms = list(product(SHAPES, METHODS))
    for left, right in product(forms, repeat=2):
        yield ".".join(left + right), [program(*left, 1), program(*right, 2)]
    # A small separate stratum reaches syntax and limits outside the model.
    local = ("return await tools.workspace({});", None)
    yield "all-primitives", [("return [await tools.read({path:'label.py'}),"
                              "await tools.search({query:'a'}),await tools.checks({}),"
                              "await tools.workspace({})];", None)]
    yield "strings-comments", [("/* await tools.extension({}) */ "
                                "return {'tools.mcp': 'await tools.mcp({})'};"
                                " // await tools.extension({})", None)]
    yield "quoted-attributes", [(r'return {"tools.\u006dcp":"await tools.extension({})"};', None)]
    yield "boundary-local", [local] * 7 + [
        ("return [" + ",".join(["await tools.workspace({})"] * 8) + "];", None)]
    for method, other in [("mcp", "extension"), ("extension", "mcp")]:
        op = call(method, 1)
        yield "logic-" + method, [(f"return false && {op};", method)]
        yield "ternary-" + method, [(f"return true ? null : {op};", method)]
        yield "comments-" + method, [("return await tools /* note */ . " + method + "({});", method)]
        yield "key-" + method, [("return [{opts:{item:[" + op + "]}}];", method)]
        yield "nested-" + method, [(f"return await tools.{other}({{value:{op}}});", method)]
        yield "boundary-" + method, [local] * 7 + [
            ("return [" + "await tools.checks({})," * 7 + call(method, 8) + "];", method)]


def packs():
    for label, programs in corpus():
        tools = [dict(name=f"t{i}", description="Synthetic catalog probe.", program=source)
                 for i, (source, _) in enumerate(programs, 1)]
        error = next(((i, op) for i, (_, op) in enumerate(programs, 1) if op), (0, "none"))
        yield label, dict(schema="bolt.extension/1", name="demo", tools=tools), error


def validate(event, code, expected, catalog):
    i, op = expected
    require(code == (2 if i else 0) and event["schema"] == "bolt.event/1"
            and event["seq"] == 1 and event["event"] == "terminal"
            and event["exit"] == code, "Unexpected exit or event")
    if i:
        prefix = f"Extension tool {i} cannot call tools.{op}."
        require(event["status"] == "blocked" and event["reason"].startswith(prefix)
                and "result" not in event and "tools" not in event and "demo." not in str(event)
                and "Synthetic catalog probe" not in str(event) and "external-rule" not in str(event),
                "Missing diagnosis or partial inventory")
        return "blocked"
    require(event["status"] == "answered" and event["result"]["tools"] == catalog,
            "Expected every name and description in order")
    return "listed"


def run(binary, home, body):
    project = home / "project"
    source = home / "pack.json"
    state = home / "state"
    source.write_bytes(body)
    cmd = [binary, "--bare", "--print", "--no-history", "--json", "--state", state,
           "extensions", "--base", project, "--extension", source]
    proc = subprocess.run(cmd, input=b"", cwd=home, capture_output=True, timeout=5)
    require(not proc.stderr and len(proc.stdout.splitlines()) == 1 and len(proc.stdout) <= 8192,
            "Expected a single bounded terminal event")
    require(not state.exists() and source.read_bytes() == body and not list(project.iterdir()),
            "Changed fixture")
    return json.loads(proc.stdout), proc.returncode


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--candidate", type=Path, help="Check every preflight verdict against the grammar")
    ap.add_argument("--baseline", type=Path, help="Check alpha.8 listed every syntactically valid example")
    args = ap.parse_args()
    paths = {k: v.resolve(strict=True) for k, v in vars(args).items() if v}
    if paths and "BOLT_MANAGED_POLICY" in os.environ:
        ap.error("Run only in an isolated fixture environment with no managed policy.")
    builds = {k: sha256(p.read_bytes()).hexdigest() for k, p in paths.items()}
    results = {k: Counter() for k in paths}
    digest = sha256()
    groups = {"model": Counter(), "additional": Counter()}
    seen = set()
    with tempfile.TemporaryDirectory(prefix="bolt-pack-preview-") as folder:
        home = Path(folder).resolve()
        (home / "project").mkdir()
        for label, pack, expected in packs():
            body = encode(pack)
            require(label not in seen and len(body) <= 16384, "Duplicate or oversized case")
            seen.add(label)
            digest.update(encode((label, pack, expected)))
            group = groups["model" if "." in label else "additional"]
            group["listed" if not expected[0] else f"tool_{expected[0]}_{expected[1]}"] += 1
            catalog = [dict(name="demo." + t["name"], description=t["description"]) for t in pack["tools"]]
            for key, binary in paths.items():
                try:
                    event, code = run(binary, home, body)
                    want = (0, "none") if key == "baseline" else expected
                    results[key][validate(event, code, want, catalog)] += 1
                except (KeyError, ValueError, TypeError, subprocess.TimeoutExpired) as err:
                    raise SystemExit(f"{key} failed on {label}. {err}") from err
    require(groups["model"] == Counter(listed=64, tool_1_mcp=90, tool_1_extension=90,
                                       tool_2_mcp=40, tool_2_extension=40),
            "Incomplete ordered pack coverage")
    require(groups["additional"] == Counter(listed=4, tool_1_mcp=5, tool_1_extension=5,
                                            tool_8_mcp=1, tool_8_extension=1),
            "Incomplete additional coverage")
    require(builds == {k: sha256(p.read_bytes()).hexdigest() for k, p in paths.items()}, "Build changed")
    print(json.dumps(dict(schema="bolt.preview-cases/1", count=len(seen), expected=groups,
                          corpus=digest.hexdigest(), executable=builds, observed=results),
                     sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
