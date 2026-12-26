"""Independently reconstruct the exact bytes and protected observations of an edit.

Pure data verification. No command, checkout, provider, network, or patch application.
"""
import difflib
import hashlib
import re

from bench_port_session import compact, digest, file_record
from compare import require


ROUTES = {
    "bolt": (["inspect", "change"], "local"),
    "codex": (["exec_command", "apply_patch via exec_command"], "responses"),
    "pi": (["read", "edit"], "messages"),
    "claude": (["Read", "Edit"], "messages"),
}
CLOCKS = ("first_ns", "first_reply_ns", "evidence_ns", "edit_reply_ns", "edit_ack_ns",
          "result_ns", "wall_ns", "reaped_ns", "artifact_ns")
COUNTERS = {*CLOCKS, "cycle", "position", "exit", "requests", "auxiliary", "errors",
            "cpu_us", "maxrss_kib", "stdout_bytes", "stderr_bytes"}
FIELDS = COUNTERS | {"arm", "tools", "protocol", "source_sha256", "read_sha256", "artifact",
                     "request_bytes", "metadata_fallback", "final_reply_ns", "export_ns"}
CASES = [dict(name="old", path="label.py", literal='LABEL = "Grey"', before=1, after=0),
         dict(name="new", path="label.py", literal='LABEL = "Gray"', before=0, after=1),
         dict(name="preserve", path="label.py", literal='FALLBACK = "Grey"', before=1, after=1)]
CONTRACT = {"kind": "text", "cases": CASES}


def texts(cycle):
    # The oracle writes both full documents independently. No substitution
    # or application of a tool-provided patch can influence the expected bytes.
    marker = hashlib.sha256(f"bolt.edit-task/1:{cycle}".encode()).hexdigest()[:12]
    return tuple("\n".join([f'PAGE = "item_{marker}"', 'FALLBACK = "Grey"', label,
                            'CURRENCY = "USD"', "ORDER = 42", ""])
                 for label in ('LABEL = "Grey"', 'LABEL = "Gray"'))


def exact_diff(before, after):
    return "".join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                        "a/label.py", "b/label.py"))


def proof(before, after, checker):
    require(isinstance(checker, str) and re.fullmatch("[0-9a-f]{64}", checker), "Missing checker identity")

    def revision(text):
        return digest(b"bolt.project/1", compact([file_record("label.py", text.encode(), True)]))

    def observations(text):
        rows = [dict(id=i, kind="return", value=text.count(case["literal"]), after=[])
                for i, case in enumerate(CASES)]
        return digest(b"bolt.observations/1", compact(dict(error=None, line=None, rows=rows)))

    patch = exact_diff(before, after)
    identity = digest(b"bolt.contract-file/1", compact(CONTRACT))
    return dict(base=revision(before), candidate=revision(after), checker=checker,
                contract=digest(b"bolt.contract/1", compact([identity, checker, CONTRACT])),
                before=observations(before), after=observations(after),
                patch_digest=digest(b"bolt.patch/1", compact(patch)), patch_bytes=len(patch.encode()))


def validate(row):
    require(type(row) is dict and row.keys() == FIELDS, "Missing or unexpected edit sample fields")
    require(all(type(row[k]) is int for k in COUNTERS) and type(row["metadata_fallback"]) is bool,
            "Expected typed edit observations")
    arm = row["arm"]
    require(type(arm) is str and ROUTES.get(arm) == (row["tools"], row["protocol"])
            and (not row["metadata_fallback"] or arm == "codex"), "Unexpected provider, tool or warning")
    count = 2 if arm == "bolt" else 3
    require(0 <= row["cycle"] <= 500 and 0 <= row["position"] <= 3 and row["requests"] == count
            and row["exit"] == row["auxiliary"] == row["errors"] == 0, "Failed edit or extra request")
    sizes = row["request_bytes"]
    require(type(sizes) is list and len(sizes) == count
            and all(type(n) is int and 0 < n <= 524288 for n in sizes), "Invalid provider frames")
    require(0 < row["stdout_bytes"] <= 131072 and 0 <= row["stderr_bytes"] <= 131072
            and min(row["cpu_us"], row["maxrss_kib"]) > 0, "Invalid process counters")

    # Pipe reads can trail clean exit. The fixture observes both independently.
    first, reply, evidence, edit, ack, result, wall, reaped, artifact = (row[k] for k in CLOCKS)
    require(0 < first < reply < evidence < edit < wall <= reaped < artifact < 25_000_000_000
            and edit < ack <= result <= reaped, "Inconsistent edit clocks")
    before, after = texts(row["cycle"])
    source = hashlib.sha256(before.encode()).hexdigest()
    require(row["source_sha256"] == row["read_sha256"] == source, "Different source or read")
    data = row["artifact"]
    if arm == "bolt":
        duration = row["export_ns"]
        require(row["final_reply_ns"] is None and type(duration) is int and 0 < duration <= artifact - reaped,
                "Missing private export or unexpected final model turn")
        expected = proof(before, after, data["receipt"]["checker"])
        require(type(data["receipt"]["patch_bytes"]) is int
                and data == dict(checkout=before, patch=exact_diff(before, after), inverse=exact_diff(after, before),
                                 receipt=expected), "Unexpected checkout, patch, inverse or independent observations")
    else:
        final = row["final_reply_ns"]
        require(row["export_ns"] is None and type(final) is int and ack < final < min(result, wall),
                "Missing or inconsistent final model turn")
        require(data == {"checkout": after}, "File bytes differ from the exact requested output")
