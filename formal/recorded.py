"""Project only enum labels and bounded counts into TLA+. Never evaluate receipt text."""
from pathlib import Path
import json
import re

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"
SAMPLES = (
    "first-session/session-ask-1.jsonl",
    "first-session/session-fix-1.jsonl",
    "first-session/recheck.jsonl",
    "mcp-session/responses.jsonl",
    "test-files/py.jsonl", "test-files/js.jsonl", "test-files/ts.jsonl",
    "release/web-session.jsonl", "release/web-recheck.jsonl", "release/harness-ask.jsonl",
    "release/python-fix.jsonl", "release/python-recheck.jsonl",
    "release/js-check.jsonl", "release/ts-check.jsonl",
    "optimization/harness-ask.jsonl", "optimization/syncs/control.jsonl",
    "optimization/syncs/candidate.jsonl", "optimization/lanes/agent.jsonl",
    "optimization/lanes/checks/scripted.jsonl", "optimization/lanes/checks/correct.jsonl",
)

def require(value, message):
    if not value:
        raise ValueError(message)

def read(path):
    require(path.stat().st_size < 384 * 1024, "oversized record")
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    if path.name == "responses.jsonl":
        return [item for response in rows if "content" in response.get("result", {})
                for item in json.loads(response["result"]["content"][0]["text"])["events"]]
    return rows

def project(events):
    require(events and events[0]["event"] == "plan" and events[-1]["event"] == "terminal", "incomplete run")
    task = events[0]["task"]
    mode = events[0]["intent"]
    require(mode in ("ask", "fix", "check"), "unsupported mode")
    contract = events[0]["contract"]
    base = current = events[0]["base"]
    require(re.fullmatch("[a-f0-9]{64}", base), "bad base ID")
    refs = set()
    steps = []
    decisions = edits = checks = 0
    matched = None
    for i, event in enumerate(events):
        require(event["task"] == task and event["seq"] == i + 1 and event["schema"] == "bolt.event/1",
                "event identity mismatch")
        kind = event["event"]
        if kind == "plan":
            require(i == 0, "duplicate plan")
        elif kind == "decision_required":
            decisions += 1
            require(event["turn"] == decisions and event["revision"] == current, "decision out of order")
            # Public request/response only. Intent persistence is exercised separately.
            steps.extend(("reserve", "dispatch", "receive"))
        elif kind == "observation":
            require(event["base"] == f"r{edits}", "observation on a different revision")
            if event["op"] == "inspect":
                refs.add(event["result"]["span"])
                steps.append("inspect")
            else:
                require(event["op"] == "change" and event["result"]["revision"] == current,
                        "unexpected tool result")
                if event["result"].get("fresh"):
                    require(steps[-1] == "bad", "orphan refresh")
                    steps[-1] = "refreshed"
                    refs.update(item["span"] for item in event["result"]["fresh"])
        elif kind == "progress":
            operation = event["operation"]
            item = event["data"]
            if operation == "change":
                require(item["revision"] != current and re.fullmatch("[a-f0-9]{64}", item["revision"]), "unsealed change")
                refs.clear()
                current = item["revision"]
                edits += 1
                if mode != "check":
                    steps.append("edit")
            elif operation == "evidence":
                require(item["revision"] == current and item["contract"] == contract["id"], "stale observation")
                require(item["skips"] == 0 and item["total"] >= 2, "incomplete checks")
                checks += 1
                if item["baseline"]:
                    require(item["passed"] == item["total"] and not item["failures"] and current == base, "wrong baseline")
                    steps.append("baseline")
                else:
                    require(item["passed"] + len(item["failures"]) == item["total"], "invalid check count")
                    steps.append("bad" if item["failures"] else "good")
                matched = item
            else:
                require(operation in ("candidate", "baseline") and item["revision"] == current, "unexpected progress")
        elif kind == "patch":
            require(edits and event["more"] is False, "unsupported patch stream")
        elif kind == "terminal":
            require(i == len(events)-1 and event["exit"] == 0, "early or unsuccessful delivery")
            receipt = event["receipt"]
            usage = receipt["usage"]
            require(receipt["task"] == task and receipt["base"] == base and not receipt["unresolved_effects"]
                    and not receipt["host_changes"] and receipt["status"] == event["status"], "unsettled receipt")
            require((decisions, edits, checks) == (usage["decisions"], usage["edits"], usage["checks"]), "usage mismatch")
            if mode == "ask":
                require(receipt["references"] and refs and not edits and not checks, "missing citation")
                steps.append("finish")
            else:
                require(receipt["candidate"] == current and receipt["after"] == matched and current != base, "wrong candidate")
            steps.extend(("prepare", "deliver"))
        else:
            raise ValueError("unknown event")
    verdict = events[-1]["status"]
    require(verdict in ("verified", "answered") and 0 <= decisions <= 5 and 0 <= edits <= 2, "outside modeled bounds")
    return dict(mode=mode, verdict=verdict, decisions=decisions, edits=edits, steps=steps)

def recorded():
    lines = []
    for name in SAMPLES:
        run = project(read(EVIDENCE / name))
        steps = ", ".join(json.dumps(step) for step in run["steps"])
        lines.append('[mode |-> "{mode}", verdict |-> "{verdict}", decisions |-> {decisions}, '
                     'edits |-> {edits}, steps |-> <<'.format(**run) + steps + ">>]")
    rows = ",\n    ".join(lines)
    return f"---- MODULE Recorded ----\nRecordedRuns == <<\n    {rows}\n>>\n====\n"

if __name__ == "__main__":
    print(recorded())
