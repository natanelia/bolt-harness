"""Exercise scripted edits and reject broken links, grants, acknowledgments and receipts."""
from copy import deepcopy
import unittest
from unittest.mock import patch

import edit_task_peer as peer
from edit_task_audit import proof, texts
from test_read_task_peer import request as read_request

CYCLE = 7
SOURCE, AFTER = texts(CYCLE)
ARM_NAMES = tuple(peer.TOOLS)
INVALID = (ValueError, TypeError, KeyError, IndexError)
CODEX_OUTPUT = ("Wall time: 0.0000 seconds\nOutput:\nExit code: 0\nWall time: 0.1 seconds\nOutput:\n"
                "Success. Updated the following files:\nM label.py\n")


def body(arm, turn):
    request = read_request(arm, second=bool(turn))
    if arm == "bolt":
        context = peer.decode(request["prompt"].splitlines()[-1])
        context.update(goal=peer.PROMPT, mode="fix")
        if turn:
            item, = context["recent"]
            item["result"].update(editable=True, text=SOURCE, end=5)
        request["prompt"] = peer.encode(context).decode()
    else:
        history = request["input" if arm == "codex" else "messages"]
        history[0]["content"][0]["text"] = peer.PROMPT
        if arm == "codex":
            if turn:
                history[-1]["output"] = "Process exited with code 0\nOutput:\n" + SOURCE
            if turn == 2:
                history.extend([
                    dict(type="function_call", name="exec_command", call_id="call_edit",
                         arguments=peer.encode(dict(cmd=peer.CODEX_EDIT)).decode()),
                    dict(type="function_call_output", call_id="call_edit", output=CODEX_OUTPUT)])
        else:
            name = peer.TOOLS[arm][1]
            request["tools"].append(dict(name=name))
            if turn:
                text = SOURCE if arm == "pi" else "\n".join(f"{i}\t{line}" for i, line in enumerate(
                    SOURCE.split("\n"), 1))
                history[-1]["content"][0]["content"] = text
            if turn == 2:
                history.extend([
                    dict(role="assistant", content=[dict(type="tool_use", id="toolu_edit", name=name,
                                                         input=peer.edit_arguments(arm))]),
                    dict(role="user", content=[dict(type="tool_result", tool_use_id="toolu_edit",
                                                    content=peer.MESSAGES[arm])])])
    return request


def reply(exchange, request):
    return exchange.reply(request, len(peer.encode(request)))


def transcript(rows):
    return b"".join(peer.encode(item) + b"\n" for item in rows)


def receipt():
    task = "c"*32
    hashes = proof(SOURCE, AFTER, "5"*64)
    usage = dict(checks=2, decisions=2, edits=1, local_requests=2, chatgpt_requests=0,
                 api_key_calls=0, guest_attempts=0, codex_invocations=0, invalid_actions=0)
    record = dict(schema="bolt.receipt/1", task=task, status="verified", exit=0, host_changes=False,
                  unresolved_effects=[], provider="local", local={"fixture": True}, usage=usage,
                  scope=[dict(editable=True, path="label.py", create=False, bytes=len(SOURCE))], **hashes)
    rows = []
    for i, key in enumerate(("before", "after")):
        grade = dict(revision=hashes[("base", "candidate")[i]], contract=hashes["contract"],
                     baseline=i == 0, skips=0, passed=3, total=3, failures=[], observed_digest=hashes[key])
        record[key] = grade
        rows.append(dict(event="progress", operation="evidence", data=deepcopy(grade)))
    rows.insert(1, dict(event="progress", operation="change", data=dict(
        base="r1", revision=hashes["candidate"], patch_bytes=hashes["patch_bytes"])))
    rows.append(dict(event="terminal", receipt=record, exit=0, status="verified"))
    return [dict(task=task, schema="bolt.event/1", seq=i, **row) for i, row in enumerate(rows, 1)]


