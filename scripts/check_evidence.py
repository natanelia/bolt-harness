#!/usr/bin/env python3
"""Audit the bundled development records. Does not run Bolt, a model or project code."""
import gzip
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT/"evidence"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def alpha4_inputs():
    """Historical controller and two pilot test inputs, retained as data only."""
    raw = (EVIDENCE/"optimization/alpha4-inputs.json.gz").read_bytes()
    require(hashlib.sha256(raw).hexdigest() ==
            "f1e8d40d5d873d4f4e6a69c996b4f891c7b5e35369f99340efe89f764e7f9683",
            "Historical build inputs changed")
    return {k: v.encode("utf-8") for k, v in json.loads(gzip.decompress(raw)).items()}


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

    historical = alpha4_inputs()
    investigations = {}
    for folder in ("release", "optimization"):
        rows = events(folder+"/harness-ask.jsonl", "answered", 0)
        ask = investigations[folder] = rows[-1]["receipt"]
        allowed = {"src/guest.rs", "src/agent.rs", "src/store/recovery.rs"}
        require(not ask["host_changes"] and ask["usage"]["guest_attempts"] == ask["usage"]["edits"] == 0
                and {x["path"] for x in ask["references"]} == allowed, "Investigation scope mismatch")
        spans = [r["result"] for r in rows if r["event"] == "observation" and r["op"] == "inspect"]
        require(len(spans) == len(ask["references"]) == len(allowed), "Missing cited source")
        for seen, ref in zip(spans, ask["references"]):
            data = seen["text"].encode("utf-8")
            require(ref["revision"] == ask["base"] and ref["content"] == digest("bolt.span/1", data)
                    and ref["path"] == seen["path"] and ref["line"] == seen["start"]
                    and ref["to"]-ref["from"] == len(data) and not seen["editable"], "Citation mismatch")
            if folder == "optimization":
                source = historical[ref["path"]]
                require(source[ref["from"]:ref["to"]] == data and
                        source[:ref["from"]].count(b"\n")+1 == ref["line"], "Source drift")
    print("Historical citations matched their spans and the frozen alpha.4 source")

    fix = verified("release/python-fix.jsonl", 3, 4)
    bundle("release/python-patch", fix)
    reference = verified("release/python-recheck.jsonl", 0, 5)
    trace = events("release/python-trace.jsonl", "verified", 0)
    require(trace[-1]["receipt"] == fix and fix["contract"] != reference["contract"]
            and fix["base"] == reference["base"] and fix["candidate"] == reference["candidate"]
            and fix["patch_digest"] == reference["patch_digest"]
            and all(fix[k] == exhausted[k] for k in ["base","checker","contract","limits","scope"]),
            "Python delivery or setup mismatch")
    js = verified("release/js-check.jsonl", 0, 3)
    ts = verified("release/ts-check.jsonl", 0, 3)
    catalog = json.loads((EVIDENCE/"mcp-session/catalog-patch/receipt.json").read_bytes())
    require(js["candidate"] == web["candidate"] and ts["patch_digest"] == catalog["patch_digest"]
            and all(x["checker"] == fix["checker"] for x in [reference, js, ts, investigations["release"]]),
            "Final release differs across routes")
    print("Release Python, JavaScript and TypeScript checks matched the selected patch bytes")

    records = list(map(json.loads,(EVIDENCE/"platforms/builds.jsonl").read_text().splitlines()))[1:]
    builds = {x["label"]:x["sha256"] for x in records}
    require(len(builds)==len(records)==6, "Missing target")
    for label, sha in builds.items():
        if label.startswith("macos-"):
            continue
        data=(EVIDENCE/"platforms"/(label+".txt")).read_text(encoding="utf-8")
        require(sha in data and "BOLT-PORTABLE-PASS" in data, "Unmatched smoke report "+label)
    native=json.loads((EVIDENCE/"platforms/native-linux.json").read_bytes())
    raw=list(map(json.loads,(EVIDENCE/"release/cli-runs.jsonl").read_text().splitlines()))
    require(raw[0]["sha256"] == native["binary_sha256"] == builds["linux-x86_64"]
            and len(raw)==204 and len(native["passed"])==11, "Wrong host report")
    for pair in range(101):
        first, second=raw[2*pair+1:2*pair+3]
        require(first["pair"]==second["pair"]==pair and first["revision"]==second["revision"]
                and first["checks"]==second["checks"]==3 and
                {r["condition"]:r["decisions"] for r in (first,second)}=={"explicit_read":4,"fresh_handle":3},
                "Damaged pair")
    for condition, stat in raw[-1]["summary"].items():
        values=sorted(r["process_us"] for r in raw[1:-1] if r["condition"]==condition and not r["warmup"])
        require(len(values)==stat["n"]==100 and values[49]==stat["p50_us"] and values[94]==stat["p95_us"],
                "Incorrect timing summary")
    interop=json.loads((EVIDENCE/"release/codex-client.json").read_bytes())
    require(interop["binary_sha256"] == builds["linux-x86_64"] and interop["checker"] == fix["checker"]
            and not interop["inference_requested"] and not interop["credentials_supplied"]
            and interop["sequence"] == ["bolt_start","bolt_inspect","bolt_change","bolt_change"]
            and interop["first_failure"] == ["unit"] and interop["task_status"] == "verified"
            and not interop["checkout_changed"], "Unexpected Codex session")
    print("All four runtime reports, Codex client and 100 timed pairs matched the build capture")


if __name__ == "__main__":
    main()
