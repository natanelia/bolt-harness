#!/usr/bin/env python3
"""Count durability calls for a fixed repair. Do not use traced time as a speed measurement."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile

from compare import ARMS, require, sha, terminal, tree
from measure_cli import change, fixture


def run(binary, project, state, out, arm):
    trace = state.with_suffix(".trace")
    args = ["strace", "-qq", "-f", "-e", "trace=fsync,fdatasync", "-o", trace,
            binary, "--state", state, "--json", "fix", "Use Gray", "--provider", "session",
            "--file", "label.ts", "--contract", "checks.json"]
    actions = [dict(op="inspect", path="label.ts"), change("r0", "s1", "Grey", "Red"),
               change("r1", "s2", "Red", "Gray")]
    client = b"".join(json.dumps(item).encode()+b"\n" for item in actions)
    p = subprocess.run(args, input=client, cwd=project, stdout=subprocess.PIPE, timeout=30, check=True)
    events = terminal(p.stdout)
    r = events[-1]["receipt"]
    failures = [x["data"]["failures"] for x in events if x.get("operation") == "evidence"]
    require(r["status"] == "verified" and not r["host_changes"] and not r["unresolved_effects"]
            and r["usage"]["decisions"] == r["usage"]["checks"] == 3 and r["usage"]["edits"] == 2
            and r["usage"]["guest_attempts"] == r["usage"]["codex_invocations"] == 0
            and failures == [[], ["new"], []], "Unexpected execution path")
    calls = []
    for line in trace.read_text().splitlines():
        if re.fullmatch(r"\s*\d+\s+--- SIG\w+ .* ---", line):
            continue
        match = re.fullmatch(r"\s*\d+\s+(fsync|fdatasync)\(\d+\)\s+=\s+0", line)
        require(match, "Unexpected or unsuccessful sync trace")
        calls.append(match.group(1))
    require(calls, "Empty trace")
    (out/(arm+".jsonl")).write_bytes(p.stdout)
    return dict(binary=sha(binary), task=r["task"], calls=calls,
                patch=r["patch_digest"], revision=r["candidate"], base=r["base"])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("control", type=Path)
    p.add_argument("candidate", type=Path)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    args.out.mkdir(mode=0o700, exist_ok=False)
    report = dict(schema="bolt.sync-count/1", script=sha(Path(__file__)))
    with tempfile.TemporaryDirectory(prefix="bh-sync-") as tmp:
        project = Path(tmp)/"code"
        fixture(project)
        original = tree(project)
        for arm in ARMS:
            binary = getattr(args,arm).resolve(strict=True)
            report[arm] = run(binary, project, Path(tmp)/arm, args.out, arm)
            require(tree(project) == original, "Changed host fixture")
            print(arm, len(report[arm]["calls"]), "successful file syncs")
    require(all(report["control"][k] == report["candidate"][k] for k in ("base", "revision", "patch")),
            "Different repairs")
    (args.out/"report.json").write_text(json.dumps(report,sort_keys=True,indent=2)+"\n",encoding="utf-8")


if __name__ == "__main__":
    main()
