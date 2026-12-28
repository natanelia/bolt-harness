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

PREVIEW = b"Type y and press Enter."
CHANGE = b"Correct the label spelling from Grey to Gray"
HOST = b"Copy the note between the other two folders"
DENY = b"Try starting a program"
ASK = b"Where is the label defined?"
LONG = b"Read each numbered constant and cite the last declaration."
MANY = b"Correct all five numbered Grey labels to Gray"
DEFAULT_READS = 13
SOURCE = "src/label.ts"
SUITE = "src/label.test.ts"
BODY = b"export const color = 'Grey';\nexport const keep = 42;\n"


def worker(directory, read_count):
    """Run the bundled authenticated fixture, recording only the operation names."""
    sys.path.insert(0, str(HERE.parents[1] / "integrations/local"))
    import peer

    fixture = peer.decide_fixture
    inspected = {True: 0, False: 0}
    edits = 0
    project_prefix = None
    original = directory.parent / "other one" / "note.txt"
    destination = directory.parent / "other two"

    def decide(request, checkpoint):
        nonlocal edits, project_prefix
        # Any request to the peer is observable even if the fixture rejects it.
        with (directory / "actions").open("a", encoding="ascii") as log:
            log.write("request ")
            log.flush()
            if (directory / "hold").exists():
                # A second terminal can revoke project trust while this first
                # model request is in flight. Do not dispatch another one.
                (directory / "waiting").touch()
                deadline = time.monotonic() + 10
                while (directory / "hold").exists():
                    require(time.monotonic() < deadline, "Timed out waiting for revocation")
                    time.sleep(.01)
            prompt = request["prompt"]
            ctx = peer.strict_object(prompt.removesuffix("\n").rsplit("\n", 1)[-1])
            mode = ctx["mode"]
            goal = ctx["goal"].encode()
            permissions = ctx.get("permissions", {})
            if permissions:
                prefix = (prompt.removesuffix("\n").rsplit("\n", 1)[0], request["response_schema"])
                if project_prefix is None:
                    project_prefix = prefix
                require(project_prefix == prefix, "Changing permissions changed the stable prompt or schema")
            if goal == DENY:
                require(permissions["host_commands"] is False, "Unexpected host access")
                return dict(input_tokens=0, output_tokens=0, action=dict(
                    op="run", name="host", cwd=str(destination), argv=["/bin/cp", str(original), "denied"]))
            if permissions.get("live"):
                require(not ctx["files"] and ctx["project"] == str(directory.parent / "project"),
                        "Full access must keep the project without scanning the whole machine")
                recent = ctx["recent"]
                require(goal in (HOST, ASK), "Unexpected live request")
                if not recent:
                    action = dict(op="inspect", path=str(original) if goal == HOST else SOURCE,
                                  start=1, end=1, query="")
                elif goal == HOST and recent[-1]["op"] == "run":
                    result = recent[-1]["result"]
                    require(result["success"] and result["cwd"] == str(destination), "Wrong command result")
                    action = dict(op="inspect", path=SOURCE, start=1, end=1, query="")
                elif goal == HOST and recent[-1]["result"]["path"] == str(original):
                    require(recent[-1]["result"]["text"] == "Note one\n" and permissions["host_commands"],
                            "Wrong external read")
                    action = dict(op="run", name="host", cwd=str(destination),
                                  argv=["/bin/cp", str(original), "result.txt"])
                else:
                    require(recent[-1]["result"]["path"] == str(directory.parent / "project" / SOURCE),
                            "Project-relative paths moved")
                    action = dict(op="finish", answer="The label is defined in the cited file." if goal == ASK
                                  else "Copied the note.", refs=[recent[-1]["result"]["span"]])
                print(mode, action["op"], file=log)
                return dict(input_tokens=0, output_tokens=0, action=action)
            require(goal in {"ask": (ASK,), "fix": (CHANGE,), "chat": (ASK, CHANGE, LONG, MANY)}[mode],
                    "Unexpected goal or provider mode")
            files = [(f["path"], f["editable"]) for f in ctx["files"]]
            scoped = [(SOURCE, mode != "ask")]
            catalog = ctx.get("catalog", {})
            large = (catalog.get("total") == 101 and catalog.get("partial") is True
                     and catalog["listed"] == len(files) == 24 and (SOURCE, mode != "ask") in files)
            require(large or files == scoped or (mode == "chat" and sorted(files) == sorted(scoped + [(SUITE, False)])),
                    "Unexpected file or access mode")
            # Ordinary prompts use one mode. Decide the fixture's action
            # from the goal, never by rewriting the provider's prompt.
            recent = ctx["recent"]
            managed = ctx["remaining_decisions"] is not None
            if large and not recent:
                response = dict(input_tokens=0, output_tokens=0, action=dict(
                    op="inspect", path=SOURCE, start=1, end=1, query=""))
            elif goal == MANY:
                if not recent or recent[-1]["op"] == "change":
                    action = dict(op="inspect", path=SOURCE, start=1, end=0, query="")
                else:
                    edits += 1
                    require(edits <= 5, "Expected to finish after five edits")
                    action = dict(op="change", base=ctx["base"], edits=[
                        dict(span=recent[-1]["result"]["span"], old=f"Grey{edits}", new=f"Gray{edits}")])
                response = dict(input_tokens=0, output_tokens=0, action=action)
            elif goal == LONG and inspected[managed] < read_count:
                inspected[managed] += 1
                line = inspected[managed]
                response = dict(input_tokens=0, output_tokens=0, action=dict(
                    op="inspect", path=SOURCE, start=line, end=line, query=""))
            elif recent and goal in (ASK, LONG):
                span = recent[-1]["result"]["span"]
                answer = ("The label is defined in the cited file." if goal == ASK else
                          "The last declaration is in the cited file.")
                response = dict(input_tokens=0, output_tokens=0,
                                action=dict(op="finish", answer=answer, refs=[span]))
            # The stock fixture normally ends at a passing contract. This
            # project has none. End after one edit without claiming a pass.
            elif recent and recent[-1]["op"] == "change":
                response = dict(input_tokens=0, output_tokens=0,
                                action=dict(op="finish", answer="Proposed a spelling change.", refs=[]))
            else:
                response = fixture(request, checkpoint)
            print(mode, response["action"]["op"], file=log)
            return response

    peer.decide_fixture = decide
    sys.argv[1:] = [str(directory), "--memory-mib", "128", "--fixture"]
    peer.main()


