"""Validate a bounded console test trace before saving it or packaging its binary."""
import re

import ci_check as ci


def require(condition, message):
    if not condition:
        raise ValueError(message)


def console_evidence(transcript, profile, digest=None):
    """Require the process exits and, on Wine, a complete keyboard event stream."""
    windows = profile in ("windows-x86_64", "windows-arm64")
    require(windows or profile == "linux-x86_64", "Unexpected console profile")
    if digest is not None:
        if windows:
            header = [f"Profile   {profile}   compatibility test only", f"Executable SHA-256   {digest}"]
        else:
            header = ["Linux x86-64   controlled child process", f"Release SHA-256   {digest}"]
        require(ci.hex_id(digest) and transcript.splitlines()[:2] == header, "Wrong console test binary")
    # A prefix of an oversized reply is deliberately not a valid terminal record.
    matches = re.findall(r"^(normal|stall|interrupt) +exit (\d+) ", transcript, re.M)
    require(matches == [("normal", "0"), ("stall", "5"), ("interrupt", "130")],
            "Incomplete console test")
    pipes = re.findall(r"^(normal|stall) +exit \d+ +(\d+) answer bytes +\d+ ms after plan +0 stderr bytes$",
                       transcript, re.M)
    require(len(pipes) == 2 and int(pipes[0][1]) > 65536 and int(pipes[1][1]) < int(pipes[0][1]),
            "Incomplete pipe test")
    markers = [line for line in transcript.splitlines() if line in ("PIPES-PASS", "CONSOLE-PASS")]
    require(markers == ["PIPES-PASS", "CONSOLE-PASS"], "Missing console markers")
    if not windows:
        require("Read plan received\nInterrupt sent to test process\n" in transcript,
                "No child interruption")
        return

    require("interrupt   exit 130   control character sent 1" in transcript, "Incomplete keyboard test")
    # A tty can echo Ctrl+C just before a JSON frame. Remove only that prefix.
    frames = [line.removeprefix("^C") for line in transcript.splitlines() if line.startswith(("{", "^C{"))]
    events = ci.decode(("\n".join(frames)+"\n").encode())
    require(len(events) == 2 and events[0].get("event") == "plan" and events[0].get("queries") == 8
            and events[1].get("status") == "cancelled" and events[1].get("exit") == 130
            and "result" not in events[1], "Unconfirmed keyboard interrupt")