def codex():
    items = [
        dict(type="error", message=peer.read.CODEX_METADATA_WARNING),
        dict(type="command_execution", exit_code=0, status="completed", aggregated_output=SOURCE),
        dict(type="file_change", status="completed", changes=[dict(path="/work/label.py", kind="update")]),
        dict(type="agent_message", text="done"),
    ]
    return [dict(type="item.completed", item=item) for item in items] + [dict(type="turn.completed")]


class NativeToolProtocol(unittest.TestCase):
    def test_bounded_request_count_and_fixed_commands(self):
        for arm in ARM_NAMES:
            with self.subTest(arm=arm):
                exchange = peer.Exchange(arm, CYCLE)
                reply(exchange, body(arm, 0))
                edit = reply(exchange, body(arm, 1))
                self.assertEqual(exchange.read_hash, peer.sha(SOURCE))
                if arm == "bolt":
                    self.assertEqual(edit["action"], {"op": "change", "base": "r0", "edits": [
                        {"span": "s1", "old": 'LABEL = "Grey"', "new": 'LABEL = "Gray"'}]})
                else:
                    events = [peer.decode(s[6:]) for s in edit.splitlines() if s.startswith(b"data: ")]
                    if arm == "codex":
                        change, = events[-1]["response"]["output"]
                        self.assertEqual(peer.decode(change["arguments"]), {"cmd": peer.CODEX_EDIT})
                        self.assertEqual(change["call_id"], "call_edit")
                    else:
                        args = peer.decode(events[2]["delta"]["partial_json"])
                        self.assertEqual(args, peer.edit_arguments(arm))
                        self.assertEqual(events[1]["content_block"]["id"], "toolu_edit")
                    reply(exchange, body(arm, 2))
                with self.assertRaises(ValueError):
                    reply(exchange, body(arm, 1))

    def test_rounded_zero_duration_keeps_every_other_acknowledgement_check(self):
        request = body("codex", 2)
        ack = request["input"][-1]
        ack["output"] = CODEX_OUTPUT.replace("0.1 seconds", "0 seconds")
        peer.acknowledgement("codex", request, SOURCE)
        for wrong in ("", "-0", "1e10", "0 seconds", "0.", "nan", "0\\n"):
            ack["output"] = CODEX_OUTPUT.replace("0.1 seconds", wrong + " seconds")
            with self.subTest(wrong=wrong), self.assertRaises(INVALID):
                peer.acknowledgement("codex", request, SOURCE)

    def test_change_requires_complete_authorized_read(self):
        for arm in ARM_NAMES:
            exchange = peer.Exchange(arm, CYCLE)
            reply(exchange, body(arm, 0))
            data = body(arm, 1)
            if arm == "bolt":
                state = peer.decode(data["prompt"])
                state["recent"][0]["result"]["editable"] = False
                data.update(prompt=peer.encode(state).decode())
            elif arm == "codex":
                data["input"][-1]["output"] = data["input"][-1]["output"].rstrip()
            else:
                data["messages"][-1]["content"][0]["tool_use_id"] = "unlinked"
            with self.subTest(arm=arm), self.assertRaises(INVALID):
                reply(exchange, data)

    def test_one_wrong_acknowledgment_or_misleading_model_result(self):
        for arm in ("pi", "claude", "codex"):
            for broken in ("id", "command", "failure", "output", "extra_call"):
                request = body(arm, 2)
                entries = request["input" if arm == "codex" else "messages"]
                call, result = entries[-2:]
                if arm == "codex":
                    if broken == "id":
                        call["call_id"] = "unrelated"
                    elif broken == "command":
                        call["arguments"] = '{"cmd":"echo done"}'
                    elif broken == "failure":
                        result["output"] = CODEX_OUTPUT.replace("code: 0", "code: 1")
                    elif broken == "output":
                        result["output"] = CODEX_OUTPUT.replace("label.py", "other.py")
                else:
                    tool, = call["content"]
                    response, = result["content"]
                    if broken == "id":
                        response["tool_use_id"] = "unrelated"
                    elif broken == "command":
                        tool["input"]["replace_all"] = True
                    elif broken == "failure":
                        response["is_error"] = True
                    elif broken == "output":
                        response["content"] = "done"
                if broken == "extra_call":
                    entries.insert(-2, deepcopy(call))
                with self.subTest(arm=arm, broken=broken), self.assertRaises(INVALID):
                    peer.acknowledgement(arm, request, SOURCE)

    def test_only_reviewed_tool_rights_are_selected(self):
        for arm, args in {
            "bolt": ["--local-profile", "/home/bench/peer/profile.json"],
            "pi": ["--tools", "read", peer.read.PROMPT],
            "claude": ["--tools", "Read", "--allowedTools", "Read", "--max-turns", "2", peer.read.PROMPT],
            "codex": ["--sandbox", "read-only", "--ephemeral", peer.read.PROMPT],
        }.items():
            with patch.object(peer.read, "arguments", return_value=args):
                argv = peer.arguments(peer.Exchange(arm, 1))
                self.assertIn(peer.PROMPT, argv)
                if arm == "bolt":
                    self.assertEqual(argv[argv.index("--file")+1], "label.py")
                    self.assertEqual(argv[argv.index("--contract")+1], "/contract/counts.json")
                elif arm == "codex":
                    self.assertEqual(argv[argv.index("--sandbox")+1], "workspace-write")
                    self.assertIn("--ephemeral", argv)
                else:
                    self.assertEqual(argv[argv.index("--tools")+1], ",".join(peer.TOOLS[arm]))
                    if arm == "claude":
                        self.assertEqual(argv[argv.index("--allowedTools")+1], "Read,Edit")

    def test_codex_needs_actual_file_change_and_only_expected_metadata_warning(self):
        rows = codex()
        self.assertEqual(peer.delivery("codex", transcript(rows), SOURCE), (len(transcript(rows[:-1])), True))
        self.assertEqual(peer.delivery("codex", transcript(rows[1:]), SOURCE),
                         (len(transcript(rows[1:-1])), False))
        for damage in (lambda r: r[0]["item"].update(message="error"), lambda r: r.pop(2),
                       lambda r: r[2]["item"]["changes"][0].update(kind="delete"),
                       lambda r: r[2]["item"].update(status="failed"),
                       lambda r: r[1]["item"].update(exit_code=False), lambda r: r.pop(3)):
            corrupt = codex()
            damage(corrupt)
            with self.assertRaises(INVALID):
                peer.delivery("codex", transcript(corrupt), SOURCE)

    def test_receipt_and_progress_bind_to_one_verified_edit(self):
        rows = receipt()
        _, actual, end = peer.bolt_receipt(transcript(rows), SOURCE)
        self.assertEqual(end, len(transcript(rows[:2])))
        self.assertEqual(actual, proof(SOURCE, AFTER, "5"*64))
        for damage in (lambda r: r[0]["data"].update(skips=1), lambda r: r[2]["data"].update(revision="f"*64),
                       lambda r: r[1]["data"].update(base="r2"),
                       lambda r: r[-1]["receipt"].update(host_changes=True),
                       lambda r: r[-1]["receipt"]["usage"].update(checks=1),
                       lambda r: r[-1]["receipt"]["usage"].update(api_key_calls=1),
                       lambda r: r[-1]["receipt"].update(unresolved_effects=["pending"]),
                       lambda r: r[-1]["receipt"].update(provider="session"),
                       lambda r: r[-1]["receipt"]["scope"][0].update(editable=False)):
            corrupt = receipt()
            damage(corrupt)
            with self.assertRaises(INVALID):
                peer.bolt_receipt(transcript(corrupt), SOURCE)


if __name__ == "__main__":
    unittest.main()