def exercise(binary, home, key, profile, read_count, expect_receipt_stop, guest):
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

    def replay(exit_code, managed):
        """Read a single new task through the same receipt path as /why."""
        journal, = journals() - saved
        saved.add(journal)
        require(key.encode() not in journal.read_bytes(), "Fixture secret in the journal")
        env = dict(HOME=str(home), PATH="")
        if managed:
            env["BOLT_MANAGED_POLICY"] = str(policy)
        proc = subprocess.run([binary, "--state", state, "--json", "explain", journal.stem],
                              env=env, cwd=project, timeout=10, capture_output=True)
        require(proc.returncode == exit_code and not proc.stderr and key.encode() not in proc.stdout,
                "Replay failed or exposed private fixture material")
        outcome = events(proc.stdout, journal.stem)[-1]
        return outcome

    def inspect(mode, status, exit_code, *, snapshot=original, reads=None, managed=True):
        outcome = replay(exit_code, managed)
        r = outcome["receipt"]
        usage = r["usage"]
        prop = status == "partial"
        require(outcome["status"] == r["status"] == status and outcome["exit"] == r["exit"] == exit_code
                and r["intent"] == mode and r["provider"] == "local" and r["local"]["fixture"]
                and r["review"] == "pending" and not r["host_changes"] and not r["unresolved_effects"]
                and not any(usage[k] for k in ("checks", "guest_attempts", "chatgpt_requests",
                                               "codex_invocations", "api_key_calls"))
                and usage["edits"] == int(prop) and r["contract"] is None
                and r["before"] is None and r["after"] is None,
                "Unexpected authority, verification or review in the saved receipt")
        require([(f["path"], f["editable"]) for f in r["scope"]] == [(SOURCE, mode != "ask")],
                "Approval differs from the recorded source scope")
        limits = r["limits"]
        if managed:
            require(limits["policy_id"] and limits["seconds"] == baseline["seconds"]
                    and limits["memory_mib"] == baseline["memory_mib"]
                    and limits["max_changes"] <= baseline["max_edits"]
                    and limits["max_model_calls"] == baseline["max_decisions"],
                    "Managed limits were lost in the recorded task")
        else:
            require(not limits.get("policy_id") and limits["memory_mib"] > 0
                    and all(limits[k] is None for k in ("seconds", "max_changes", "max_model_calls")),
                    "Unexpected time, edit or decision limit in ordinary chat")
        if prop:
            require(r["candidate"] and r["candidate"] != r["base"] and r["patch_bytes"] > 0
                    and r["first_eligible_us"] is None, "Expected a private, unverified proposal")
        elif status == "exhausted":
            require(not r["answer"] and not r["references"] and not r["patch_bytes"]
                    and usage["decisions"] == (limits["max_model_calls"] if managed else reads),
                    "Unexpected answer, edit or request after exhaustion")
        else:
            require(r["candidate"] is None and not r["patch_bytes"] and len(r["references"]) == 1
                    and r["references"][0]["revision"] == r["base"]
                    and r["references"][0]["path"] == SOURCE
                    and r["references"][0]["line"] == (reads or 1),
                    "Missing citation or unexpected change in an investigation")
        # An automatically prefetched span can save the first inspect request.
        actual = trace()[len(actions):]
        expected = ["change", "finish"] if prop else ["finish"]
        if status == "exhausted":
            expected = []
        if reads is not None:
            expected = ["inspect"] * reads + expected
        elif actual and actual[0] == "request " + mode + " inspect":
            expected.insert(0, "inspect")
        require(actual == ["request " + mode + " " + op for op in expected]
                and usage["local_requests"] == len(actual) == usage["decisions"],
                "Unexpected requests to the local fixture")
        actions.extend(actual)
        unchanged()
        require(tree(project) == snapshot, "Working source changed")
        return dict(intent=mode, status=status, actions=expected, checks=usage["checks"],
                    edits=usage["edits"], host_changes=r["host_changes"], review=r["review"])

    def send(chunk):
        require(os.write(fd, chunk) == len(chunk), "Short terminal input")

    def read(marker=PLAIN, timeout=10):
        try:
            screen = receive(fd, marker, timeout)
        except TimeoutError:
            raise TimeoutError("Missing expected chat prompt") from None
        require(key.encode() not in screen, "Fixture secret displayed")
        return screen

    options = ["chat", "--print", "--state", state, "--provider", "local", "--local-profile", profile]
    # Bare mode keeps the detailed, exact one-request review.
    with terminal(binary, home, options + ["--bare"], BOLT_LOCAL_SECRET=key,
                  BOLT_MANAGED_POLICY=str(policy)) as (proc, fd, _):
        def empty():
            send(b"/show\r")
            summary = read()
            require(b"No files selected" in summary and SOURCE.encode() not in summary,
                    "A one-use file selection was retained")
            unchanged()

        def local_preview(goal=CHANGE, mode="chat", buffered=b""):
            prefix = b"" if mode == "chat" else b"/" + mode.encode() + b" "
            send(prefix + goal + b"\r" + buffered)
            data = read(QUESTION)
            require(PREVIEW in data and not re.search(rb"Choose 1 or 2|Type [12] and press Enter"
                                                       rb"|\b[12] +(?:Ask a question|Make a change)", data)
                    and b"One request" not in data and SOURCE.encode() not in data,
                    "Unexpected mode choice or premature source preview")
            unchanged()

        def preview(goal=CHANGE, mode="chat"):
            local_preview(goal, mode)
            type_code(proc, fd, b"y")
            data = read(QUESTION)
            code, = re.findall(rb"Type ([0-9a-f]{8}) and press Enter", data)
            permission = b"read" if mode == "ask" else b"edit copy"
            edits = b"0" if mode == "ask" else b"1"
            require(code not in challenges and goal in data and b"local model" in data
                    and b"90 s" in data and b"1024 MiB" in data and b"4 decisions" in data
                    and re.search(rb"\b" + edits + rb" edits?\b", data)
                    and any(row.strip().split() == permission.split() + [SOURCE.encode()]
                            for row in data.splitlines()),
                    "Missing goal, permissions, route, managed limits or fresh challenge")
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
        # The previous numeric selectors must never grant access. Explicit
        # slash commands still narrow the permissions shown after local consent.
        for mode, text, digit in (("ask", ASK, b"1"), ("fix", CHANGE, b"2")):
            local_preview(text, mode)
            type_code(proc, fd, digit)
            require(b"cancel" in read().lower(), "Legacy numeric input authorized a preview")
            empty()
            cases.append("mismatched_slash_" + mode)
            preview(text, mode)
            rejected("cancel_slash_" + mode, b"\x03")
        local_preview(buffered=b"y\r")
        rejected("buffered_choice", b"\x03", True)
        send(b"/edit\r")
        read(PLAIN + CHANGE)
        local_preview(b"")
        rejected("restored_goal", b"\x03", True)
        local_preview()
        rejected("pasted_choice", b"\x1b[200~y\r/exit\r\x1b[201~\r", True)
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
            require(b"Test       src/label.test.ts" in data and b"Only for changes" in data
                    and b"before and after in the isolated Linux guest" in data,
                    "Missing conditional test or isolated before/after check")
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

        require(len(set(cases)) == len(cases) == 17, "Incomplete confirmation coverage")

        def check_proposal(result):
            require(all(t in result for t in (b"Grey", b"Gray", b"checkout untouched"))
                    and b"unverified" in result.lower() and b"Verified for" not in result,
                    "The private change or its verification limitation was not shown automatically")

        def approved(goal, mode="chat"):
            code, _ = preview(goal, mode)
            type_code(proc, fd, code)
            result = read()
            if goal == ASK:
                require(b"Answered" in result and b"defined in the cited file" in result
                        and SOURCE.encode() in result, "The agent did not cite its answer")
                task = inspect(mode, "answered", 0)
            else:
                check_proposal(result)
                task = inspect(mode, "partial", 5)
            empty()
            return task

        investigation = approved(ASK)
        proposal = approved(CHANGE)
        send(b"/review\r")
        review = read()
        require(b"Grey" in review and b"Gray" in review and b"Verified for" not in review,
                "The full proposal cannot be reopened")
        unchanged()
        explicit = {"ask": approved(ASK, "ask"), "fix": approved(CHANGE, "fix")}

        # Existing scope must not expand into a whole-project preview, and
        # plain text must still be able to use the private edit permission.
        other = project / "other.ts"
        other.write_bytes(b"export const unrelated = true;\n")
        restricted = tree(project)
        send(b"/file " + SOURCE.encode() + b"\r")
        selected = read()
        require(SOURCE.encode() in selected and b"other.ts" not in selected,
                "Explicit single-file selection failed")
        unchanged()
        send(CHANGE + b"\r")
        result = read()
        require(QUESTION not in result and b"other.ts" not in result, "Explicit scope expanded")
        check_proposal(result)
        preselected = inspect("chat", "partial", 5, snapshot=restricted)
        send(b"/clear\r")
        read()
        empty()
        other.unlink()
        send(b"/exit\r")
    unchanged()
    require(tree(project) == original, "Working source changed on exit")

    # Run the same task with and without the synthetic managed policy.
    # Only the managed run should stop at four calls.
    source.write_bytes(b"".join(f"export const value{i} = {i};\n".encode() for i in range(1, read_count + 1)))
    long_source = tree(project)
    for managed in (True, False):
        settings = {"BOLT_MANAGED_POLICY": str(policy)} if managed else {}
        with terminal(binary, home, options, BOLT_LOCAL_SECRET=key, **settings) as (_, fd, _):
            greeting = read()
            require(b"No files selected" in greeting and (b"No task limit" in greeting) == (not managed),
                    "Unexpected selection or task limits after restart")
            send(b"/file " + SOURCE.encode() + b"\r")
            require(SOURCE.encode() in read(), "Cannot select the longer fixture")
            unchanged()
            send(LONG + b"\r")
            answer = read(timeout=max(10, read_count // 4))
            if managed:
                require(b"decision limit" in answer.lower(), "Missing managed stop reason")
                limited = inspect("chat", "exhausted", 3, snapshot=long_source,
                                  reads=baseline["max_decisions"])
            elif expect_receipt_stop:
                done = len(trace()) - len(actions)
                require(b"Receipt space is low" in answer and 128 < done <= read_count,
                        f"Expected a clean storage stop after a long chat, got {done} requests")
                long_task = inspect("chat", "exhausted", 3, snapshot=long_source,
                                    reads=done, managed=False)
            else:
                require(b"Answered" in answer and b"last declaration" in answer,
                        f"Ordinary chat stopped after {len(trace()) - len(actions)} requests: {answer[-500:]!r}")
                long_task = inspect("chat", "answered", 0, snapshot=long_source,
                                    reads=read_count, managed=False)
            send(b"/exit\r")
        unchanged()
        require(tree(project) == long_source, "Working source changed in the longer session")
    # Same files, same contract, same plain input box. A question needs no
    # baseline. The repair must try every candidate, including edit five.
    source.write_bytes(BODY.replace(b"Grey", b"Grey1 Grey2 Grey3 Grey4 Grey5"))
    numbered = tree(project)
    contract = home / "labels.json"
    contract.write_text(json.dumps(dict(kind="text", cases=[
        dict(name="old", path=SOURCE, literal="Grey", before=5, after=0),
        dict(name="new", path=SOURCE, literal="Gray", before=0, after=5),
        dict(name="untouched", path=SOURCE, literal="keep = 42", before=1, after=1)])))
    scoped = options + ["--file", SOURCE, "--contract", contract]
    checked = []
    with terminal(binary, home, scoped, BOLT_LOCAL_SECRET=key) as (_, fd, _):
        read()
        for goal, status, checks, edits in [(ASK, "answered", 0, 0), (MANY, "verified", 6, 5)]:
            send(goal + b"\r")
            screen = read()
            require((b"Answered" if not edits else b"Verified for this contract") in screen,
                    f"Unexpected task result with a selected contract: {screen[-600:]!r}")
            r = replay(0, False)["receipt"]
            usage = r["usage"]
            require(r["intent"] == "chat" and r["status"] == status and r["contract"]
                    and usage["checks"] == checks and usage["edits"] == edits
                    and not usage["guest_attempts"] and r["limits"]["max_guest_runs"] is None
                    and not r["host_changes"] and tree(project) == numbered, "Incorrect chat evidence")
            require((r["before"] is not None) == (r["after"] is not None) == bool(edits)
                    and bool(r["patch_bytes"]) == bool(edits), "Unexpected check or patch")
            actual = trace()[len(actions):]
            require(len(actual) == usage["decisions"] == usage["local_requests"]
                    and actual.count("request chat change") == edits, "Unexpected fixture requests")
            actions.extend(actual)
            unchanged()
            checked.append(dict(status=status, checks=checks, edits=edits))
        send(b"/exit\r")
    # A contrary baseline is not permission for an unverified change.
    source.write_bytes(BODY)
    with terminal(binary, home, scoped, BOLT_LOCAL_SECRET=key) as (_, fd, _):
        read()
        send(CHANGE + b"\r")
        require(b"did not match the required baseline" in read(), "Missing baseline diagnosis")
        blocked = replay(5, False)["receipt"]
        require(blocked["status"] == "partial" and blocked["before"] and not blocked["after"]
                and blocked["usage"]["checks"] == 1 and not blocked["usage"]["edits"]
                and not blocked["patch_bytes"] and not blocked["host_changes"] and tree(project) == original,
                "An edit was installed after a mismatched baseline")
        actions.extend(trace()[len(actions):])
        unchanged()
        send(b"/exit\r")
    guest_results = []
    if guest:
        # A real Node assertion runs inside the pinned guest. The earlier
        # question in the same session must not boot that guest.
        source.write_bytes(BODY)
        (project / SUITE).write_text(
            "import test from 'node:test';\nimport assert from 'node:assert/strict';\n"
            "import { color, keep } from './label.ts';\n"
            "test('label', () => assert.equal(color, 'Gray'));\n"
            "test('keep', () => assert.equal(keep, 42));\n")
        pinned = tree(project)
        scoped = options + ["--file", SOURCE, "--test", SUITE, "--focus", SOURCE]
        with terminal(binary, home, scoped, BOLT_LOCAL_SECRET=key) as (_, fd, _):
            read()
            for goal, status, runs in [(ASK, "answered", 0), (CHANGE, "verified", 2)]:
                send(goal + b"\r")
                screen = read(timeout=150)
                require((b"Answered" if not runs else b"Verified for this contract") in screen,
                        f"Unexpected guest task result: {screen[-700:]!r}")
                r = replay(0, False)["receipt"]
                usage = r["usage"]
                require(r["intent"] == "chat" and r["status"] == status and r["contract"]
                        and usage["checks"] == usage["guest_attempts"] == runs
                        and usage["edits"] == int(bool(runs)) and not r["host_changes"]
                        and bool(r["before"]) == bool(r["after"]) == bool(runs)
                        and tree(project) == pinned, "Incorrect guest execution or source mutation")
                actions.extend(trace()[len(actions):])
                unchanged()
                guest_results.append(dict(status=status, runs=runs))
            send(b"/exit\r")
    # Exercise the four permission choices through the real terminal.
    suite.unlink(missing_ok=True)
    source.write_bytes(BODY)
    initial = tree(project)
    def offer(*, managed=False):
        send(ASK + b"\r")
        data = receive(fd, b"then Enter")
        require(b"Trust this project?" in data and b"[o]" not in data
                and b"[r] Read only" in data and b"Saved for this project" in data
                and (b"Managed policy limits" in data) is managed
                and all((label in data) is not managed
                        for label in (b"[y] Trusted", b"[s] Sandboxed", b"[f] Full access", b"This chat only"))
                and b"untracked" in data and b"Type " not in data and SOURCE.encode() not in data,
                "Expected one compact prompt before reading files")

    def answer():
        data = receive(fd, PLAIN, 8)
        require(b"The label is defined" in data and b"Review request" not in data
                and b"Type " not in data and b"Trust this project?" not in data
                and b"Local preview" not in data and b"Endpoint" not in data
                and key.encode() not in data, f"Unexpected chat result {data[-400:]!r}")

    def grants():
        return list(state.glob("trust-*.v1"))

    with terminal(binary, home, options, BOLT_LOCAL_SECRET=key) as (proc, fd, _):
        read()
        before = trace(), journals()
        offer()
        type_code(proc, fd, b"no")
        require(b"cancelled" in read() and not grants() and (trace(), journals()) == before,
                "Declining trust with a suffix authorized work")
        for denied in (b"\x1b[200~y\r\x1b[201~\r", b"y\r", b"\x03"):
            offer()
            send(denied)
            require(b"cancelled" in read() and not grants() and (trace(), journals()) == before,
                    "A cancelled, pasted or batched choice authorized work")
        offer()
        type_code(proc, fd, b"o")
        require(b"cancelled" in read() and not grants() and (trace(), journals()) == before,
                "The removed shortcut granted access")
        offer()
        type_code(proc, fd, b"y")
        answer()
        grant, = grants()
        require((grant.stat().st_mode & 0o077) == 0 and grant.stat().st_size == 97,
                "Unexpected trust record or permissions")
        send(CHANGE + b"\r")
        patch = receive(fd, PLAIN, 8)
        require(b"Gray" in patch and b"Unverified patch" in patch and b"/review" in patch
                and b"Type " not in patch and b"Saved to project" in patch
                and source.read_bytes() == BODY.replace(b"Grey",b"Gray"), f"Direct edit failed {patch[-700:]!r}")
        require(any(p.read_bytes() == BODY for p in state.glob("*-original/*.before")), "Missing backup")
        send(b"/exit\r")

    source.write_bytes(BODY + b"// changed in the meantime\n")
    with terminal(binary, home, options, BOLT_LOCAL_SECRET=key) as (_, fd, _):
        read()
        send(ASK + b"\r")
        answer()
        send(b"/exit\r")

    before = trace(), journals()
    trust_before = {file: file.read_bytes() for file in grants()}
    with terminal(binary, home, options, BOLT_LOCAL_SECRET=key, BOLT_MANAGED_POLICY=str(policy)) as (proc, fd, _):
        read()
        for hidden in (b"y", b"s", b"f"):
            offer(managed=True)
            type_code(proc, fd, hidden)
            denial = read()
            require(b"Managed policy denied" in denial or b"unavailable with managed policy" in denial,
                    "Hidden shortcut bypassed policy")
            require({file: file.read_bytes() for file in grants()} == trust_before
                    and (trace(), journals()) == before, "Hidden choice changed trust or dispatched work")
        send(b"/exit\r")

    config = profile.read_bytes()
    try:
        changed = json.loads(config)
        changed["model_sha256"] = "a" * 64
        profile.write_text(json.dumps(changed))
        with terminal(binary, home, options, BOLT_LOCAL_SECRET=key) as (proc, fd, _):
            read()
            offer()
            profile.write_bytes(config)
            type_code(proc, fd, b"y")
            require(b"model changed" in read(), "A changed model was approved while the dialog was open")
            send(b"/exit\r")
    finally:
        profile.write_bytes(config)

    with terminal(binary, home, options + ["--bare"], BOLT_LOCAL_SECRET=key) as (_, fd, _):
        read()
        send(ASK + b"\r")
        require(PREVIEW in read(QUESTION), "Bare mode reused saved permissions")
        send(b"\x03")
        read()
        send(b"/exit\r")

    project.rename(home / "original")
    source.parent.mkdir(parents=True)
    source.write_bytes(BODY)
    with terminal(binary, home, options, BOLT_LOCAL_SECRET=key) as (_, fd, _):
        read()
        offer()
        send(b"\x03")
        read()
        send(b"/exit\r")
    project.rename(home / "replacement")
    (home / "original").rename(project)
    with terminal(binary, home, options, BOLT_LOCAL_SECRET=key) as (_, fd, _):
        read()
        send(b"/untrust\r")
        require(b"Project trust removed" in read() and not grants(), "Failed to revoke project trust")
        offer()
        send(b"\x03")
        read()
        send(b"/exit\r")
    require((trace(), journals()) == before, "A stale or revoked grant reached the provider")
    with terminal(binary, home, options, BOLT_LOCAL_SECRET=key) as (proc, fd, _):
        read()
        offer()
        type_code(proc, fd, b"y")
        answer()
        actions_before = len(trace())
        hold = profile.parent / "hold"
        hold.touch()
        try:
            send(ASK + b"\r")
            deadline = time.monotonic() + 5
            while not (profile.parent / "waiting").exists():
                require(time.monotonic() < deadline, "No in-flight request to revoke")
                time.sleep(.01)
            with terminal(binary, home, options, BOLT_LOCAL_SECRET=key) as (_, other, _):
                receive(other, PLAIN)
                os.write(other, b"/untrust\r")
                require(b"Project trust removed" in receive(other, PLAIN), "Concurrent revocation failed")
                os.write(other, b"/exit\r")
        finally:
            hold.unlink()
        result = receive(fd, PLAIN)
        require(b"trust was revoked" in result and len(trace()) == actions_before + 1 and not grants(),
                f"An in-flight request reused revoked trust {result[-400:]!r}")
        send(b"/exit\r")
    # Permission tests with a working set that exceeds both former caps.
    for index in range(100):
        (project / f"extra{index}.ts").write_bytes(b"// " + b"x" * 5000 + b"\n")
    changed = tree(project)
    with terminal(binary, home, options, BOLT_LOCAL_SECRET=key) as (proc, fd, _):
        read()
        offer()
        type_code(proc, fd, b"r")
        answer()
        send(b"/fix " + CHANGE + b"\r")
        require(b"Read only" in read() and tree(project) == changed, "Read-only allowed a fix")
        send(b"/project " + os.fsencode(home / "replacement") + b"\r")
        require(b"Full access" in read(), "Read-only changed roots")
        send(b"/exit\r")
    with terminal(binary, home, options, BOLT_LOCAL_SECRET=key) as (proc, fd, _):
        read()
        send(ASK + b"\r")
        answer()
        require(trace()[-1].startswith("request ask"), "Persisted read-only chat allowed writes")
        incoming, outgoing = home / "other one", home / "other two"
        incoming.mkdir()
        outgoing.mkdir()
        (incoming / "note.txt").write_text("Note one\n")

        def permissions(key):
            before = trace(), journals()
            send(b"/permissions\r")
            prompt = receive(fd, b"then Enter")
            require(b"permissions" in prompt.lower() and b"unsandboxed" in prompt
                    and b"Full access" in prompt, "Missing permission selector or warning")
            type_code(proc, fd, key)
            read()
            require(before == (trace(), journals()), "Permission change sent a request")

        def denied(prefix=b""):
            send(prefix + DENY + b"\r")
            reply = read()
            require(b"Blocked" in reply and (b"Full access" in reply or b"listed live operations" in reply
                    or b"cannot change or execute code" in reply)
                    and not (outgoing / "denied").exists(), f"Unprotected host dispatch {reply[-500:]!r}")

        def view_external(allowed):
            before = trace(), journals()
            send(b"/view " + os.fsencode(incoming / "note.txt") + b"\r")
            output = read()
            require((b"Note one" in output) == allowed and (trace(), journals()) == before,
                    f"Unexpected external preview {output[-350:]!r}")

        denied()
        view_external(False)
        permissions(b"f")
        view_external(True)
        send(ASK + b"\r")
        answer()
        denied(b"/ask ")
        saved = journals()
        send(HOST + b"\r")
        result = read()
        require(b"Copied the note" in result and (outgoing / "result.txt").read_text() == "Note one\n"
                and tree(project) == changed, f"Cross-folder task failed {result[-650:]!r}")
        receipt = replay(5, False)["receipt"]
        require(receipt["host_commands"] == 1 and receipt["host_changes"] is None
                and receipt["references"][0]["live"] and receipt["status"] == "partial",
                "Uncertain host changes presented as verified")
        permissions(b"y")
        view_external(False)
        denied()
        permissions(b"r")
        denied()
        send(ASK + b"\r")
        answer()
        permissions(b"f")
        # A cached label must not keep authority after revocation in another terminal.
        with terminal(binary, home, options, BOLT_LOCAL_SECRET=key) as (_, other, _):
            receive(other, PLAIN)
            os.write(other, b"/untrust\r")
            require(b"Project trust removed" in receive(other, PLAIN), "Revocation failed")
            os.write(other, b"/exit\r")
        view_external(False)
        send(b"/project " + os.fsencode(home / "replacement") + b"\r")
        require(b"Full access has expired" in read(), "Expired permission changed roots")
        permissions(b"f")
        send(b"/project " + os.fsencode(home / "replacement") + b"\r")
        require(b"Folder changed" in read(), "Explicit folder change failed")
        send(b"/exit\r")
    with terminal(binary, home, options, BOLT_LOCAL_SECRET=key) as (proc, fd, _):
        read()
        offer()
        type_code(proc, fd, b"y")
        answer()
        send(CHANGE + b"\r")
        patch = receive(fd, PLAIN)
        require(b"Saved to project" in patch and b"Gray" in source.read_bytes(),
                f"Large trusted edit failed {patch[-500:]!r}")
        send(b"/review\r")
        review = receive(fd, PLAIN)
        require(b"saved to project" in review and b"checkout untouched" not in review
                and b"Stale evidence" not in review, f"Incorrect review {review[-350:]!r}")
        source.write_bytes(BODY)
        (profile.parent / "waiting").unlink()
        hold.touch()
        try:
            send(CHANGE + b"\r")
            deadline = time.monotonic() + 5
            while not (profile.parent / "waiting").exists():
                require(time.monotonic() < deadline, "No request before the competing save")
                time.sleep(.01)
            external = BODY + b"// editor save\n"
            source.write_bytes(external)
        finally:
            hold.unlink()
        failed = receive(fd, PLAIN)
        require(source.read_bytes() == external and b"Saved to project" not in failed,
                "The agent overwrote a competing save")
        send(b"/exit\r")
    return dict(project_trust="read only, trusted, full access, restart, changed policy, changed model, bare, replaced folder, concurrent revocation",
                schema="bolt.terminal-goal/2", binary=sha(binary), script=sha(HERE),
                inference=False, transport="authenticated Unix fixture socket",
                rejected_before_dispatch=cases, investigation=investigation, proposal=proposal,
                explicit=explicit, preselected=preselected, limited=limited, long_task=long_task,
                same_contract=checked, mismatched_baseline=blocked["status"], linux_guest=guest_results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--guest", action="store_true",
                        help="Also exercise checked TypeScript edits with the pinned offline Linux guest")
    parser.add_argument("--long-reads", type=int, default=DEFAULT_READS,
                        help="Use 128 for a long successful task, 256 to test receipt capacity")
    parser.add_argument("--expect-receipt-stop", action="store_true",
                        help="Require a storage stop with a replayable receipt, not a completed answer")
    args = parser.parse_args()
    if not DEFAULT_READS <= args.long_reads <= 256:
        parser.error("--long-reads must be in 13..256")
    binary = args.binary.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="bh-goal-") as tmp:
        home = Path(tmp).resolve()
        key = secrets.token_hex(32)
        profile = home / "peer/profile.json"
        command = [sys.executable, "-ISB", HERE, "--worker", profile.parent, str(args.long_reads)]
        peer = subprocess.Popen(command, cwd=home, env=dict(HOME=str(home), PATH="", BOLT_LOCAL_SECRET=key),
                                stdout=subprocess.PIPE, text=True)
        try:
            require(select.select([peer.stdout], [], [], 5)[0] and peer.stdout.readline().strip() == str(profile),
                    "The local fixture did not start")
            result = exercise(binary, home, key, profile, args.long_reads, args.expect_receipt_stop, args.guest)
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
        worker(Path(sys.argv[2]), int(sys.argv[3]))
    else:
        main()
