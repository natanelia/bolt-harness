#!/usr/bin/env python3
"""Exercise sibling imports in the real chat UI with a scripted local peer."""
import argparse
import json
import os
from pathlib import Path
import select
import sys
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import check_sandbox as case
from check_sandbox import START, AT_INPUT, authorize, lines, records, reply, require, terminal, tool

BILL = 'Test @./bill.mjs with @"../Cart Library/fees.mjs" increased by 35'
OTHER = 'Run @"../Cart Library/label.ts" with @./values.ts'
REPORT = 'Run @./rates/print.py against @../other/rate.py'
EXAMPLES = {
    BILL: (".", "node", "bill.mjs", "total 2985"),
    OTHER: ("../Cart Library", "node", "label.ts", "sale 840"),
    REPORT: ("./rates", "python3", "print.py", "rate 40"),
}
# All paths are relative to a new throwaway fixture. The peer has no host command tool.
DENY = {
    "Missing script @./bill.mjs": (".", "node", "cart.mjs"),
    "Wrong folder @./bill.mjs": ("../Cart Library", "node", "bill.mjs"),
    "Above parent @./bill.mjs": ("../../project", "node", "bill.mjs"),
    "Cross folder argument @./bill.mjs": ("./rates", "node", "../bill.mjs"),
    "Clashing name @./bill.mjs @./project/bill.mjs": (".", "node", "project/bill.mjs"),
}


def decide(ctx, root):
    access, goal = ctx["permissions"], ctx["goal"]
    recent = ctx["recent"]
    require(access.get("sandboxed") and access["private_edits"] and not access["host_commands"]
            and ctx["project"] == str(root / "project") and recent and recent[0]["op"] == "inspect",
            "Missing sandbox guard or explicit selection")
    if goal in DENY:
        require(len(recent) == 1 or len(recent) == 2 and recent[-1]["result"].get("rejected"),
                "Unexpected observation after an invalid request")
        return tool("sandbox", *DENY[goal])
    cwd, interpreter, script, expected = EXAMPLES[goal]
    left, right = recent[0]["result"]["ranges"]
    if goal == BILL and len(recent) == 1:
        require(right["text"] == case.JS_SOURCE and right["copy"] == "folder1/fees.mjs"
                and left["copy"] == "project/bill.mjs", "Changed private names")
        return dict(op="change", base=ctx["base"], edits=[dict(span=right["span"], old="550", new="585")])
    if recent[-1]["op"] != "run":
        if goal == BILL:
            require(recent[-1]["result"]["changed"] == ["folder1/fees.mjs"], "Wrong edit")
        return tool("sandbox", cwd, interpreter, script)
    result = recent[-1]["result"]
    require(result.get("sandboxed") and result["verified"] is False and result["code"] == 0
            and result["stdout"] == expected + "\n" and result["stderr"] == "",
            f"Unexpected guest result {result!r}")
    return reply("Observed " + expected + ".")


def files(root):
    sources = {
        "project/bill.mjs": (
            "import {fee} from '../Cart Library/fees.mjs';\n"
            "import {existsSync} from 'node:fs';\n"
            "if (existsSync('../folder1/fees.mjs') || existsSync('../Cart Library/label.ts') "
            "|| existsSync('total.py')) process.exit(11);\n"
            "console.log('total', 2400 + fee);\n"
        ),
        "project/project/bill.mjs": "process.exit(12);\n",
        "project/values.ts": "export const price: number = 840;\n",
        "Cart Library/label.ts": (
            "import {price} from '../project/values.ts';\n"
            "import {existsSync} from 'node:fs';\n"
            "if (existsSync('fees.mjs') || existsSync('../project/bill.mjs')) process.exit(13);\n"
            "console.log('sale', price);\n"
        ),
        "project/rates/print.py": (
            "from pathlib import Path\n"
            "from other.rate import RATE\n"
            "assert Path.cwd().as_posix() == '/src/project/rates'\n"
            "assert not Path('../../folder1').exists() and not Path('../../other/.env').exists()\n"
            "print('rate', RATE)\n"
        ),
    }
    for name, body in sources.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)

    def snapshot():
        return {str(path.relative_to(root)): (path.read_bytes(), path.stat().st_ino, path.stat().st_mode,
                                             path.stat().st_mtime_ns)
                for folder in ["project", "other", "Cart Library"] for path in (root / folder).rglob("*")
                if path.is_file()}

    return snapshot


def verify(binary, root, env, guest):
    snapshot = files(root)
    before = snapshot()
    state, results = root / "state", []
    prior = None
    with terminal(binary, root, env) as chat:
        authorize(chat, "s")
        for goal in [*DENY, *(EXAMPLES if guest else ())]:
            old, calls = set(state.glob("*.bolt")), len(records(root))
            os.write(chat.fd, b"\x15" + os.fsencode(goal) + b"\r")
            buf = bytearray()
            deadline = time.monotonic() + (130 if goal in EXAMPLES else 12)
            while not (START in buf and AT_INPUT.search(buf)):
                require(len(buf) < 128 * 1024 and select.select([chat.fd], [], [], max(0, deadline - time.monotonic()))[0],
                        f"Timed out on {goal!r} {buf[-350:]!r}")
                chunk = os.read(chat.fd, 8192)
                require(chunk, "Terminal disconnected")
                buf.extend(chunk)
            added = set(state.glob("*.bolt")) - old
            text = "\n".join(lines(buf))
            require(len(added) == 1, f"Missing receipt for {goal!r} {text[-540:]}")
            tid = added.pop().stem
            rc, record, _ = case.receipt(binary, root, tid)
            report = record["sandboxed"]
            ops = [item["operation"] for item in records(root)[calls:]]
            require(record["exit"] == rc and not record["unresolved_effects"]
                    and record["host_changes"] is False and report["verified"] is False
                    and record["usage"]["checks"] == 0 and snapshot() == before, "Incorrect claim or host change")
            if goal in DENY:
                require(rc in {2, 5} and ops in (["run"], ["run", "run"]) and report["guest_attempts"] == 0
                        and not report["private_edits"] and not report["script_exits"],
                        f"Unexpected dispatch for {goal!r} {ops} {text[-540:]}")
            else:
                expected = EXAMPLES[goal][3]
                require(rc == 5 and ("Observed " + expected + ".") in text and record["runner"]
                        and report["guest_attempts"] == 1 and report["script_exits"] == [0]
                        and ops == (["change"] if goal == BILL else []) + ["run", "finish"],
                        f"Missing observation for {goal!r} {ops} {text[-540:]}")
                if goal == BILL:
                    require(report["private_edits"] == report["changed_files"] == 1, "Lost private draft")
                    prior = tid
                if goal == OTHER:
                    require(report["prior"]["task"] == prior, "Prior draft was absent during omission test")
            results.append(dict(case=goal, exit=rc, calls=ops, guest_attempts=report["guest_attempts"],
                                script_exits=report["script_exits"], verified=False, host_changes=False,
                                guest_profile=record.get("guest_profile"), image=record.get("runner")))
    return dict(guest=guest, tasks=len(results), driver_peer=case.sha(HERE.parent / "check_sandbox.py"),
                checker=record["checker"], cases=results, decisions=len(records(root)))


if __name__ == "__main__":
    case.HERE = HERE
    if sys.argv[1:2] == ["--fixture"]:
        case.decide = decide
        case.fixture(Path(sys.argv[2]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("binary", type=Path)
        parser.add_argument("--guest", action="store_true")
        args = parser.parse_args()
        print(json.dumps(case.run(args.binary.resolve(strict=True), args.guest, check=verify),
                         indent=2, sort_keys=True))
