"""Offline adapter tests. No subprocess, provider, model or host project access."""
import hashlib
import io
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pilot import local, local_worker as worker


class LocalPair(unittest.TestCase):
    def test_codex_all_visible_fields_preserved(self):
        fields = dict(instructions="full", input=[dict(role="user", content="task")],
                      tools=[dict(type="function", name="exec_command"), dict(name="other")],
                      tool_choice="auto", parallel_tool_calls=True, reasoning=dict(effort="high"),
                      text=dict(format="text"))
        body = dict(fields, model="adapter", metadata=dict(private="excluded"))
        request = worker.provider_request("codex", body)
        self.assertEqual(worker.decode(request["prompt"][len(worker.ADAPTER):]), fields)
        self.assertEqual(request["max_tokens"], 4096)
        self.assertNotIn("excluded", request["prompt"])
        del body["instructions"]  # Some revisions put instructions inside input.
        self.assertIn("task", worker.provider_request("codex", body)["prompt"])

    def test_bolt_schema_and_exact_prompt(self):
        raw = dict(model="local", prompt="line1\nline2", max_tokens=4096, response_schema=dict(type="object"))
        self.assertEqual(worker.provider_request("bolt", raw), {k: v for k, v in raw.items() if k != "model"})
        with self.assertRaises(ValueError):
            worker.provider_request("bolt", dict(raw, cache_scope="private"))

    def test_only_fixed_tool_arguments_are_deliverable(self):
        call = local.scripted("codex", "read", 17, 0)
        self.assertTrue(worker.approved("codex", "read", 0, call["action"]))
        self.assertFalse(worker.approved("codex", "read", 1, call["action"]))
        self.assertFalse(worker.approved("codex", "read", 0, dict(call["action"], workdir="/other")))
        for value in ("cat /work/other.py", "cat label.py", "cat /work/label.py\n", "", None,
                      "cat /work/label.py && echo test", worker.edit.CODEX_EDIT, {"cmd": worker.READ}):
            action = dict(name="exec_command", arguments=dict(cmd=value))
            self.assertFalse(worker.approved("codex", "read", 0, action))
            with self.assertRaises(ValueError):
                worker.responses("read", 0, dict(call, action=action))
        change = local.scripted("codex", "edit", 17, 1)
        self.assertTrue(worker.approved("codex", "edit", 1, change["action"]))
        for task, turn in (("read", 1), ("edit", 0), ("edit", 2)):
            self.assertFalse(worker.approved("codex", task, turn, change["action"]))
        change["action"]["arguments"]["cmd"] += "\n"
        self.assertFalse(worker.approved("codex", "edit", 1, change["action"]))

    def test_bolt_private_change_and_bounded_read_only(self):
        inspect = local.scripted("bolt", "edit", 17, 0)["action"]
        self.assertTrue(worker.approved("bolt", "edit", 0, inspect))
        for other in (dict(start=True), dict(end=-1), dict(query="other"), dict(path="other.py"),
                      dict(op="run"), dict(path="../label.py"), dict(unknown=True)):
            self.assertFalse(worker.approved("bolt", "edit", 0, dict(inspect, **other)))
        action = local.scripted("bolt", "edit", 17, 1)["action"]
        self.assertTrue(worker.approved("bolt", "edit", 1, action))
        self.assertFalse(worker.approved("bolt", "read", 1, action))
        action["edits"][0]["new"] = "anything else"
        self.assertFalse(worker.approved("bolt", "edit", 1, action))

    def test_authored_answer_and_observed_usage_are_preserved(self):
        answer = dict(action=dict(answer="unhelpful"), input_tokens=43, output_tokens=2)
        payload = worker.responses("read", 1, answer)
        events = [worker.decode(line[6:]) for line in payload.splitlines() if line.startswith(b"data: ")]
        self.assertEqual(events[2]["delta"], "unhelpful")
        self.assertEqual(events[-1]["response"]["usage"], dict(input_tokens=43, output_tokens=2, total_tokens=45))
        for value in ("", True, "a" * 4097, 0, []):
            self.assertFalse(worker.approved("codex", "read", 1, dict(answer=value)))

    def test_fixture_protocol_is_exact_and_never_executes_an_unsupported_action(self):
        for turn in range(3):
            reply = local.scripted("codex", "edit", 17, turn)
            self.assertEqual(worker.responses("edit", turn, reply), worker.edit.stream("codex", turn))
        exchange = worker.Exchange("codex", "read", 17, worker.read.MODEL)
        body = dict(model=worker.read.MODEL, stream=True, input=[dict(role="user", content=[
            dict(type="input_text", text=worker.read.PROMPT)])], tools=[dict(name="exec_command")])
        forbidden = local.scripted("codex", "edit", 17, 1)
        fake = types.SimpleNamespace(buffer=io.BytesIO(worker.encode(forbidden) + b"\n"))
        with patch.object(worker, "send") as send, patch.object(sys, "stdin", fake), \
                patch.object(worker, "responses") as output:
            with self.assertRaises(ValueError):
                exchange.reply(body, len(worker.encode(body)))
            self.assertEqual(exchange.reason, "unsupported_action")
            self.assertEqual(exchange.rejected_action, "unauthorized_command")
            self.assertTrue(exchange.failed)
            output.assert_not_called()
            self.assertNotIn(worker.read.fixture(17)[1], send.call_args.args[0]["request"]["prompt"])
            with self.assertRaises(ValueError):
                exchange.reply(body, len(worker.encode(body)))
            send.assert_called_once()

    def test_an_incorrect_native_answer_is_not_repaired_by_the_script(self):
        exchange = worker.Exchange("codex", "read", 17, worker.read.MODEL)
        native = dict(model=worker.read.MODEL, stream=True, input=[dict(role="user", content=[
            dict(type="input_text", text=worker.read.PROMPT)])], tools=[dict(name="exec_command")])
        answer = dict(input_tokens=34, output_tokens=2, action={"answer": "incorrect"})
        fake = types.SimpleNamespace(buffer=io.BytesIO(worker.encode(answer) + b"\n"))
        with patch.object(worker, "send"), patch.object(sys, "stdin", fake):
            response = exchange.reply(native, 1024)
        self.assertIn(b"incorrect", response)
        self.assertNotIn(worker.read.fixture(17)[1].encode(), response)
        self.assertNotIn(b"function_call", response)

    def test_evidence_mismatch_stops_before_next_inference(self):
        exchange = worker.Exchange("codex", "read", 17, worker.read.MODEL)
        first = dict(model=worker.read.MODEL, stream=True, input=[dict(role="user", content=[
            dict(type="input_text", text=worker.read.PROMPT)])], tools=[dict(name="exec_command")])
        reply = local.scripted("codex", "read", 17, 0)
        fake = types.SimpleNamespace(buffer=io.BytesIO(worker.encode(reply) + b"\n"))
        with patch.object(worker, "send") as send, patch.object(sys, "stdin", fake):
            exchange.reply(first, 1024)
            bad = dict(first, input=[
                dict(type="function_call", name="exec_command", arguments='{"cmd":"cat /work/label.py"}',
                     call_id="call_example"),
                dict(type="function_call_output", call_id="call_example",
                     output="Process exited with code 0\nOutput:\nincomplete")])
            with self.assertRaises(ValueError):
                exchange.reply(bad, 4096)
            self.assertTrue(exchange.failed)
            self.assertEqual(exchange.reason, "incomplete_read")
            send.assert_called_once()

    def test_edit_oracle_rejects_neighbor_corruption_and_partial_delivery(self):
        before, after = local.oracle.texts(17)
        obj = dict(patch=local.oracle.exact_diff(before, after), inverse=local.oracle.exact_diff(after, before),
                   proof=local.oracle.proof(before, after, "a" * 64))
        row = dict(status="complete", exit=0, auxiliary=0, fallback=False, request_bytes=[1, 2],
                   checkout=before, export=obj)
        self.assertTrue(local.grade("bolt", "edit", 17, row))
        self.assertFalse(local.grade("bolt", "edit", 17, dict(row, status="wrong_delivery")))
        for damaged in (dict(checkout=after), dict(export=dict(obj, inverse="")), dict(exit=1)):
            with self.assertRaises(ValueError):
                local.grade("bolt", "edit", 17, dict(row, **damaged))
        other = dict(row, checkout=after, request_bytes=[1, 2, 3])
        self.assertTrue(local.grade("codex", "edit", 17, other))
        with self.assertRaises(ValueError):
            local.grade("codex", "edit", 17, dict(other, checkout=after.replace("Grey", "Gray")))

    def test_rejection_labels_never_copy_unknown_actions_or_arguments(self):
        private = "do not persist this value"
        for action, label in [
            (dict(op="discover", name=private), "discover"),
            (dict(op="inspect", path=private, query=private), "inspect_query"),
            (dict(op="inspect", queries=[private]), "inspect_queries"),
            (dict(op="inspect", path=private), "inspect_file"),
            (dict(op="inspect", ranges=[private]), "inspect_ranges"),
            (dict(op="run", name=private), "unauthorized_command"),
            (dict(op="finish", answer=private), "finish"),
            (dict(op=private), "shape_invalid"), (dict(op=[private]), "shape_invalid"),
            (private, "shape_invalid")]:
            self.assertEqual(worker.rejection_class("bolt", action), label)
        self.assertEqual(worker.rejection_class("codex", dict(name=private)), "shape_invalid")

    def test_prefetched_scope_requires_real_complete_evidence_and_a_single_decision(self):
        for task in ("read", "edit"):
            source = worker.read.fixture(17)[0] if task == "read" else worker.edit.source(17)
            item = dict(base="r0", span="s1", start=1, end=source.count("\n"), path="label.py",
                        text=source, more=False, new_file=False, editable=task == "edit")
            state = dict(base="r0", mode="ask" if task == "read" else "fix",
                         goal=(worker.read if task == "read" else worker.edit).PROMPT,
                         recent=[dict(op="inspect", base="r0", result=item)])

            def envelope():
                return dict(model="local", response_schema={}, max_tokens=4096,
                            prompt="instructions\n" + worker.encode(state).decode())

            exchange = worker.Exchange("bolt", task, 17, "local", focus=True)
            decision = local.scripted("bolt", task, 17, 1)
            fake = types.SimpleNamespace(buffer=io.BytesIO(worker.encode(decision) + b"\n"))
            with patch.object(worker, "send") as sent, patch.object(sys, "stdin", fake):
                self.assertEqual(exchange.reply(envelope(), 2048), decision)
                with self.assertRaises(ValueError):
                    exchange.reply(envelope(), 2048)
                sent.assert_called_once()
            item["text"] = source[:-1]
            with self.assertRaises(ValueError):
                worker.validate_focus(task, envelope(), 17)
        with self.assertRaises(ValueError):
            worker.Exchange("codex", "read", 17, "local", focus=True)

    def test_pretending_an_unfocused_delivery_was_focused_fails(self):
        source, answer = worker.read.fixture(17)
        digest = hashlib.sha256()
        for piece in (b"bolt.span/1", source.encode()):
            digest.update(len(piece).to_bytes(8, "little"))
            digest.update(piece)
        ref = {"revision": "0" * 64, "path": "label.py", "content": digest.hexdigest(),
               "from": 0, "to": len(source.encode()), "line": 1}
        receipt = dict(task="a" * 32, status="answered", exit=0, answer=answer, host_changes=False,
                       provider="local", local=dict(model="fake"), base=ref["revision"],
                       references=[ref], unresolved_effects=[], usage=dict(local_requests=1, decisions=1))
        event = dict(schema="bolt.event/1", task=receipt["task"], seq=1, event="terminal",
                     exit=0, status="answered", receipt=receipt)

        def check():
            worker.focus_delivery(worker.encode(event) + b"\n", source, answer, "fake")

        check()
        receipt["usage"]["decisions"] = 2
        with self.assertRaises(ValueError):
            check()
        receipt["usage"]["decisions"] = 1
        ref["to"] -= 1
        with self.assertRaises(ValueError):
            check()

    def test_focus_and_help_are_visible_only_in_the_bolt_treatment(self):
        exchange = worker.Exchange("bolt", "read", 17, "local", focus=True)
        with patch.object(worker, "local", return_value=[]):
            args = worker.arguments(exchange, 300, "guided")
        self.assertEqual(args[args.index("--focus") + 1], "label.py")
        self.assertEqual(args[args.index("--help-level") + 1], "guided")
        row = dict(status="complete", exit=0, auxiliary=0, fallback=False, request_bytes=[1234])
        self.assertTrue(local.grade("bolt", "read", 17, row, True))
        with self.assertRaises(ValueError):
            local.grade("bolt", "read", 17, row)
        with self.assertRaises(ValueError):
            local.grade("codex", "read", 17, row, True)

    def test_worker_is_never_invoked_with_live_mounts_or_network(self):
        fake = ["bwrap", "--unshare-all", "--clearenv", "--die-with-parent", "--cap-drop", "ALL",
                "--tmpfs", "/home", "--tmpfs", "/tmp", "--tmpfs", "/work",
                "--", "/measure", "/app/bh"]
        with tempfile.TemporaryDirectory() as tmp, patch.object(local.setup.tty, "terminal_command",
                                                               return_value=fake):
            for task in ("read", "edit"):
                cmd = local.command(Path(tmp), Path("/bin/false"), "bolt", task, 17, "fixture", 120, "minimal")
                self.assertNotIn("--bind", cmd)
                self.assertNotIn("--share-net", cmd)
                self.assertEqual(cmd[cmd.index("/work") - (2 if task == "read" else 1)],
                                 "--ro-bind" if task == "read" else "--tmpfs")
            fake.insert(1, "--share-net")
            with self.assertRaises(ValueError):
                local.command(Path(tmp), Path("/bin/false"), "bolt", "read", 17, "fixture", 120, "minimal")


if __name__ == "__main__":
    unittest.main()
