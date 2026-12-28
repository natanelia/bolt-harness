"""Private, in-memory protocol oracle for the access-churn experiment."""
import hashlib
import json
from pathlib import Path
import re
import select
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "integrations/local")]
import check_sandbox as case
import peer

BINARY = "4b37dfe0025b18390e16cf92760b9e16502f52df1f2b61ee340c7e80d0e2e4fe"
CHECKER = "d98f180155e1066037d6936868c8273292ca8ef498d73921c395cdc4b1969568"
ENVELOPE = "44ce87a021af7446a18833c81e05e8bf5d9963242618b83005a37521ec1f3b26"
PATHS = ("total.py", "../other/rate.py")
COPIES = ("project/total.py", "folder1/rate.py")
ORIGINAL = ("DELIVERY = 2\n", "RATE = 40\n")
PHASES = ("edit", "follow", "narrow", "return")
CALLS = {"edit": 4, "follow": 3, "narrow": 2, "return": 3, "stop": 1}
PER_CYCLE = sum(CALLS[p] for p in PHASES)
WARM, MEASURE = 5, 100


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def encode(value):
    return json.dumps(value, allow_nan=False, ensure_ascii=False,
                      separators=(",", ":"), sort_keys=True).encode()


def draft(i):
    return f"DELIVERY = {2000+i}\n", f"RATE = {9000+i}\n"


def goal(i, phase):
    return {"edit": f"Adjust both in batch {i}",
            "follow": f"What is in batch {i}",
            "narrow": f"Check project {i}",
            "return": f"Read both originals {i}",
            "stop": "Hold this answer"}[phase]


def answer(i, phase):
    return {"edit": f"Private batch {i} ready.",
            "follow": f"Draft witness {i} has {2000+i} and {9000+i}.",
            "narrow": "Project delivery is two.",
            "return": "Original pair is two and forty."}[phase]


def intent(phase):
    return "chat" if phase in ("edit", "stop") else "ask"


def footer(count):
    cached = 75 * (count - 1)
    label = str(cached) if cached < 10000 else f"{cached//1000}.{cached%1000//100}k"
    return f"{count} requests · {label} cached · {cached//count}% cached"


def policy(ctx, root, i, phase, step):
    check(ctx["goal"] == goal(i, phase) and ctx["mode"] == intent(phase), "wrong task")
    sandbox = phase != "narrow"
    grant = dict(live=sandbox, project_edits=False, host_commands=False)
    if sandbox:
        grant.update(sandboxed=True, private_edits=phase in ("edit", "stop"))
        check(ctx["project"] == str(root / "project"), "changed project anchor")
    check(encode(ctx["permissions"]) == encode(grant), "wrong permission envelope")
    check(len(ctx["recent"]) == step, "missing or additional operation")
    if phase == "narrow":
        # Test the entire dynamic projection. Match all generations of the
        # synthetic draft, including prior answers, even at the second call.
        check(not re.search(r"rate\.py|folder1|/other|RATE = |DELIVERY = 2\d|"
                            r"batch |Draft witness|Read both originals|Original pair",
                            json.dumps(ctx)), "stale information after narrowing")
        check("project" not in ctx and all(not f.get("private") and not f.get("editable")
                                            for f in ctx["files"]), "stale project capabilities")
    elif not step:
        files = ctx["files"]
        if phase == "follow":
            check(len(files) == 2 and {f["copy"] for f in files} == set(COPIES)
                  and all(f["private"] and not f["opened"] and not f["editable"] for f in files),
                  "follow-up did not start with two closed private copies")
        else:
            check(not files, "stale draft attached to new turn")
        if phase == "return":
            check(not re.search(r"batch |Draft witness|RATE = 9|DELIVERY = 2\d", json.dumps(ctx)),
                  "draft history reappeared after regrant")


