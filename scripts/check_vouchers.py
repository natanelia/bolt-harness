#!/usr/bin/env python3
"""Exercise the bundled voucher comparison offline, using only a disposable checkout."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "examples/addons/vouchers.json"
RANGES = {"shop/pricing.py": (4, 7), "shop/shipping.py": (1, 7), "tests/test_checkout.py": (7, 13)}
COUNTS = [1, 1, 1, 2]
PROGRAM = "return await tools.extension({name:'vouchers.compare',input:{}});"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def exercise(bh, home):
    identity = sha(bh)
    skill = ROOT / "integrations/addons/review-pricing/SKILL.md"
    project = home / "checkout"
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "NYMCODE_MANAGED_POLICY", "BOLT_MANAGED_POLICY") if k in os.environ}
    env.update(HOME=str(home), USERPROFILE=str(home), LOCALAPPDATA=str(home), PATH="", TERM="dumb")
    files = {name: (ROOT / "examples/checkout" / name).read_bytes() for name in RANGES}
    files["extra.py"] = b"# private-example invoice_total(cart, 3000)\n"
    for name, data in files.items():
        dest = project / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)

    def run(*args, actions=()):
        data = b"".join(json.dumps(a).encode() + b"\n" for a in actions)
        before = {p: p.read_bytes() for p in project.rglob("*") if p.is_file()}
        p = subprocess.run([bh, "--bare", "--state", home / "state", "--json", *args],
                           cwd=project, env=env, input=data, capture_output=True, timeout=10)
        require(p.returncode == 0 and not p.stderr and b"private-example" not in p.stdout,
                "Unexpected status, diagnostics or unselected source")
        require(before == {f: f.read_bytes() for f in project.rglob("*") if f.is_file()}, "Checkout changed")
        rows = [json.loads(line) for line in p.stdout.splitlines()]
        require(rows and all(r["schema"] == "bolt.event/1" and r["seq"] == i
                            and (r["event"] == "terminal") == (i == len(rows))
                            for i, r in enumerate(rows, 1))
                and rows[-1]["status"] == "answered" and rows[-1]["exit"] == 0, "Incomplete result")
        return rows

    def grants(names):
        return ["--extension", PACK, *(item for n in names for item in ("--read", n))]

    spans, refs = [], []
    for i, (name, (first, last)) in enumerate(RANGES.items(), 1):
        lines = files[name].splitlines(keepends=True)
        data = b"".join(lines[first-1:last])
        left = len(b"".join(lines[:first-1]))
        spans.append(dict(path=name, span=f"s{i}", start=first, end=last, text=data.decode(),
                          base="r0", more=last < len(lines), new_file=False, editable=False))
        digest = hashlib.sha256()
        for part in (b"bolt.span/1", data):
            digest.update(len(part).to_bytes(8, "little"))
            digest.update(part)
        refs.append({"path": name, "from": left, "to": left+len(data),
                     "line": first, "content": digest.hexdigest()})

    def direct(expected, calls, names=RANGES):
        row, = run("code", *grants(names), "--call", "vouchers.compare")
        result = row["result"]
        require(result["advisory"] is True and result["calls"] == calls and result["value"] == expected,
                "Counts, call budget or spans changed")

    value = dict(counts=COUNTS, spans=spans)
    direct(value, 7)
    direct(dict(reason="counts", counts=[1, 0, 1, 2], spans=[]), 4,
           ["shop/pricing.py", "tests/test_checkout.py"])
    for reason, filename, suffix, counts, calls in (
        ("counts", "tests/test_checkout.py", b"# invoice_total(cart, 3000)\n", [1, 1, 1, 3], 4),
        ("truncated", "tests/test_checkout.py", b"# invoice_total(cart, 3000)\n" * 23, [1, 1, 1, 25], 4),
        ("incomplete", "shop/shipping.py", b"# more\n" * 101, COUNTS, 7),
    ):
        target = project / filename
        target.write_bytes(files[filename]+suffix)
        direct(dict(reason=reason, counts=counts, spans=[]), calls)
        target.write_bytes(files[filename])
    (project / "other.py").write_bytes(files["tests/test_checkout.py"])
    direct(dict(reason="locations", counts=COUNTS, spans=[]), 4,
           ["shop/pricing.py", "shop/shipping.py", "other.py"])

    answer = "I located the calculation, the delivery rule and both voucher examples. No tests ran."
    actions = [dict(op="run", name="code", input=PROGRAM),
               dict(op="finish", answer=answer, refs=["s1", "s2", "s3"])]
    plan, prompt, seen, second, end = run(
        "ask", "Find the voucher examples", "--provider", "session", "--max-decisions", "2",
        *grants(RANGES), "--skill", skill, "--code-mode", actions=actions)
    doc, = prompt["skills"]["documents"]
    require(plan["event"] == "plan" and prompt["event"] == second["event"] == "decision_required"
            and doc["name"] == "review-pricing" and doc["body"].splitlines() ==
            skill.read_text(encoding="utf-8").split("\n---\n", 1)[1].splitlines(), "Missing skill advice")
    result = seen["result"]
    require(seen["event"] == "observation" and result["advisory"] is True and result["tool"] == "code"
            and result["calls"] == 8 and result["value"] == value, "Code Mode differed from direct invocation")
    r = end["receipt"]
    require(r["answer"] == answer and r["provider"] == "session" and r["addons"] == plan["addons"]
            and r["references"] == [dict(ref, revision=plan["base"]) for ref in refs]
            and r["host_changes"] is False and r["unresolved_effects"] == []
            and r["usage"]["decisions"] == 2 and all(r["usage"][k] == 0 for k in
                ("edits", "checks", "guest_attempts", "chatgpt_requests", "api_key_calls", "codex_invocations"))
            and run("review", end["task"])[-1]["receipt"] == r, "Unexpected receipt or citations")
    require(identity == sha(bh), "Changed executable")
    return dict(schema="bolt.voucher-review/1", binary=identity, driver=sha(Path(__file__)),
                extension=sha(PACK), skill=sha(skill), direct_cases=6, calls=result["calls"],
                counts=value["counts"], citations=len(r["references"]), provider=r["provider"],
                checks=r["usage"]["checks"], host_changes=r["host_changes"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("bh", type=Path)
    cli.add_argument("--out", type=Path, help="Save a report at a fresh path")
    opts = cli.parse_args()
    with tempfile.TemporaryDirectory(prefix="bolt-vouchers-") as tmp:
        report = exercise(opts.bh.resolve(strict=True), Path(tmp).resolve())
    if opts.out:
        with opts.out.open("x", encoding="utf-8") as stream:
            print(json.dumps(report, sort_keys=True, indent=2), file=stream)
    print("Six direct cases passed. Code Mode used eight calls. Review matched all three citations.")
