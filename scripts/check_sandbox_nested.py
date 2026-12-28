#!/usr/bin/env python3
"""Run opened scripts from three branches of a private tree through the real terminal."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import check_sandbox as chat
from check_sandbox import require
from check_sandbox_streams import submit

PROJECT = "project/apps/store"
PAIR = '@./bill.mjs @"../../packages/Core Kit/fees.mjs"'
BEFORE = "Run " + PAIR
EDIT = "Increase the fee by 35 and test " + PAIR
BACK = 'Run @"../../packages/Core Kit/total.ts" with @./values.ts'
DEEP = "Run @../../../other/verify.py with @./rates.py"
AGAIN = "Recheck " + PAIR
CASES = {
    BEFORE: (".", "node", "bill.mjs", "total 2950"),
    EDIT: (".", "node", "bill.mjs", "total 2985"),
    BACK: ("../../packages/Core Kit", "node", "total.ts", "base 840"),
    DEEP: ("../../../other", "python3", "verify.py", "rate 41"),
    AGAIN: (".", "node", "bill.mjs", "total 2985"),
}
REJECT = {
    "Missing import @./bill.mjs": ("../../packages/Core Kit", "node", "fees.mjs"),
    "Above all copies " + PAIR: ("../../../project/apps/store", "node", "bill.mjs"),
    "Backtrack " + PAIR: ("../../packages/../apps/store", "node", "bill.mjs"),
    "Wrong script " + PAIR: (".", "node", "../../packages/Core Kit/fees.mjs"),
    "Unopened neighbor " + PAIR: ("../../packages/Core Kit", "node", "total.ts"),
}

SOURCES = {
    PROJECT + "/bill.mjs": (
        "import {fee} from '../../packages/Core Kit/fees.mjs';\n"
        "import {existsSync} from 'node:fs';\n"
        "if (process.cwd() !== '/src/apps/store' || existsSync('values.ts') || "
        "existsSync('../../packages/Core Kit/total.ts') || existsSync('/src/folder1')) process.exit(11);\n"
        "console.log('total', 2400 + fee);\n"
    ),
    "project/packages/Core Kit/fees.mjs": chat.JS_SOURCE,
    "project/packages/Core Kit/total.ts": (
        "import {price} from '../../apps/store/values.ts';\n"
        "import {existsSync} from 'node:fs';\n"
        "if (process.cwd() !== '/src/packages/Core Kit' || existsSync('fees.mjs') || "
        "existsSync('../../apps/store/bill.mjs')) process.exit(12);\n"
        "console.log('base', price);\n"
    ),
    PROJECT + "/values.ts": "export const price: number = 840;\n",
    PROJECT + "/rates.py": "RATE = 41\n",
    "other/verify.py": (
        "from pathlib import Path\n"
        "from project.apps.store.rates import RATE\n"
        "assert Path.cwd().as_posix() == '/src/other'\n"
        "assert not Path('rate.py').exists() and not Path('.env').exists()\n"
        "assert not Path('../project/packages').exists()\n"
        "print('rate', RATE)\n"
    ),
}


def decide(context, root):
    access, recent, goal = context["permissions"], context["recent"], context["goal"]
    require(access.get("sandboxed") is True and access["private_edits"] is True
            and access["host_commands"] is False and access["project_edits"] is False
            and context["project"] == str(root / PROJECT) and recent and recent[0]["op"] == "inspect",
            "Missing Sandboxed input")
    if goal in REJECT:
        require(len(recent) == 1 or len(recent) == 2 and recent[-1]["result"].get("rejected"),
                "A refused script produced a result")
        return chat.tool("sandbox", *REJECT[goal])
    cwd, interpreter, script, expected = CASES[goal]
    if goal in (BEFORE, EDIT, AGAIN):
        bill, fee = recent[0]["result"]["ranges"]
        require(bill["copy"] == "project/bill.mjs" and fee["copy"] == "folder1/fees.mjs"
                and fee["text"] == (chat.JS_SOURCE.replace("550", "585") if goal == AGAIN else chat.JS_SOURCE),
                "Lost the stable private name or previous edit")
        if goal == EDIT and len(recent) == 1:
            return dict(op="change", base=context["base"], edits=[dict(span=fee["span"], old="550", new="585")])
    if recent[-1]["op"] != "run" or recent[-1]["result"].get("rejected"):
        return chat.tool("sandbox", cwd, interpreter, script)
    result = recent[-1]["result"]
    require(result.get("sandboxed") and result["verified"] is False and result["code"] == 0
            and result["stdout"] == expected + "\n" and result["stderr"] == "",
            f"Incorrect nested observation {result!r}")
    return chat.reply("Observed " + expected + ".")


def verify(binary, root, env, guest, *, prior):
    for name, body in SOURCES.items():
        path = root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x") as output:
            output.write(body)

    def snapshot():
        return {p: (chat.sha(p), p.stat().st_ino, p.stat().st_mode, p.stat().st_mtime_ns)
                for folder in ("project", "other") for p in (root/folder).rglob("*") if p.is_file()}

    initial = snapshot()
    state, results, draft = root/"state", [], None
    probe = [BEFORE, BACK, DEEP] if prior else list(CASES) if guest else []
    with chat.terminal(binary, root, env, "--base", root/PROJECT) as terminal:
        chat.authorize(terminal, "s")
        for goal in [*REJECT, *probe]:
            old, n = set(state.glob("*.bolt")), len(chat.records(root))
            text = submit(terminal, goal)
            added = set(state.glob("*.bolt")) - old
            require(len(added) == 1, f"No unique receipt for {goal}: {text[-260:]}")
            task = added.pop()
            rc, item, _ = chat.receipt(binary, root, task.stem)
            report = item["sandboxed"]
            ops = [r["operation"] for r in chat.records(root)[n:]]
            require(rc == item["exit"] and item["host_changes"] is False and not item["unresolved_effects"]
                    and report["verified"] is False and item["usage"]["checks"] == 0 and snapshot() == initial,
                    f"Host change or incorrect verdict for {goal}")
            if goal in REJECT or prior:
                require(rc in (2, 5) and ops in (["run"], ["run", "run"]) and report["guest_attempts"] == 0
                        and not report["private_edits"] and not report["script_exits"],
                        f"Unexpected dispatch for {goal}: {rc} {ops} {text[-260:]}")
            else:
                expect = (["change"] if goal == EDIT else []) + ["run", "finish"]
                require(rc == 5 and ops == expect and item["runner"] and report["guest_attempts"] == 1
                        and report["script_exits"] == [0] and ("Observed " + CASES[goal][-1] + ".") in text,
                        f"Missing observation for {goal}: {rc} {ops} {text[-260:]}")
                if goal == EDIT:
                    require(report["private_edits"] == report["changed_files"] == 1, "No private fee edit")
                    draft = task.stem
                elif draft:
                    require(report["prior"]["task"] == draft, "Draft lost between launches")
            results.append(dict(goal=goal, exit=rc, calls=ops, guest_attempts=report["guest_attempts"],
                                script_exits=report["script_exits"], verified=False, host_changes=False,
                                stdout=CASES[goal][-1] if report["guest_attempts"] else None,
                                image=item.get("runner")))
    require(len({r["key"] for r in chat.records(root)}) == 1, "Local cache scope changed")
    drivers = {name: chat.sha(HERE.with_name(name)) for name in ("check_sandbox.py", "check_sandbox_streams.py")}
    return dict(cases=results, drivers=drivers, checker=item["checker"], tasks=len(results), guest=guest,
                prior=prior, decisions=len(chat.records(root)))


if __name__ == "__main__":
    chat.HERE = HERE
    if sys.argv[1:2] == ["--fixture"]:
        chat.decide = decide
        chat.fixture(Path(sys.argv[2]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("binary", type=Path)
        form = parser.add_mutually_exclusive_group()
        form.add_argument("--guest", action="store_true", help="Include five real private guest executions")
        form.add_argument("--prior", action="store_true", help="Require the alpha.11 refusals of all three layouts")
        args = parser.parse_args()
        data = chat.run(args.binary.resolve(strict=True), args.guest,
                        check=lambda *params: verify(*params, prior=args.prior))
        print(json.dumps(data, indent=2, sort_keys=True))