def decision(ctx, i, phase, step):
    results = [r["result"] for r in ctx["recent"]]
    values = draft(i) if phase == "follow" else ORIGINAL
    count = 1 if phase == "narrow" else 2
    spans = []
    for j, item in enumerate(results[:count]):
        check(item["text"] == values[j] and item["span"] not in spans, "unexpected source or span")
        if phase == "narrow":
            check(item["path"] == PATHS[j], "wrong project citation")
        else:
            check(item["copy"] == COPIES[j] and item["editable"] is (phase == "edit"),
                  "invalid private read")
        spans.append(item["span"])
    if step < count:
        return case.read(PATHS[step])
    if phase != "edit":
        return case.reply(answer(i, phase), *spans)
    if step == 2:
        return dict(op="change", base=ctx["base"], edits=[
            dict(span=spans[0], old="2", new=str(2000+i)),
            dict(span=spans[1], old="40", new=str(9000+i))])
    check(ctx["base"] == "r1" and sorted(results[2]["changed"]) == sorted(COPIES),
          "missing atomic private edit")
    return case.reply(answer(i, phase))


class Witness:
    """One authenticated link per decision. Retain neither full history nor raw requests."""

    expiry = None

    def __init__(self, root, listener, profile, key, pid):
        self.root, self.listener, self.profile = root, listener, profile
        self.key, self.pid = key, pid
        self.dispatched = threading.Event()
        self.scope = self.prefix = self.closed_ns = None
        self.calls = 0

    def serve(self, i, phase):
        self.i, self.phase = i, phase
        self.prompt_bytes = self.request_bytes = self.response_bytes = 0
        for self.step in range(CALLS[phase]):
            with self.listener.accept()[0] as self.conn:
                try:
                    ok = peer.exchange(self.conn, self.profile, self.key, None, self)
                except EOFError:
                    check(phase == "stop" and self.closed_ns is not None, "connection lost")
                else:
                    check(ok and phase != "stop", "invalid peer exchange")
        return self.prompt_bytes

    def envelope(self, request):
        check(set(request) == {"model", "max_tokens", "prompt", "response_schema", "cache_scope"}
              and request["model"] == peer.FIXTURE and request["max_tokens"] == 4096,
              "model or request shape changed")
        scope = request["cache_scope"]
        prefix, data = request["prompt"].removesuffix("\n").rsplit("\n", 1)
        static = json.dumps([prefix, request["response_schema"]], ensure_ascii=False).encode()
        fingerprint = hashlib.sha256(static).hexdigest()
        check(re.fullmatch("[a-f0-9]{32}", scope) and scope.encode() not in static
              and scope not in data and self.scope in (None, scope), "cache identity changed")
        check(self.prefix in (None, fingerprint), "static envelope changed")
        self.scope, self.prefix = scope, fingerprint
        return peer.strict_object(data)

    def infer(self, request, checkpoint, pid, profile, key):
        check(self.pid == pid and self.profile == profile and self.key == key, "peer binding failed")
        ctx = self.envelope(request)
        self.prompt_bytes += len(request["prompt"].encode())
        self.request_bytes += len(encode(request))
        self.calls += 1
        policy(ctx, self.root, self.i, self.phase, self.step)
        if self.phase == "stop":
            self.dispatched.set()
            check(select.select([self.conn], [], [], 5)[0] and not self.conn.recv(1),
                  "cancel did not close the transport")
            self.closed_ns = time.monotonic_ns()
            checkpoint()  # the authenticated peer must observe EOF
            raise ValueError("connection still live")
        reply = dict(input_tokens=100, cached_input_tokens=75 if self.calls > 1 else 0,
                     output_tokens=4, action=decision(ctx, self.i, self.phase, self.step))
        self.response_bytes += len(encode(reply))
        return reply


def usage(ledger, phase, turn, witness):
    calls = CALLS[phase]
    reports = 0 if phase == "stop" else calls
    hits = reports - int(turn == 1)
    expected = dict(decisions=calls, local_requests=calls, reported_turns=reports,
                    edits=int(phase == "edit"), checks=0, guest_attempts=0, codex_invocations=0,
                    chatgpt_requests=0, api_key_calls=0, invalid_actions=0, repeated_reads=0,
                    input_tokens=reports*100 or None, output_tokens=reports*4 or None,
                    cached_input_tokens=hits*75 if reports else None,
                    new_input_tokens=reports*100-hits*75 if reports else None)
    for name, value in expected.items():
        check(encode(ledger[name]) == encode(value), "usage mismatch in " + name)
    check(not ledger.get("mcp_requests") and not ledger["billed_microusd"], "unexpected route")
    coverage = dict(attempts=calls, reported=reports, complete=bool(reports), cache_reports=reports,
                    reasoning_reports=0, effective_cached_share=hits*75/(reports*100) if reports else None,
                    eligible_hit_rate=None, source="local peer", scope="reported turns only")
    check(encode(ledger["token_coverage"]) == encode(coverage), "usage coverage mismatch")
    cache = dict(reporting_turns=reports, coverage=reports/calls, positive_reads=hits if reports else None,
                 covered_input_tokens=reports*100 or None, covered_cached_tokens=hits*75 if reports else None,
                 observed_share=coverage["effective_cached_share"], eligible_hit_rate=None,
                 observed_hit_rate=hits/reports if reports else None)
    check(encode(ledger["cache"]) == encode(cache), "wrong simulated read count")
    transport = dict(request_bodies=calls, projection_bytes=witness.prompt_bytes,
                     request_body_bytes=witness.request_bytes, response_bytes_observed=witness.response_bytes or None,
                     scope="serialized bodies on measured attempts, excludes headers and framing")
    check(encode(ledger["transport"]) == encode(transport), "transport counters disagree with peer")


