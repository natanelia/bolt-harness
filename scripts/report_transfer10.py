#!/usr/bin/env python3
"""Audit the four offline clients' controls and compare every local CPU task.

Run only the trusted readers shipped with this source tree. The JSONL files
contain observations, never executable paths or test selectors.
"""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import argparse
import json
import stat
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "experiments/local"
ADAPTERS = {
    "bolt-default": ("bolt-pi-transfer/bolt.py", "default"),
    "bolt-guided": ("bolt-pi-transfer/bolt.py", "guided"),
    "pi": ("bolt-pi-transfer/pi.py",),
    "codex": ("codex-transfer/transfer.py",),
    "claude": ("claude-transfer/claude_transfer.py",),
}
ORDER = (
    ("witness", "ask"), ("witness", "fix"),
    ("python", "fix"), ("python", "ask"),
    ("typescript", "ask"), ("typescript", "fix"),
    ("javascript", "fix"), ("javascript", "ask"),
)
MODEL = "cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046"
STAGES = ("scripted", "tokenize", "inference")
LIMIT = 1024 * 1024


def require(ok, message):
    if not ok:
        raise ValueError(message)


def corpus(folder, arm, stage):
    return folder / f"{arm}-{stage}.jsonl"


def data(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= LIMIT, f"Wrong file type or size for {path.name}")
    with path.open("rb") as stream:
        body = stream.read(LIMIT + 1)
    require(len(body) == info.st_size and body.endswith(b"\n"), f"Incomplete {path.name}")
    return body


def audit(folder, arm, stage):
    path = corpus(folder, arm, stage)
    content = data(path)
    tool, *args = ADAPTERS[arm]
    # Each frozen reader imports its own version of shared fixture helpers.
    # Isolate those module globals and keep the interpreter off the data path.
    cmd = [sys.executable, "-ISB", LAB / tool, *args, "--audit", path]
    if arm == "codex" and stage != "scripted":
        cmd.extend(["--scripted", corpus(folder, arm, "scripted")])
        if stage == "inference":
            cmd.extend(["--tokens", corpus(folder, arm, "tokenize")])
    result = subprocess.run(cmd, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, timeout=30, check=False)
    require(result.returncode == 0, f"Replay rejected {path.name}. Run {tool} --audit for details.")
    require(data(path) == content, f"Changed during replay: {path.name}")
    entries = [json.loads(line) for line in content.splitlines()]
    require(len(entries) == len(ORDER) + 2, f"Wrong number of attempts in {path.name}")
    return entries[0], entries[1:-1], sha256(content).hexdigest()


def align(arm, stage, head, records):
    bolt = arm.startswith("bolt-")
    config = head["config"]
    if bolt:
        require(config["arm"] == arm[5:] and config["scripted"] is (stage == "scripted")
                and stage != "tokenize", "Unexpected Bolt trial")
    else:
        require(config["form"] == stage, "Unexpected CLI trial")
    rows = [r["observation"] if bolt else r for r in records]
    require(tuple((r["case"], r["task"]) for r in rows) == ORDER, "Unpaired tasks")
    if stage != "inference":
        require(all(r["grade"]["delivered" if bolt else "exact"] is True for r in rows),
                "Incomplete scripted or tokenizer control")
    else:
        expected = dict(cpu=[2, 3], threads=2, batch_tokens=512, context=16384, model=MODEL,
                        temperature=0, max_tokens=4096, reuse_prefix=False, request_seconds=150)
        require(all(config[k] == v for k, v in expected.items()), "Changed CPU protocol")
        if bolt:
            limits = config["limits"]
            scope = limits["seconds"], limits["max_model_calls"], limits["max_changes"]
        else:
            scope = config["seconds"], config["decisions"], config["edits"]
        require(scope == (240, 4, 2), "Different time or operation allowance")
    return rows


def result(arm, header, records, rows):
    bolt = arm.startswith("bolt-")
    if bolt:
        setup = sum(r["peer_launch_us"] for r in records)
        total = sum(r["total_us"] for r in records)
        calls = sum(r["usage"]["local_requests"] for r in rows)
        reports = sum(r["usage"]["reported_turns"] for r in rows)
        tokens = [r["usage"] for r in rows if r["usage"]["reported_turns"]]
    else:
        # Shared decoder setup precedes the trials. Charge it once.
        setup = header["setup_us"]
        total = setup + sum(r["elapsed_us"] for r in rows)
        turns = [t for r in rows for t in r["turns"]]
        calls = len(turns)
        tokens = [t for t in turns if "input_tokens" in t]
        reports = len(tokens)
    require(0 <= reports <= calls and total >= setup >= 0, "Inconsistent accounting")
    def counted(field):
        if not reports or any(t.get(field) is None for t in tokens):
            return None
        return sum(t[field] for t in tokens)

    earned = [r["grade"]["delivered" if bolt else "exact"] for r in rows]
    require(all(type(v) is bool for v in earned), "Unknown grade")
    return {
        "attempts": len(rows),
        "exact_answers": sum(ok for ok, r in zip(earned, rows) if r["task"] == "ask"),
        "exact_saves": sum(ok for ok, r in zip(earned, rows) if r["task"] == "fix"),
        "saved_or_answered": earned,
        "status": dict(Counter(r["status"] for r in rows)),
        "requests": calls,
        "reports": reports,
        "unreported": calls - reports,
        "reported_input_tokens": counted("input_tokens"),
        "reported_output_tokens": counted("output_tokens"),
        "includes_setup_us": setup,
        "total_us": total,
    }


def compare(folder, controls=False):
    folder = folder.resolve(strict=True)
    stages = STAGES[:2] if controls else STAGES
    hashes, outcomes = {}, {}
    for arm in ADAPTERS:
        for stage in stages:
            if arm.startswith("bolt-") and stage == "tokenize":
                continue
            header, records, digest = audit(folder, arm, stage)
            rows = align(arm, stage, header, records)
            hashes[corpus(folder, arm, stage).name] = digest
            if stage == "inference":
                outcomes[arm] = result(arm, header, records, rows)
    require(all(sha256(data(folder / name)).hexdigest() == digest for name, digest in hashes.items()),
            "Trial files changed before comparison finished")
    return dict(schema="bolt.transfer10/1", controls_only=controls, cases=ORDER, files=hashes, outcomes=outcomes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="Folder of the five arms' JSONL records")
    parser.add_argument("--controls", action="store_true", help="Check the eight preflights only")
    parser.add_argument("--check", action="store_true", help="Compare all outcomes with the recorded outcomes.json")
    args = parser.parse_args()
    if args.check and args.controls:
        parser.error("--check requires all five inference results")
    try:
        record = json.dumps(compare(args.folder, args.controls), sort_keys=True, indent=2)
        if args.check:
            require(data(args.folder / "outcomes.json") == (record + "\n").encode("utf-8"), "Changed outcome report")
            print("Confirmed all 13 captures and all 40 CPU delivery grades")
        else:
            print(record)
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
