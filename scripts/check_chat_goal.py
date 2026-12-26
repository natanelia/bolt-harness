#!/usr/bin/env python3
"""Exercise conversational goals and one-use approvals in a Unix PTY, offline."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import select
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
from check_chat import PLAIN, receive, terminal
from check_chat_export import QUESTION, type_code
from compare import require, sha, terminal as events, tree

CHOICE = b"Choose 1 or 2 and press Enter"
CHANGE = b"Correct the label spelling from Grey to Gray"
ASK = b"Where is the label defined?"
SOURCE = "src/label.ts"
BODY = b"export const color = 'Grey';\nexport const keep = 42;\n"


def worker(directory):
    """Run the bundled authenticated fixture, recording only the operation names."""
    sys.path.insert(0, str(HERE.parents[1] / "integrations/local"))
    import peer

    fixture = peer.decide_fixture

    def decide(request, checkpoint):
        # Any request to the peer is observable even if the fixture rejects it.
        with (directory / "actions").open("a", encoding="ascii") as log:
            log.write("request ")
            log.flush()
            prompt = request["prompt"]
            ctx = peer.strict_object(prompt.removesuffix("\n").rsplit("\n", 1)[-1])
            mode = ctx["mode"]
            require(ctx["goal"] == {"ask": ASK, "fix": CHANGE}[mode].decode(),
                    "The submitted goal changed")
            require([(f["path"], f["editable"]) for f in ctx["files"]]
                    == [(SOURCE, mode == "fix")], "Unexpected file or access mode")
            # The stock fixture normally ends at a passing contract. This
            # project has none. End after one edit without claiming a pass.
            if ctx["recent"] and ctx["recent"][-1]["op"] == "change":
                response = dict(input_tokens=0, output_tokens=0,
                                action=dict(op="finish", answer="Proposed a spelling change.", refs=[]))
            else:
                response = fixture(request, checkpoint)
            print(mode, response["action"]["op"], file=log)
            return response

    peer.decide_fixture = decide
    sys.argv[1:] = [str(directory), "--memory-mib", "128", "--fixture"]
    peer.main()


def exercise(binary, home, key, profile):
    project, state = home / "project", home / "state"
    source = project / SOURCE
    source.parent.mkdir(parents=True)
    source.write_bytes(BODY)
    source.chmod(0o600)
    original = tree(project)
    policy = home / "policy.json"
    baseline = dict(schema="bolt.policy/1", version=1, projects=[str(project)],
                    expires_ms=int(time.time() * 1000) + 300_000, allow=["read", "edit", "guest", "local"],
                    require_contract=False, seconds=90, memory_mib=1024, max_decisions=4, max_edits=1)
    policy.write_text(json.dumps(baseline))
    operations = profile.parent / "actions"
    challenges, cases, saved, actions = set(), [], set(), []

    def trace():
        return operations.read_text(encoding="ascii").splitlines() if operations.exists() else []

    def journals():
        return set(state.glob("*.bolt"))

    def unchanged():
        require(trace() == actions and journals() == saved,
                "Consent was missing, stale or reused, or an extra model operation ran")
        require(not any(state.glob("*.review")) and not any(home.rglob("change.patch"))
                and not any(home.rglob("COMPLETE")), "Unexpected review or publication")

    def inspect(mode, status, exit_code):
        journal, = journals() - saved
        saved.add(journal)
        require(key.encode() not in journal.read_bytes(), "Fixture secret in the journal")
        proc = subprocess.run([binary, "--state", state, "--json", "explain", journal.stem],
                              env=dict(HOME=str(home), PATH="", BOLT_MANAGED_POLICY=str(policy)),
                              cwd=project, timeout=10,
                              capture_output=True)
        require(proc.returncode == exit_code and not proc.stderr and key.encode() not in proc.stdout,
                "Replay failed or exposed private fixture material")
        outcome = events(proc.stdout, journal.stem)[-1]
        r = outcome["receipt"]
        usage = r["usage"]
        prop = mode == "fix"
        require(outcome["status"] == r["status"] == status and outcome["exit"] == r["exit"] == exit_code
                and r["intent"] == mode and r["provider"] == "local" and r["local"]["fixture"]
                and r["review"] == "pending" and not r["host_changes"] and not r["unresolved_effects"]
                and not any(usage[k] for k in ("checks", "guest_attempts", "chatgpt_requests",
                                               "codex_invocations", "api_key_calls"))
                and usage["edits"] == int(prop) and r["contract"] is None
                and r["before"] is None and r["after"] is None,
                "Unexpected authority, verification or review in the saved receipt")
        require([(f["path"], f["editable"]) for f in r["scope"]] == [(SOURCE, prop)],
                "Approval differs from the recorded source scope")
        if prop:
            require(r["candidate"] and r["candidate"] != r["base"] and r["patch_bytes"] > 0
                    and r["first_eligible_us"] is None, "Expected a private, unverified proposal")
        else:
            require(r["candidate"] is None and not r["patch_bytes"] and r["references"],
                    "Missing citation or unexpected change in an investigation")
        # An automatically prefetched span can save the first inspect request.
        actual = trace()[len(actions):]
        expected = ["change", "finish"] if prop else ["finish"]
        if actual and actual[0] == "request " + mode + " inspect":
            expected.insert(0, "inspect")
        require(actual == ["request " + mode + " " + op for op in expected]
                and usage["local_requests"] == len(actual) == usage["decisions"],
                "Unexpected requests to the local fixture")
        actions.extend(actual)
        unchanged()
        require(tree(project) == original, "Working source changed")
        return dict(intent=mode, status=status, actions=expected, checks=usage["checks"],
                    edits=usage["edits"], host_changes=r["host_changes"], review=r["review"])

    options = ["chat", "--print", "--state", state, "--provider", "local",
               "--local-profile", profile, "--max-decisions", "4", "--max-edits", "1"]
    with terminal(binary, home, options, BOLT_LOCAL_SECRET=key,
                  BOLT_MANAGED_POLICY=str(policy)) as (proc, fd, _):
        def send(chunk):
            require(os.write(fd, chunk) == len(chunk), "Short terminal input")

        def read(marker=PLAIN):
            try:
                screen = receive(fd, marker, 10)
            except TimeoutError:
                raise TimeoutError("Missing expected chat prompt") from None
            require(key.encode() not in screen, "Fixture secret displayed")
            return screen

        def empty():
            send(b"/show\r")
            summary = read()
            require(b"No files selected" in summary and SOURCE.encode() not in summary,
                    "A one-use file selection was retained")
            unchanged()

        def choose(goal=CHANGE, buffered=b""):
            send(goal + b"\r" + buffered)
            data = read(QUESTION)
            require(CHOICE in data and b"One request" not in data and SOURCE.encode() not in data,
                    "Premature source preview")
            unchanged()

        def preview(kind=b"2"):
            choose(CHANGE if kind == b"2" else ASK)
            type_code(proc, fd, kind)
            data = read(QUESTION)
            code, = re.findall(rb"Type ([0-9a-f]{8}) and press Enter", data)
            goal = CHANGE if kind == b"2" else ASK
            permission = b"edit copy" if kind == b"2" else b"read"
            require(code not in challenges and goal in data and b"local model" in data
                    and b"90 s" in data and b"1024 MiB" in data and b"4 decisions" in data
                    and re.search(rb"\b" + (b"1" if kind == b"2" else b"0") + rb" edits?\b", data)
                    and any(row.strip().split() == permission.split() + [SOURCE.encode()]
                            for row in data.splitlines()),
                    "Missing intent, file permissions, route, budget or fresh challenge")
            challenges.add(code)
            unchanged()
            return code, data

        def rejected(name, command, early=False):
            send(command)
            data = read()
            require(b"cancel" in data.lower() and (not early or QUESTION not in data),
                    "Confirmation was not cancelled at the expected stage")
            empty()
            cases.append(name)

        require(b"No files selected" in read(), "Expected an empty starting selection")
        # /ask and /fix narrow the local choice. Neither is a grant, and
        # a key for the other intent must never silently switch mode.
        for op, text, selected, other, role in (
                (b"ask", ASK, b"1", b"2", b"read"),
                (b"fix", CHANGE, b"2", b"1", b"edit copy")):
            for digit in (other, selected):
                send(b"/" + op + b" " + text + b"\r")
                data = read(QUESTION)
                require(b"Type " + selected + b" and press Enter" in data and CHOICE not in data
                        and SOURCE.encode() not in data and b"One request" not in data,
                        "Slash command opened files or offered a different intent")
                unchanged()
                type_code(proc, fd, digit)
                if digit == selected:
                    preview_text = read(QUESTION)
                    require(any(line.strip().split() == role.split() + [SOURCE.encode()]
                                for line in preview_text.splitlines()),
                            "The preview had the wrong file permissions")
                    unchanged()
                    rejected("cancel_slash_" + op.decode(), b"\x03")
                else:
                    require(b"cancel" in read().lower(), "An explicit choice was changed")
                    empty()
                    cases.append("mismatched_slash_" + op.decode())
        choose(buffered=b"2\r")
        rejected("buffered_choice", b"\x03", True)
        send(b"/edit\r")
        read(PLAIN + CHANGE)
        choose(b"")
        rejected("restored_goal", b"\x03", True)
        choose()
        rejected("pasted_choice", b"\x1b[200~2\r/exit\r\x1b[201~\r", True)
        old, _ = preview()
        rejected("cancelled_preview", b"\x03")
        code, _ = preview()
        rejected("pasted_confirmation", b"\x1b[200~" + code + b"\r/exit\r\x1b[201~\r")
        preview()
        type_code(proc, fd, old)
        require(b"cancel" in read().lower(), "An earlier confirmation was accepted")
        empty()
        cases.append("expired_confirmation")

        # Preview one plausible test, but never approve project execution.
        suite = source.with_name("label.test.ts")
        suite.write_text("import test from 'node:test';\nimport { color } from './label.ts';\n"
                         "test('label', () => { if (color !== 'Gray') throw Error(); });\n")
        _, data = preview()
        require(any(row.strip().split() == [b"read", b"src/label.test.ts"] for row in data.splitlines()),
                "The test file must stay read only")
        if b"Linux guest unavailable" in data:
            require(b"Skipped    src/label.test.ts" in data and b"no tests will run" in data
                    and b"unverified proposal only" in data and b"Required before" not in data,
                    "An unavailable test needs a visible name and an unverified result")
        else:
            require(b"Test       src/label.test.ts" in data and b"Required" in data,
                    "A unique compatible test was not identified")
        rejected("cancelled_test_preview", b"\x03")
        suite.unlink()

        # Revoking the original grant after preview must supersede consent.
        code, _ = preview()
        policy.write_text(json.dumps({**baseline, "version": 2, "allow": ["read"]}))
        type_code(proc, fd, code)
        require(b"Managed policy denied" in read(), "An obsolete policy was accepted")
        unchanged()
        policy.write_text(json.dumps(baseline))
        empty()
        cases.append("revoked_policy")

        # Check both enrolled and omitted directory members. The latter
        # can change the inventory without changing the revision digest.
        for name in ("changed_content", "replaced_identity", "changed_mode",
                     "expanded_grant", "changed_inventory"):
            code, _ = preview()
            if name == "changed_content":
                source.write_bytes(BODY.replace(b"Grey", b"Blue"))
            elif name == "replaced_identity":
                fresh = home / "replacement"
                fresh.write_bytes(BODY)
                fresh.chmod(0o600)
                fresh.replace(source)
            elif name == "changed_mode":
                source.chmod(0o640)
            else:
                note = project / ("unseen.ts" if name == "expanded_grant" else "README.md")
                note.write_bytes(b"// new local file\n")
            revised = tree(project)
            type_code(proc, fd, code)
            data = read().lower()
            require((b"stale" in data or b"changed" in data) and tree(project) == revised,
                    "Changed working view was not rejected intact")
            empty()
            if name == "changed_content":
                source.write_bytes(BODY)
            elif name == "changed_mode":
                source.chmod(0o600)
            elif name in ("changed_inventory", "expanded_grant"):
                note.unlink()
            cases.append(name)

        code, _ = preview(b"1")
        type_code(proc, fd, code)
        answer = read()
        require(b"Answered" in answer and b"defined in the cited file" in answer,
                "The agent did not answer the question")
        investigation = inspect("ask", "answered", 0)
        empty()

        code, _ = preview()
        type_code(proc, fd, code)
        result = read()
        require(all(t in result for t in (b"Grey", b"Gray", b"checkout untouched"))
                and b"unverified" in result.lower() and b"Verified for" not in result,
                "The private change or its verification limitation was not shown automatically")
        proposal = inspect("fix", "partial", 5)
        empty()
        send(b"/review\r")
        review = read()
        require(b"Grey" in review and b"Gray" in review and b"Verified for" not in review,
                "The full proposal cannot be reopened")
        unchanged()
        send(b"/exit\r")
    unchanged()
    require(tree(project) == original, "Working source changed on exit")
    return dict(schema="bolt.terminal-goal/1", binary=sha(binary), script=sha(HERE),
                inference=False, transport="authenticated Unix fixture socket",
                rejected_before_dispatch=cases, investigation=investigation, proposal=proposal)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="bh-goal-") as tmp:
        home = Path(tmp).resolve()
        key = secrets.token_hex(32)
        profile = home / "peer/profile.json"
        command = [sys.executable, "-ISB", HERE, "--worker", profile.parent]
        peer = subprocess.Popen(command, cwd=home, env=dict(HOME=str(home), PATH="", BOLT_LOCAL_SECRET=key),
                                stdout=subprocess.PIPE, text=True)
        try:
            require(select.select([peer.stdout], [], [], 5)[0] and peer.stdout.readline().strip() == str(profile),
                    "The local fixture did not start")
            result = exercise(binary, home, key, profile)
        finally:
            peer.terminate()
            peer.wait(timeout=5)
    encoded = json.dumps(result, indent=2) + "\n"
    if args.out:
        with args.out.open("x") as stream:
            stream.write(encoded)
    print(encoded, end="")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker(Path(sys.argv[2]))
    else:
        main()
