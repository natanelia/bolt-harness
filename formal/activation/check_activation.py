#!/usr/bin/env python3
"""Recheck two-turn activation with independent finite TLA+ checkers."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "selected")]
import check
from verify import bounded_engines, change

SOURCE = "0fcd6b3b882ae9730b1bad550ce7d47314bd4d13"
INPUTS = ("integrations/local/chat.py", "integrations/local/peer.py", "scripts/test_local_activation.py")
MODULE = HERE / "Activation.tla"
CONFIG = MODULE.with_suffix(".cfg")
REPORT = MODULE.with_suffix(".report.json")
MUTATIONS = {
    "reuse_grant": (r"p.asked /\ auth", r"p.asked /\ (auth \/ p.turn = 2)", "Authority"),
    "retry_without_turn": ('IF requested THEN "frame"', 'IF TRUE THEN "frame"', "NoDispatch"),
    "keep_partial_digest": ("!.hashed = 0", "!.hashed = p.hashed", "Restart"),
    "skip_wrong_bytes": (r"intact /\ p.equal /\ p.hashed", r"intact /\ p.hashed", "Verified"),
    "skip_stamp": ("valid == intact", "valid == TRUE", "Verified"),
    "skip_last_block": ('p.hashed = 1 -> "digest"', 'p.hashed = 0 -> "native"', "Verified"),
    "retry_eof": ('IF success THEN "inspect" ELSE "poison"',
                  'IF success THEN "inspect" ELSE IF result = "libraryEOF" THEN "aborted" ELSE "poison"', "NoRetry"),
    "install_after_stop": ('keep == event = "ok"', 'keep == event # "changed"', "Protected"),
    "install_after_change": ('keep == event = "ok"', 'keep == event # "cancel"', "Verified"),
    "keep_after_close": ('IF clean THEN "none"', 'IF clean THEN "loading"', "Isolated"),
    "uncertain_cleanup": (r"safe == clean /\ p.stop", "safe == p.stop", "NoRetry"),
    "retry_failed_load": ('(p.pc = "aborted") /\\ p.turn', 'TRUE /\\ p.turn', "NoRetry"),
    "never_recover": ('(p.pc = "aborted") /\\ p.turn', 'FALSE /\\ p.turn', "Recoverable"),
    "hide_failure": ('IF p.failed THEN "blocked"', 'IF p.failed THEN "cancelled"', "Settled"),
}


def bindings():
    builds = {}
    for name in INPUTS:
        raw = subprocess.check_output(["git", "--no-lazy-fetch", "show", f"{SOURCE}:{name}"],
                                      cwd=ROOT, timeout=15)
        builds[name] = hashlib.sha256(raw).hexdigest()
    for path in (MODULE, CONFIG, HERE / "check_activation.py", HERE.parent / "check.py", HERE.parent / "selected/verify.py"):
        builds[path.relative_to(ROOT).as_posix()] = check.sha(path)
    return builds


def verify(jar):
    source, cfg = MODULE.read_text(), CONFIG.read_text()
    record = dict(source=SOURCE, inputs=bindings(), engines={})
    for engine, cmd, version in bounded_engines(jar):
        graph = check.run(cmd, "Activation", source, cfg)
        if graph != (181, 111, 13):
            raise ValueError(f"Unexpected state graph {graph}")
        controls = {}
        for name, (old, new, rule) in MUTATIONS.items():
            try:
                controls[name] = check.run(cmd, "Activation", change(source, old, new),
                                           f"SPECIFICATION Spec\nINVARIANT {rule}\n", rule)
            except Exception as e:
                raise RuntimeError(f"{engine} failed the {name} control") from e
        print(engine, version, *graph, len(controls), "counterexamples", flush=True)
        record["engines"][engine] = dict(version=version, generated=graph[0], distinct=graph[1],
                                         depth=graph[2], controls=controls)
    if record["engines"]["tla-ts"]["controls"] != record["engines"]["tlc"]["controls"]:
        raise ValueError("Disagreement between engines")
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tlc-jar", required=True, type=Path)
    parser.add_argument("--record", type=Path)
    args = parser.parse_args()
    data = json.dumps(verify(args.tlc_jar), sort_keys=True, indent=2).encode() + b"\n"
    if args.record:
        with args.record.open("xb") as stream:
            stream.write(data)
    elif REPORT.read_bytes() != data:
        raise SystemExit("Changed activation evidence")
