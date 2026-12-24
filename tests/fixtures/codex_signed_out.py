#!/usr/bin/env python3
"""Synthetic version and status for the cross-release ordering control. No inference path."""
from pathlib import Path
import sys

here = Path.cwd()
assert here.name.startswith("bolt-codex-")
args = sys.argv[1:]
staged = sorted(p.name for p in here.iterdir())
# Alpha.5 staged its output schema before the initial login probe.
if args == ["--version"] and not staged:
    operation = "version"
elif args == ["login","status"] and staged in ([],["action.schema.json"]):
    operation = "status"
else:
    operation = "unexpected"
with Path(__file__).with_suffix(".calls").open("a") as audit:
    print(operation,file=audit)
if operation == "version":
    print("codex-cli 0.0.0-fixture")
    sys.exit(0)
if operation == "status":
    print("Not logged in", file=sys.stderr)
    sys.exit(1)
sys.exit(2)
