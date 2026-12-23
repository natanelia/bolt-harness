#!/usr/bin/env python3
"""Exercise a trusted local bh executable without a model, network, guest or user project."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def inspect(path):
    return {"op": "inspect", "path": path}


def edit(base, handle, old, new):
    return {"op": "change", "base": base, "edits": [{"span": handle, "old": old, "new": new}]}


def verify(binary, root):
    state = root/"state"
    project = root/"working tree"
    project.mkdir()
    source = project/"names.ts"
    original = b'export const colour = "Grey";\r\n// keep working changes\r\n'
    source.write_bytes(original)
    cases = root/"cases.json"
    cases.write_text(json.dumps({"kind": "text", "cases": [
        {"name": "old spelling", "path": "names.ts", "literal": "Grey", "before": 1, "after": 0},
        {"name": "new spelling", "path": "names.ts", "literal": "Gray", "before": 0, "after": 1},
        {"name": "preserve", "path": "names.ts", "literal": "working changes", "before": 1, "after": 1},
    ]}), encoding="utf-8")
    passed = []

    def run(label, status, code, args, actions=()):
        body = "".join(json.dumps(a)+"\n" for a in actions).encode()
        result = subprocess.run([binary, "--json", "--state", state, *args], input=body, cwd=project,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=40)
        events = [json.loads(line) for line in result.stdout.splitlines()]
        require(events and result.returncode == code and events[-1].get("exit") == code and
                events[-1].get("status") == status, f"{label} failed with exit {result.returncode}")
        require(all(e.get("schema") == "bolt.event/1" and e.get("seq") == i+1 and
                    (e["event"] == "terminal") == (i+1 == len(events)) for i, e in enumerate(events)),
                f"{label} returned an invalid stream")
        passed.append(label)
        return events[-1]

    doctor = run("doctor", "answered", 0, ["doctor"])["result"]
    require(doctor["inference"] is False and doctor["host_apply"] is False, "Unexpected profile")
    question = ["ask", "Locate the spelling", "--provider", "session", "--context", "."]
    answer = run("ask", "answered", 0, question, [inspect("names.ts"),
                 {"op": "finish", "answer": "In the colour constant.", "refs": ["s1"]}])
    require(answer["receipt"]["references"][0]["line"] == 1, "Missing citation")
    scope = ["--file", "names.ts", "--contract", cases]
    fix = ["fix", "Use Gray", "--provider", "session", *scope]
    failed = run("reject_wrong_edit", "failed", 1, [*fix, "--max-edits", "1"],
                 [inspect("names.ts"), edit("r0", "s1", "Grey", "Red")])
    fixed = run("continue", "verified", 0, [*fix, "--from", failed["task"]],
                [inspect("names.ts"), edit("r1", "s1", "Red", "Gray")])
    receipt = fixed["receipt"]
    require(receipt["parent"]["task"] == failed["task"] and receipt["usage"]["checks"] == 3
            and receipt["usage"]["codex_invocations"] == 0, "Unexpected task lineage")
    run("review", "verified", 0, ["review", fixed["task"]])
    out = root/"export"
    run("export", "answered", 0, ["export", fixed["task"], "--out", out])
    require((out/"COMPLETE").is_file(), "Incomplete export")
    independent = run("independent_check", "verified", 0,
                      ["check", *scope, "--patch", out/"change.patch", "--expected-revision", receipt["candidate"]])
    require(independent["receipt"]["usage"]["decisions"] == 0, "Unexpected decisions")
    run("deny_traversal", "blocked", 2, ["ask", "read", "--file", "../cases.json", "--provider", "session"])
    require(list(project.iterdir()) == [source] and source.read_bytes() == original, "Checkout changed")
    passed.append("checkout_unchanged")
    source.write_bytes(original+b"// subsequent work\r\n")
    run("stale_review", "stale", 5, ["review", fixed["task"]])
    run("stale_export", "stale", 5, ["export", fixed["task"], "--out", root/"stale"])
    require(not (root/"stale").exists(), "Unexpected stale artifact")
    return {"schema": "bolt.host-check/1", "host": platform.system(), "machine": platform.machine(),
            "os_release": platform.release(), "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
            "bh_version": doctor["version"], "bh_target": doctor["host"], "passed": passed,
            "scope": "local CLI and text contracts only", "inference": False, "guest": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="Path to the trusted bh or bh.exe")
    parser.add_argument("--out", type=Path, help="Optional fresh report path")
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    require(binary.is_file() and os.access(binary, os.X_OK), "Expected a runnable file")
    with tempfile.TemporaryDirectory(prefix="bolt-host-") as tmp:
        report = verify(binary, Path(tmp))
    data = json.dumps(report, indent=2, sort_keys=True)
    print(data)
    if args.out:
        with args.out.open("x", encoding="utf-8", newline="\n") as f:
            f.write(data+"\n")


if __name__ == "__main__":
    main()
