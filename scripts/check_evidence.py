#!/usr/bin/env python3
"""Audit the bundled development records. Does not run Bolt, a model or project code."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT/"evidence"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(domain, *chunks):
    h = hashlib.sha256()
    for data in (domain.encode("utf-8"), *chunks):
        h.update(len(data).to_bytes(8, "little"))
        h.update(data)
    return h.hexdigest()


def events(name, status, code):
    lines = (EVIDENCE/name).read_text(encoding="utf-8").splitlines()
    rows = list(map(json.loads, lines))
    require(rows and all(r["schema"] == "bolt.event/1" and r["seq"] == i+1
                         and (r["event"] == "terminal") == (i+1 == len(rows))
                         and r["task"] == rows[0]["task"] for i, r in enumerate(rows)), "Invalid stream "+name)
    r = rows[-1]
    require(r["status"] == status and r["exit"] == code, "Unexpected status "+name)
    return rows


def verified(name, decisions, cases):
    rows = events(name, "verified", 0)
    plan, r = rows[0], rows[-1]["receipt"]
    require(r["schema"] == "bolt.receipt/1" and r["status"] == "verified"
            and r["task"] == plan["task"] and r["checker"] == plan["checker"]
            and r["contract"] == plan["contract"]["id"] and r["base"] == plan["base"]
            and r["base"] != r["candidate"] and r["patch_bytes"] > 0
            and not r["reasons"] and not r["unresolved_effects"] and not r["host_changes"],
            "Unsettled or mismatched result "+name)
    require(r["usage"]["codex_invocations"] == 0 and r["usage"]["api_key_calls"] == 0
            and r["usage"]["decisions"] == decisions == sum(e["event"] == "decision_required" for e in rows)
            and r["usage"]["guest_attempts"] == r["usage"]["checks"] == 2
            and r["usage"]["edits"] == 1, "Unexpected usage "+name)
    checks = [e["data"] for e in rows if e.get("operation") == "evidence"]
    require(checks == [r["before"], r["after"]], "Evidence order "+name)
    for before, check in zip((True, False), checks):
        rev = r["base"] if before else r["candidate"]
        require(check["baseline"] is before and check["revision"] == rev
                and check["contract"] == r["contract"] and check["skips"] == 0
                and check["passed"] == check["total"] == cases and not check["failures"],
                "Stale or incomplete observations "+name)
    return r


def bundle(name, receipt=None):
    folder = EVIDENCE/name
    base, patch, proof = [(folder/filename).read_bytes() for filename in ("base.json","change.patch","receipt.json")]
    require((folder/"COMPLETE").read_bytes() == digest("bolt.export/1", base, patch, proof).encode(),
            "Export integrity failed "+name)
    info = json.loads(proof)
    require(info["status"] == "verified" and info["patch_bytes"] == len(patch) and
            info["patch_digest"] == digest("bolt.patch/1", json.dumps(patch.decode(), ensure_ascii=False).encode()),
            "Wrong patch digest "+name)
    if receipt:
        require(receipt == info, "Export does not describe the delivered receipt "+name)


def main():
    for name in ("first-session/checkout-patch", "mcp-session/catalog-patch"):
        bundle(name)
    web = verified("release/web-session.jsonl", 2, 3)
    bundle("release/web-patch", web)
    other = verified("release/web-recheck.jsonl", 0, 5)
    require(web["candidate"] == other["candidate"] and web["base"] == other["base"]
            and web["patch_digest"] == other["patch_digest"] and web["contract"] != other["contract"],
            "Independent cases must address the same private patch")
    print("JavaScript repair, independent checks and historical exports matched")

    opened = events("recovery/create-timeout.jsonl", "unresolved", 6)[-1]
    pending, = opened["receipt"]["unresolved_effects"]
    require(opened["receipt"]["candidate"] == web["candidate"] and opened["receipt"]["after"] is None,
            "Interrupted check must have no candidate grade")
    for name in ("preview", "wrong"):
        rows = events("recovery/"+name+".jsonl", "unresolved", 6)
        require(rows[0]["data"]["effect"] == pending and not rows[0]["data"]["started"], "Invalid recovery preview")
    cleanup = events("recovery/applied.jsonl", "answered", 0)[-1]
    replay = events("recovery/replay.jsonl", "answered", 0)[-1]
    require(opened["task"] == cleanup["task"] == replay["task"] and cleanup["result"] == replay["result"]
            and cleanup["result"]["effect"] == pending and cleanup["result"]["resolution"] == "unused_guest_absent"
            and not cleanup["result"]["verified"] and not cleanup["result"]["retried"], "Wrong cleanup")
    exhausted = events("recovery/python-wall-limit.jsonl", "exhausted", 3)[-1]["receipt"]
    require(exhausted["usage"]["decisions"] == 0 and exhausted["candidate"] is None
            and exhausted["after"] is None and not exhausted["unresolved_effects"], "Unexpected action after timeout")
    print("Guest timeout and lost acknowledgement both withheld the verdict")

    ask = events("release/harness-ask.jsonl", "answered", 0)[-1]["receipt"]
    allowed = {"src/guest.rs", "src/agent.rs", "src/store/recovery.rs"}
    require(not ask["host_changes"] and ask["usage"]["guest_attempts"] == ask["usage"]["edits"] == 0
            and {x["path"] for x in ask["references"]} == allowed, "Investigation scope mismatch")
    for ref in ask["references"]:
        data = (ROOT/ref["path"]).read_bytes()
        require(ref["revision"] == ask["base"] and ref["content"] == digest("bolt.span/1", data[ref["from"]:ref["to"]])
                and ref["line"] == data[:ref["from"]].count(b"\n")+1, "Citation mismatch")
    print("All three Rust citations matched the packaged source bytes")


if __name__ == "__main__":
    main()
