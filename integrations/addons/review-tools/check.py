#!/usr/bin/env python3
"""Exercise review.pair, its skill and an attached agent with synthetic data only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile


FILES = {
    "cost.py": "# Café\n\ndef shipping(subtotal):\n    return 0 if subtotal >= 5000 else 550\n",
    "shop.ts": "// Checkout\r\nexport const total = (sum: number) => sum + fee(sum);\r\n",
    "shop.js": "// Receipt\nconst receipt = total(4999);\nconsole.log(receipt);",
    "many.py": "tag = 'repeated'\n" * 24 + "last = 'repeated'\npattern = 'ababa'\n",
}
OMITTED = "excluded.py"
PRIVATE = "unique_unselected_marker"
PAIRS = [
    ("def shipping", "else 550"),       # Two Python lines, multibyte prefix
    ("fee(sum)", "export const"),       # Two literals on one TypeScript line
    ("fee(sum)", "fee(sum)"),           # One search, one read
    ("total(4999)", "log(receipt)"),    # JavaScript, no final newline
    ("total(4999)", "export const"),    # Two files at the same line number
    ("else 550", "def shipping"),       # Preserve input order
    ("absent", "else 550"),
    ("def shipping", "outside_only"),   # Visible only outside the grant
    ("subtotal", "fee(sum)"),           # Two hits
    ("receipt", "receipt"),             # Same ambiguous literal
    ("tag =", "def shipping"),          # Exactly 24 hits, complete list
    ("def shipping", "repeated"),       # More than 24 hits
    ("repeated", "absent"),
    ("aba", "pattern ="),               # Non-overlapping count for ababa
]
PROGRAM = 'return await tools.extension({name:"review.pair",input:input});'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(domain, data):
    h = hashlib.sha256()
    for chunk in (domain.encode(), data):
        h.update(len(chunk).to_bytes(8, "little"))
        h.update(chunk)
    return h.hexdigest()


def expected(pair):
    """Independent line and byte oracle. Search counts are non-overlapping."""
    value = {"spans": []}
    lines = {}
    for field, literal in zip(("first", "second"), pair):
        hits = [(path, n) for path, body in FILES.items()
                for n, line in enumerate(body.splitlines(True), 1)
                for _ in range(line.count(literal))]
        value[field] = dict(matches=len(hits), truncated=len(hits) > 24)
        if len(hits) == 1:
            lines[hits[0]] = None
    if all(value[k]["matches"] == 1 for k in ("first", "second")):
        for idx, (path, n) in enumerate(lines, 1):
            body = FILES[path].splitlines(True)
            value["spans"].append(dict(path=path, start=n, end=n, base="r0", editable=False,
                                       more=n < len(body), new_file=False, span=f"s{idx}", text=body[n-1]))
    return value


def references(value, revision):
    refs = []
    for span in value["spans"]:
        path, line = span["path"], span["start"]
        offset = sum(map(len, FILES[path].encode().splitlines(True)[:line-1]))
        data = span["text"].encode()
        refs.append({"path": path, "line": line, "revision": revision, "from": offset,
                     "to": offset + len(data), "content": digest("bolt.span/1", data)})
    return refs


def check(nymcode, kit, root):
    base = root / "project"
    base.mkdir()
    inputs = {**FILES, OMITTED: f"# def shipping\noutside_only = '{PRIVATE}'\n"}
    for name, body in inputs.items():
        (base / name).write_bytes(body.encode())
    pack, skill = kit / "review.json", kit / "review-boundaries/SKILL.md"
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "NYMCODE_MANAGED_POLICY") if k in os.environ}
    env.update(HOME=str(root), USERPROFILE=str(root), TMPDIR=str(root), TEMP=str(root), TMP=str(root),
               LANG="C", TERM="dumb")
    selection = [item for path in FILES for item in ("--read", path)]

    def run(*command, actions=(), code=0):
        data = "".join(json.dumps(a) + "\n" for a in actions).encode()
        child = subprocess.run([nymcode, *command, "--bare", "--json", "--state", root / "state"],
                               cwd=root, env=env, input=data, capture_output=True, timeout=10)
        require(child.returncode == code and not child.stderr, f"{command[0]} exit {child.returncode}, expected {code}")
        require(PRIVATE.encode() not in child.stdout and OMITTED.encode() not in child.stdout, "Unapproved source exposed")
        rows = [json.loads(line) for line in child.stdout.splitlines()]
        require(rows and all(r["schema"] == "bolt.event/1" and r["seq"] == i
                             and (r["event"] == "terminal") == (i == len(rows))
                             and r.get("task") == rows[0].get("task") for i, r in enumerate(rows, 1))
                and rows[-1]["exit"] == code and rows[-1]["status"] == ("blocked" if code else "answered"),
                "Invalid event sequence or outcome")
        require({p.name: p.read_bytes() for p in base.iterdir()} == {k: s.encode() for k, s in inputs.items()},
                "The original checkout changed")
        return rows

    def args(pair):
        return dict(first=pair[0], second=pair[1])

    def match(result, pair, tool):
        value = expected(pair)
        count = int(tool == "code") + len(set(pair)) + len(value["spans"])
        require(result["advisory"] is True and result["tool"] == tool and result["calls"] == count
                and result["value"] == value, f"Unexpected counts or spans for {pair!r}")

    for pair in PAIRS:
        rows = run("code", "--base", base, *selection, "--extension", pack, "--program", PROGRAM,
                   "--input", json.dumps(args(pair)))
        match(rows[-1]["result"], pair, "code")

    # The attached client uses the named extension directly, with freeform Code Mode disabled.
    pair = ("total(4999)", "export const")
    answer = "The JavaScript call passes 4999. The TypeScript calculation adds the fee. No check ran."
    actions = [dict(op="run", name="extension", input=json.dumps(dict(name="review.pair", input=args(pair)))),
               dict(op="finish", answer=answer, refs=["s1", "s2"])]
    for enabled in (True, False):
        code = 0 if enabled else 2
        rows = run("ask", "Which lines should I compare?", "--provider", "session", "--max-decisions", "2",
                   "--base", base, *selection, "--skill", skill, *(["--extension", pack] if enabled else []),
                   actions=actions, code=code)
        plan, first, *middle, terminal = rows
        receipt = terminal["receipt"]
        doc, = first["skills"]["documents"]
        require(doc["name"] == "review-boundaries" and doc["body"].splitlines() ==
                skill.read_text(encoding="utf-8").split("\n---\n", 1)[1].splitlines(), "Missing skill advice")
        require(plan["event"] == "plan" and first["event"] == "decision_required"
                and receipt["schema"] == "bolt.receipt/1" and receipt["provider"] == "session"
                and receipt["addons"] == plan["addons"] and receipt["base"] == plan["base"]
                and receipt["host_changes"] is False and not receipt["unresolved_effects"]
                and receipt["candidate"] is None and receipt["usage"]["decisions"] == (2 if enabled else 1)
                and all(receipt["usage"].get(k, 0) == 0 for k in ("edits", "api_key_calls", "codex_invocations",
                        "chatgpt_requests", "guest_attempts", "checks", "local_requests", "mcp_requests")),
                "Unexpected effect, provider or usage")
        if enabled:
            observation, last = middle
            require(observation["event"] == "observation" and observation["op"] == "run"
                    and last["event"] == "decision_required" and "code" not in first["addons"]
                    and first["addons"]["extension"]["tools"][0]["name"] == "review.pair",
                    "Unexpected agent operations")
            match(observation["result"], pair, "extension")
            require(receipt["answer"] == answer and receipt["references"] == references(expected(pair), plan["base"]),
                    "Answer or cited bytes changed")
        else:
            require(not middle and "run" not in first["allowed"] and not receipt["answer"]
                    and not receipt["references"], "Skill alone enabled the extension")
        replay = run("review", terminal["task"], code=code)
        require(replay[-1]["receipt"] == receipt, "Detached review differs from the completed session")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("nymcode", type=Path)
    parser.add_argument("kit", type=Path, help="Directory containing review.json and review-boundaries/SKILL.md")
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nymcode-review-") as tmp:
        check(options.nymcode.resolve(strict=True), options.kit.resolve(strict=True), Path(tmp).resolve())
    print(f"{len(PAIRS)} pair cases passed. Cited session answered. Skill alone blocked. Both reviews matched.")
