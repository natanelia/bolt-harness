#!/usr/bin/env python3
"""Check all three generated response grammars with an installed llama.cpp binding.

Use the approved interpreter in isolated mode. This diagnostic never starts
inference or opens any user project. The release binary provides the schemas.
"""
import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import re
import subprocess
import sys


def verify(original, reordered, emit):
    if original != reordered:
        raise ValueError("The operation layout changed a schema constraint")
    branches = original["properties"]["action"]["anyOf"]
    lines = [emit(json.dumps(x)).splitlines() for x in (original, reordered)]
    if len(lines[0]) != len(lines[1]):
        raise ValueError("A grammar rule disappeared")
    names = set()
    moved = 0
    for before, after in zip(*lines, strict=True):
        match = re.match(r'^(action-[0-9]+) ::= "\{" space ', before)
        if not match:
            if before != after:
                raise ValueError("Changed an argument, branch or surrounding grammar")
            continue
        label = match[1]
        if label in names:
            raise ValueError("Repeated action branch")
        names.add(label)
        suffix = ' "}" space'
        if not before.endswith(suffix):
            raise ValueError("Unexpected grammar layout")
        fields = before[match.end():-len(suffix)].split(' "," space ')
        op = label+"-op-kv"
        if fields.count(op) != 1:
            raise ValueError("The operation field must occur once")
        fields.remove(op)
        expected = match[0] + ' "," space '.join([op, *fields]) + suffix
        if after != expected:
            raise ValueError("Expected exactly one reordering of op")
        moved += int(before != after)
    if names != {f"action-{i}" for i in range(len(branches))} or not moved:
        raise ValueError("Incomplete operation grammar")
    hashes = [hashlib.sha256("\n".join(parts).encode()).hexdigest() for parts in lines]
    return dict(branches=len(branches), moved=moved, original=hashes[0], operation_first=hashes[1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    from llama_cpp.llama_grammar import json_schema_to_gbnf
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"integrations/local"))
    import peer

    exe = args.binary.resolve(strict=True)
    with exe.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    report = dict(schema="bolt.peer-grammar/1", binary=digest,
                  backend=importlib.metadata.version("llama-cpp-python"), variants={})
    for name, flags in (("ask", ["--read-only"]), ("fix", []), ("deletion", ["--with-deletion"])):
        output = subprocess.check_output([exe, "protocol", *flags], stdin=subprocess.DEVNULL,
                                         env={"NO_COLOR": "1"}, timeout=10)
        schema = json.loads(output)
        report["variants"][name] = verify(schema, peer.operation_first(schema), json_schema_to_gbnf)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