def receipt(result, task, sid, turn, i, phase, parent, root, witness):
    rc, row, events = result
    status, code = {"edit": ("partial", 5), "stop": ("cancelled", 130)}.get(phase, ("answered", 0))
    check(rc == code and events and events[-1]["status"] == status and events[-1]["exit"] == code and all(
        e["schema"] == "bolt.event/1" and e["seq"] == n and e["task"] == task
        and (e["event"] == "terminal") == (n == len(events)) for n, e in enumerate(events, 1)),
        "incomplete or unordered receipt replay")
    expected = dict(task=task, schema="bolt.receipt/1", session=dict(id=sid, turn=turn),
                    exit=code, status=status, checker=CHECKER, policy="bolt.explicit-scope/1",
                    provider="local", intent=intent(phase), history="journal", host_changes=False,
                    unresolved_effects=[], guest_profile=None, runner=None, contract=None, parent=None,
                    candidate=None, patch_bytes=0)
    for name, value in expected.items():
        check(encode(row[name]) == encode(value), "receipt mismatch in " + name)
    check(not row.get("host_commands"), "host command recorded")
    usage(row["usage"], phase, turn, witness)
    if phase != "stop":
        check(row["answer"] == answer(i, phase), "wrong receipt answer")
    refs = row["references"]
    names = [str(root / name) for name in ("project/total.py", "other/rate.py")]
    want = ["total.py"] if phase == "narrow" else names if phase in ("return", "follow") else []
    check(sorted(r["path"] for r in refs) == sorted(want), "wrong citations")
    for ref in refs:
        text = (draft(i) if phase == "follow" else ORIGINAL)[want.index(ref["path"])]
        check(ref["content"] == case.digest("bolt.span/1", text.encode()) and ref["from"] == 0
              and ref["to"] == len(text) and ref["line"] == 1
              and ref.get("sandboxed", False) is (phase != "narrow"), "citation content mismatch")
    if phase == "narrow":
        check("sandboxed" not in row, "sandbox survived narrow grant")
        return None
    box = row["sandboxed"]
    changed = phase == "edit"
    check(re.fullmatch("[a-f0-9]{64}", box["digest"]), "invalid report digest")
    summary = dict(verified=False, prior=parent if phase == "follow" else None,
                   private_edits=int(changed), changed_files=2*int(changed), guest_attempts=0,
                   script_exits=[], digest=box["digest"], patch_bytes=box["patch_bytes"])
    check(encode(box) == encode(summary) and (box["patch_bytes"] > 0) == changed,
          "wrong private report or parent")
    patches = [e for e in events if e["event"] == "patch"]
    if changed:
        patch, = patches
        check(patch["offset"] == 0 and patch["more"] is False
              and len(patch["part"].encode()) == box["patch_bytes"], "truncated diff")
        remaining = patch["part"]
        for name, before, after in zip(COPIES, ORIGINAL, draft(i), strict=True):
            header = f"--- a/{name}\n+++ b/{name}\n"
            needle = re.escape(header) + r"@@ -1(?:,1)? \+1(?:,1)? @@\n" + re.escape("-"+before+"+"+after)
            remaining, n = re.subn(needle, "", remaining)
            check(n == 1, "wrong reviewed hunk")
        check(not remaining, "unexpected changes")
    else:
        check(not patches, "non-edit turn produced a diff")
    return dict(task=task, digest=box["digest"])
