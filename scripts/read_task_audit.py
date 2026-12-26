"""Offline checks for one recorded two-request read. Never launch a CLI."""
import hashlib

import read_task_peer as fixture


ROUTES = {
    "bolt": ("inspect", "local"),
    "pi": ("read", "messages"),
    "claude": ("Read", "messages"),
    "codex": ("exec_command", "responses"),
}
CLOCKS = ("first_ns", "first_reply_ns", "evidence_ns", "second_reply_ns", "answer_ns", "wall_ns")
COUNTERS = {*CLOCKS, "cycle", "position", "exit", "requests", "auxiliary", "errors",
            "cpu_us", "maxrss_kib", "stdout_bytes", "stderr_bytes"}
FIELDS = COUNTERS | {"arm", "tool", "protocol", "source_sha256", "result_sha256",
                     "answer_sha256", "unchanged", "request_bytes", "metadata_fallback"}


def validate(row):
    """Reject mismatched identities, incomplete reads and impossible event ordering."""
    if type(row) is not dict or row.keys() != FIELDS:
        raise ValueError("Missing or unexpected read sample fields")
    # JSON booleans and integral floats can compare equal to Python integers.
    if any(type(row[k]) is not int for k in COUNTERS):
        raise ValueError("Expected integer read sample counters")
    if not (0 <= row["cycle"] <= 500 and 0 <= row["position"] <= 3):
        raise ValueError("Invalid read cycle or position")
    if type(row["arm"]) is not str or ROUTES.get(row["arm"]) != (row["tool"], row["protocol"]):
        raise ValueError("Unexpected native tool or protocol")
    if (row["unchanged"] is not True or row["requests"] != 2
            or row["exit"] != 0 or row["errors"] != 0 or row["auxiliary"] != 0):
        raise ValueError("Failed read, changed fixture or extra request")
    if type(row["metadata_fallback"]) is not bool or (row["metadata_fallback"] and row["arm"] != "codex"):
        raise ValueError("Unexpected metadata fallback")
    sizes = row["request_bytes"]
    if (type(sizes) is not list or len(sizes) != 2
            or any(type(n) is not int or not 1 <= n <= 524288 for n in sizes)):
        raise ValueError("Missing or oversized provider frame")
    if not (1 <= row["stdout_bytes"] <= 131072 and 0 <= row["stderr_bytes"] <= 131072
            and row["cpu_us"] > 0 and row["maxrss_kib"] > 0):
        raise ValueError("Invalid output or resource counters")

    # A final answer already in the pipe may reach the reader after wait4.
    first, reply, evidence, final, received, wall = (row[k] for k in CLOCKS)
    if not (0 < first < reply < evidence < final < wall <= 25_000_000_000
            and final <= received <= 25_000_000_000):
        raise ValueError("Inconsistent request, evidence or completion timing")

    source, answer = fixture.fixture(row["cycle"])
    expected = hashlib.sha256(source.encode("utf-8")).hexdigest()
    if (row["source_sha256"] != expected or row["result_sha256"] != expected
            or row["answer_sha256"] != hashlib.sha256(answer.encode("utf-8")).hexdigest()):
        raise ValueError("Source, tool result or final answer differs from the fixture")
