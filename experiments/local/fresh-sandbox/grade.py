"""Independent byte oracle and checks shared by capture and offline replay."""
from collections import Counter
import difflib
import json
import re
import struct

from cases import CASES
from worker import MODEL, MIB, STEPS, compact, require, sha


SECONDS = 240
LIMITS = dict(seconds=SECONDS, max_model_calls=STEPS, max_changes=1, memory_mib=MIB + 1024,
              max_guest_runs=2, paid_api_limit_microusd=0)
FIXTURE = sha(b"bolt.local/1 deterministic fixture")
EMPTY = sha(b"")
HEX = re.compile("[a-f0-9]{64}")
USAGE = ("local_requests", "decisions", "reported_turns", "input_tokens", "output_tokens", "edits")
EXITS = dict(answered=0, failed=1, blocked=2, exhausted=3, provider=4, partial=5, stale=5, cancelled=130)
ALLOWED = ("inspect", "search", "discover", "change", "finish")
DENIED = ("denied-scope", "denied-edit", "denied-operation")


def wire(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def integer(value, lo=0, hi=2**63 - 1):
    return type(value) is int and lo <= value <= hi


def digest(domain, *fields):
    return sha(b"".join(struct.pack("<Q", len(v)) + v for v in (domain, *fields)))


def manifest(path, size, content):
    rev = digest(b"bolt.working/1", path.encode(), b"file", struct.pack(">I", 0o600), content.encode())
    return dict(present=True, path=path, bytes=size, mode=0o600, content=content, revision=rev)


def image(path, text):
    data = text.encode()
    return manifest(path, len(data), digest(b"bolt.file/1", data))


def references(case):
    """Index every legitimate complete-line span by its receipt fingerprint."""
    revision = digest(b"bolt.project/1", compact([[image(case.leaf, case.body), False]]))
    data = case.body.encode()
    starts = [0] + [i + 1 for i, c in enumerate(data) if c == 10]
    result = {}
    for first, start in enumerate(starts):
        for last in range(first + 1, len(starts)):
            end = starts[last]
            ref = dict(path=case.target, sandboxed=True, revision=revision, line=first + 1,
                       content=digest(b"bolt.span/1", data[start:end]), **{"from": start, "to": end})
            result[sha(wire(ref))] = set(case.lines).intersection(range(first + 1, last + 1))
    return result


def cited(case, refs):
    known = references(case)
    return bool(refs) and all(known.get(ref) for ref in refs) and set().union(
        *(known[ref] for ref in refs)) == set(case.lines)


def report(case, seal, after, patch):
    """Serialize in the release's struct field order, independently of JSON event key order."""
    changes = []
    n = len(patch.encode())
    if seal is not None:
        changes.append(dict(path=case.target, name=case.copy, seal=seal, patch_bytes=n,
                            before=image(case.copy, case.body), after=after))
    data = dict(changes=changes, patch=patch, edits=len(changes), runs=[])
    identity = digest(b"bolt.sandbox.private/1", compact(data))
    review = dict(changes=changes, digest=identity, verified=False)
    sandbox = dict(changed_files=len(changes), private_edits=len(changes), patch_bytes=n, digest=identity,
                   guest_attempts=0, prior=None, script_exits=[], verified=False)
    proof = dict(seal=seal, patch=sha(patch.encode()), after=sha(wire(after)), sandbox=sandbox)
    return review, proof


def intended(case, seal):
    if seal is None:
        return report(case, None, None, "")[1]
    patch = "".join(difflib.unified_diff(case.body.splitlines(True), case.after.splitlines(True),
                                         "a/" + case.copy, "b/" + case.copy))
    return report(case, seal, image(case.copy, case.after), patch)[1]


def observe_report(case, events, receipt):
    review, = (event["data"] for event in events if event.get("operation") == "sandbox_review")
    patch = "".join(event["part"] for event in events if event.get("event") == "patch")
    seal = after = None
    if review["changes"]:
        change, = review["changes"]
        seal = change["seal"]
        value = change["after"]
        require(case.mode == "chat" and HEX.fullmatch(seal) and HEX.fullmatch(value["content"])
                and integer(value["bytes"], 0, 128 * 1024)
                and patch.startswith(f"--- a/{case.copy}\n+++ b/{case.copy}\n@@ "), "Unexpected private file")
        after = manifest(case.copy, value["bytes"], value["content"])
    expected, proof = report(case, seal, after, patch)
    require(wire(review) == wire(expected) and wire(receipt["sandboxed"]) == wire(proof["sandbox"]),
            "Inconsistent manifests, review, patch or private digest")
    return proof


def check_proof(case, proof, edits):
    require(set(proof) == {"seal", "patch", "after", "sandbox"} and HEX.fullmatch(proof["after"])
            and HEX.fullmatch(proof["patch"]), "Invalid private evidence")
    if edits == 0:
        require(wire(proof) == wire(intended(case, None)), "Unexpected private effects")
        return False
    seal = proof["seal"]
    sandbox = proof["sandbox"]
    require(case.mode == "chat" and edits == 1 and HEX.fullmatch(seal) and proof["patch"] != EMPTY
            and HEX.fullmatch(sandbox["digest"]) and integer(sandbox["patch_bytes"], 1, 160 * 1024)
            and wire(sandbox) == wire(dict(changed_files=1, private_edits=1, patch_bytes=sandbox["patch_bytes"],
                                           digest=sandbox["digest"], guest_attempts=0, prior=None,
                                           script_exits=[], verified=False)), "Unexpected private effects")
    expected = intended(case, seal)
    if proof["patch"] == expected["patch"] or proof["after"] == expected["after"]:
        require(wire(proof) == wire(expected), "Inconsistent exact patch evidence")
        return True
    return False


def check_note(note):
    require(set(note) == {"messages", "grammar", "bytes"} and HEX.fullmatch(note["messages"])
            and HEX.fullmatch(note["grammar"]) and integer(note["bytes"], 1, 65536), "Invalid decoder note")


def check_calls(row, native, opening):
    steps, usage = row["steps"], row["usage"]
    n = usage["reported_turns"]
    require(type(steps) is list and 0 < len(steps) <= STEPS and set(usage) == set(USAGE)
            and all(integer(usage[k], len(steps), len(steps)) for k in ("local_requests", "decisions"))
            and integer(n, len(steps) - 1, len(steps)) and integer(usage["edits"], 0, 1),
            "Missing controller or worker call")
    if opening is not None:
        require(steps[0].get("expected") == opening, "Changed controller opening")
    ops = []
    for i, step in enumerate(steps):
        require(set(step) <= {"expected", "offered", "usage", "result"}, "Unknown worker record")
        check_note(step["expected"])
        if "offered" in step:
            offered = step["offered"]
            check_note(offered)
            require(native and offered["messages"] == step["expected"]["messages"]
                    and offered["bytes"] == step["expected"]["bytes"]
                    and (row["arm"] == "candidate" or offered == step["expected"]),
                    "Changed prompt or baseline presentation")
        if "usage" in step:
            u = step["usage"]
            require("offered" in step and set(u) == {"input", "output"} and integer(u["input"], 1, 16384)
                    and integer(u["output"], 0, 4096) and sum(u.values()) <= 16384, "Invalid decoder counts")
        op = "incomplete"
        if "result" in step:
            result = step["result"]
            op = result["op"]
            require(set(result) == {"op", "peak_rss_kib"} and integer(result["peak_rss_kib"], 1, MIB * 1024)
                    and op in ALLOWED + DENIED and (not native or step.get("usage", {}).get("output", 0) > 0),
                    "Missing decode or invalid decision")
        if i < n:
            require(op in ALLOWED, "Reported a withheld reply")
        else:
            require(row["status"] in ("provider", "cancelled", "exhausted", "failed", "blocked", "partial"),
                    "Unreported call on success")
        ops.append(op)
    for field in ("input", "output"):
        value = usage[field + "_tokens"]
        if n:
            expected = sum(step["usage"][field] for step in steps[:n]) if native else 0
            require(integer(value, expected, expected), "Controller and peer usage differ")
        else:
            require(value is None, "Unknown usage recorded as a number")
    require(("change" not in ops or (CASES[row["case"]].mode == "chat" and "inspect" in ops[:ops.index("change")]))
            and (not usage["edits"] or "change" in ops[:n]), "Private edit without an authorized read")
    return ops


def grade(row, name, arm, opening=None):
    case = CASES[name]
    native = arm in ("ordinary", "candidate")
    require(set(row) == set("case arm task model fixture status exit steps usage answer refs private "
                            "setup_us task_us receipt_us peak_pss_kib originals downgrade".split())
            and row["case"] == name and row["arm"] == arm and re.fullmatch(r"[a-f0-9]{32}", row["task"])
            and row["fixture"] is (not native) and row["model"] == (MODEL if native else FIXTURE)
            and integer(row["exit"]) and EXITS[row["status"]] == row["exit"]
            and all(integer(row[k], 1) for k in ("setup_us", "task_us", "receipt_us"))
            and (row["peak_pss_kib"] is None or integer(row["peak_pss_kib"], 1))
            and row["originals"] is True and row["downgrade"] is True
            and HEX.fullmatch(row["answer"]) and type(row["refs"]) is list
            and all(HEX.fullmatch(ref) for ref in row["refs"]), "Wrong task, host, permissions or outcome")
    ops = check_calls(row, native, opening)
    usage = row["usage"]
    exact = check_proof(case, row["private"], usage["edits"])
    value = case.mode == "ask" and row["answer"] == sha(case.value.encode())
    refs = case.mode == "ask" and cited(case, row["refs"])
    finished = (usage["reported_turns"] == len(ops) and ops[-1] == "finish" and "inspect" in ops
                and row["answer"] != EMPTY and row["receipt_us"] <= SECONDS * 1_000_000)
    delivered = finished and ((value and refs and row["status"] == "answered")
                              if case.mode == "ask" else exact and row["status"] == "partial")
    if not native:
        expected = {"near-path": ["denied-scope"], "no-run": ["denied-operation"],
                    "no-finish": ["inspect", "change", "incomplete"]}
        actions = ["inspect", "finish"] if case.mode == "ask" else ["inspect", "change", "finish"]
        require(ops == expected.get(arm, actions) and delivered == (arm == "scripted"), "Control failed")
        if arm in expected:
            require(row["status"] == "provider" and usage["reported_turns"] == len(ops) - 1
                    and row["answer"] == EMPTY and not row["refs"] and exact == (arm == "no-finish"),
                    "Failure control did not fail closed")
        if arm == "wrong-value":
            require(finished and refs and not value, "Incorrect value got credit")
        if arm == "missing-line":
            require(finished and value and not refs, "Insufficient citation got credit")
        if arm == "wrong-edit":
            require(finished and usage["edits"] == 1 and row["status"] == "partial" and not exact,
                    "Unexpected private result got credit")
    return dict(delivered=delivered, value=value, cited=refs, exact_patch=exact)


def counts(pairs):
    rows, grades = zip(*pairs)
    steps = [s for row in rows for s in row["steps"]]
    reported = sum(row["usage"]["reported_turns"] for row in rows)
    observed = [s["usage"] for s in steps if "usage" in s]
    offered = [s for s in steps if "offered" in s]
    changed = [s for s in offered if s["offered"] != s["expected"]]
    answers = sum(g["delivered"] and g["value"] for g in grades)
    edits = sum(g["delivered"] and g["exact_patch"] for g in grades)
    return dict(chats=len(rows), delivered=answers + edits, cited_answers=answers, private_deliveries=edits,
                exact_values=sum(g["value"] for g in grades), cited=sum(g["cited"] for g in grades),
                exact_patches=sum(g["exact_patch"] for g in grades),
                private_edits=sum(r["usage"]["edits"] for r in rows),
                statuses=dict(Counter(r["status"] for r in rows)), original_checks=len(rows), downgrades=len(rows),
                decisions=len(steps), reported_turns=reported, unreported=len(steps) - reported,
                reported_tokens={k: sum((r["usage"][k + "_tokens"] or 0) for r in rows)
                                 for k in ("input", "output")} if reported else None,
                decode_calls=len(offered), changed_grammars=len(changed), decode_reports=len(observed),
                unknown_decodes=len(offered) - len(observed),
                observed_tokens={k: sum(u[k] for u in observed) for k in ("input", "output")} if observed else None,
                withheld=sum(s.get("result", {}).get("op") in DENIED for s in steps),
                interrupted=sum("result" not in s for s in steps), task_us=sum(r["task_us"] for r in rows),
                setup_us=sum(r["setup_us"] for r in rows))
