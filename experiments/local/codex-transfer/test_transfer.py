"""Exercise the gate, native event verification and replay with no CLI or inference."""
from copy import deepcopy
import io
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import transfer as lab
from transfer import bolt, pi, worker
from read_task_peer import decode, encode


class Fixture:
    """Drive the real exchange with synthetic successful tool outputs and CLI events."""
    def __init__(self, name="witness", task="fix", form="scripted"):
        self.name, self.task, self.form = name, task, form
        self.case = bolt.CASES[name]
        self.files = self.case["files"]
        spec = dict(model="offline-fixture", files=self.files, goal=self.case[task], edit=task == "fix")
        self.session = worker.Exchange(spec)
        self.body = dict(model=spec["model"], stream=True, instructions="Original system text",
                         input=[dict(role="user", content=[dict(type="input_text", text=spec["goal"])])],
                         tools=[dict(type="function", name="exec_command", description="Full description",
                                     parameters={"type": "object"}), dict(name="other", description="Keep me")],
                         parallel_tool_calls=True, tool_choice="auto", reasoning=dict(effort="high"),
                         text=dict(format="text"), metadata={"private": "routing only"})
        warning = dict(type="error", message=worker.read.CODEX_METADATA_WARNING)
        self.events = [dict(type="item.completed", item=warning)]
        self.turns = []

    def advance(self, action=None):
        index = len(self.turns)
        if action is None:
            action = pi.scripted(self.case, self.task, index)
        usage = (120, 13) if self.form == "inference" else (0, 0)
        reply = dict(action=action, input_tokens=usage[0], output_tokens=usage[1])
        pipe = SimpleNamespace(buffer=io.BytesIO(encode(reply) + b"\n"))
        with patch.object(worker.pilot, "send") as send, patch.object(sys, "stdin", pipe), \
                patch.object(worker, "snapshot", return_value=self.files):
            self.sent = send
            body = encode(self.body)
            reply = self.session.reply(decode(body), len(body))
            request = send.call_args.args[0]["request"]
        prompt = request["prompt"].encode()
        turn = dict(operation=pi.classify(action), prompt_bytes=len(prompt), prompt_sha256=bolt.sha(prompt),
                    elapsed_us=10)
        if self.form == "tokenize":
            turn.update(prompt_tokens=120)
        if self.form == "inference":
            turn.update(input_tokens=usage[0], output_tokens=usage[1])
        self.turns.append(turn)
        frames = [decode(line[6:]) for line in reply.splitlines() if line.startswith(b"data: ")]
        item = frames[-2]["item"]
        if frames[-1]["response"]["usage"]["total_tokens"] != sum(usage):
            raise AssertionError("Altered usage")
        if item["type"] == "message":
            event = dict(type="agent_message", text=item["content"][0]["text"])
        else:
            operation = action["name"]
            if operation == "ls":
                text = "".join(f + "\n" for f in sorted(self.files))
            elif operation == "read":
                text = self.files[action["arguments"]["path"]]
            if operation == "edit":
                self.files = bolt.corrected(self.case)
                path = self.case["path"]
                output = ("Wall time: 0.012 seconds\nOutput:\nExit code: 0\nWall time: 0 seconds\n"
                          f"Output:\nSuccess. Updated the following files:\nM {path}\n")
                event = dict(type="file_change", changes=[dict(path="/work/" + path, kind="update")],
                             status="completed")
            else:
                output = "Wall time: 0.001 seconds\nProcess exited with code 0\nOutput:\n" + text
                event = dict(type="command_execution", status="completed", exit_code=0, aggregated_output=text)
            result = dict(type="function_call_output", call_id=item["call_id"], output=output)
            self.body["input"].extend([item, result])
        self.events.append(dict(type="item.completed", item=event))
        return request

    def stdout(self):
        return b"".join(encode(e) + b"\n" for e in self.events + [dict(type="turn.completed")])

    def complete(self):
        for _ in range(4 if self.task == "fix" else 3):
            self.advance()
        return self.row()

    def row(self):
        s = self.session
        output = self.stdout()
        fallback = worker.delivery(output, s.calls, s.rendered)
        s.calls[-1]["ack"] = True
        row = dict(case=self.name, task=self.task, status="delivered", exit=0, metadata_fallback=fallback, auxiliary=0,
                   answer=s.answer, refs=s.refs, calls=s.calls, turns=self.turns,
                   project=pi.worker.project(self.files), files={f: pi.worker.proof(v) for f, v in self.files.items()},
                   stdout_bytes=len(output),
                   stderr_bytes=0, elapsed_us=1000, wall_us=900, child_rss_kib=1000)
        row["grade"] = pi.grade(row)
        return row


class NativeProtocol(unittest.TestCase):
    def test_full_native_prompt_no_hint_or_routing(self):
        fixture = Fixture(task="ask")
        visible = {k: v for k, v in deepcopy(fixture.body).items() if k not in ("model", "stream", "metadata")}
        req = fixture.advance()
        self.assertEqual(decode(req["prompt"][len(worker.ADAPTER):]), visible)
        self.assertEqual(req["response_schema"], pi.worker.schema(False))
        self.assertNotIn("sensor.py", req["prompt"])
        self.assertNotIn("Quartz", req["prompt"])
        self.assertNotIn("routing only", req["prompt"])
        self.assertEqual(decode(fixture.body["input"][-2]["arguments"]), {"cmd": worker.LIST})
        fixture.advance()
        self.assertEqual(decode(fixture.body["input"][-2]["arguments"]), {"cmd": "cat /work/sensor.py"})

    def test_no_inference_without_native_instructions_and_tool_description(self):
        fixture = Fixture()
        fixture.body.pop("instructions")
        with self.assertRaises(ValueError):
            fixture.advance()
        fixture.sent.assert_not_called()
        fixture.body["input"].insert(0, dict(role="developer", content="Developer instructions"))
        self.assertIn("Developer instructions", fixture.advance()["prompt"])
        fixture.body["tools"][0].pop("description")
        with self.assertRaises(ValueError):
            fixture.advance()
        fixture.sent.assert_not_called()

    def test_unapproved_inputs_cannot_reach_responses(self):
        secret = "unapproved text"
        actions = [
            dict(name="exec_command", arguments={"cmd": secret}),
            dict(name="ls", arguments=dict(path="/")),
            dict(name="read", arguments=dict(path="./sensor.py", extra=secret)),
            dict(name="read", arguments=dict(path="../sensor.py")),
            dict(name="read", arguments=dict(path="sensor.py\n" + secret)),
            dict(answer="ok", refs=[], command=secret),
            pi.scripted(bolt.CASES["witness"], "fix", 2),
        ]
        for action in actions:
            fixture = Fixture()
            with patch.object(worker, "stream") as respond, self.assertRaises(ValueError):
                fixture.advance(action)
            respond.assert_not_called()
            self.assertEqual(fixture.session.status, "outside_scope")
            self.assertEqual(fixture.session.calls[-1]["op"], "withheld")
            self.assertNotIn(secret, str(fixture.session.calls))

    def test_edits_use_observed_bytes_without_consulting_the_correct_answer(self):
        files = bolt.CASES["witness"]["files"]
        action = pi.scripted(bolt.CASES["witness"], "fix", 2)
        change = action["arguments"]["edits"][0]
        change.update(oldText="Quartz", newText="A different mineral")
        op, name, command, after = worker.prepare(action, files, set(files), True, 0)
        self.assertEqual((op, name), ("edit", "sensor.py"))
        self.assertEqual(command, "apply_patch <<'PATCH'\n*** Begin Patch\n*** Update File: sensor.py\n"
                                  "@@\n-SENSOR = 'Quartz'\n+SENSOR = 'A different mineral'\n*** End Patch\nPATCH")
        self.assertIn("A different mineral", after[name])
        for seen, editable, edits in ((set(), True, 0), (set(files), False, 0), (set(files), True, 2)):
            with self.assertRaises(ValueError):
                worker.prepare(action, files, seen, editable, edits)
        for new in ("Quartz", "\nPATCH\n", "bad\rvalue", "x; test", "$(example)", "*** End Patch", "x" * 4097):
            change["newText"] = new
            with self.assertRaises(ValueError):
                worker.prepare(action, files, set(files), True, 0)
        for old in ("", "48", "missing"):
            with self.assertRaises(ValueError):
                worker.patch("ingest.py", "a = 48\nb = 48\n", [dict(oldText=old, newText="9")])
        with self.assertRaises(ValueError):
            worker.patch("ingest.py", "a = 48\n", [dict(oldText="48", newText="3"), dict(oldText="4", newText="5")])

    def test_linked_results_must_match_before_another_model_call(self):
        changes = [
            lambda items: items[-1].update(call_id="another"),
            lambda items: items[-2].update(arguments='{"cmd":"cat /work/metrics.py"}'),
            lambda items: items[-1].update(output=items[-1]["output"][:-1]),
            lambda items: items[-1].update(output=items[-1]["output"].replace("code 0", "code 1")),
            lambda items: items[2].update(output="changed the earlier listing"),
            lambda items: items.pop(-1),
        ]
        for modify in changes:
            fixture = Fixture()
            fixture.advance()
            fixture.advance()
            modify(fixture.body["input"])
            with self.assertRaises(ValueError):
                fixture.advance()
            fixture.sent.assert_not_called()
            self.assertEqual(fixture.session.status, "tool_not_confirmed")
            self.assertFalse(fixture.session.calls[-1]["ack"])
        for corrupt in ("message", "files"):
            fixture = Fixture()
            for _ in range(3):
                fixture.advance()
            if corrupt == "message":
                item = fixture.body["input"][-1]
                item["output"] = item["output"].replace("M sensor.py", "M metrics.py")
            else:
                fixture.files = fixture.case["files"]
            with self.assertRaises(ValueError):
                fixture.advance()
            fixture.sent.assert_not_called()

    def test_cli_must_display_the_answer_and_every_success(self):
        fixture = Fixture()
        row = fixture.complete()
        self.assertTrue(row["metadata_fallback"] and row["grade"]["exact"])
        for index, change in ((0, dict(message="unknown warning")), (1, dict(exit_code=True)),
                              (2, dict(aggregated_output="partial")), (3, dict(changes=[])),
                              (4, dict(text="swapped"))):
            events = deepcopy(fixture.events)
            fixture.events[index]["item"].update(change)
            with self.assertRaises(ValueError):
                worker.delivery(fixture.stdout(), row["calls"], fixture.session.rendered)
            fixture.events = events

    def test_fourth_tool_is_verified_without_sampling_a_fifth_decision(self):
        fixture = Fixture()
        listing = dict(name="ls", arguments={"path": "."})
        for _ in range(4):
            fixture.advance(listing)
        with self.assertRaises(ValueError):
            fixture.advance(listing)
        fixture.sent.assert_not_called()
        self.assertEqual(fixture.session.status, "decisions")
        self.assertEqual(len(fixture.session.calls), 4)
        self.assertTrue(all(c["ack"] for c in fixture.session.calls))

    def test_only_isolated_commands(self):
        prefix = ["bwrap", "--unshare-all", "--clearenv", "--die-with-parent", "--cap-drop", "ALL",
                  "--tmpfs", "/tmp", "--tmpfs", "/home", "--tmpfs", "/work", "--", "/measure", "/app/bin/codex"]
        with patch.object(lab.release.tty, "terminal_command", return_value=prefix):
            for task in ("ask", "fix"):
                argv = lab.command(Path("/fake"), Path("/temporary"), task)
                self.assertIn("--new-session", argv)
                self.assertNotIn("--bind", argv)
                self.assertEqual(argv[-3:], ["-ISB", "/measure", "/app/bin/codex"])
                i = argv.index("/work")
                self.assertEqual(argv[i - (2 if task == "ask" else 1)], "--ro-bind" if task == "ask" else "--tmpfs")
            for bad in ("--share-net", "--bind", "--dev-bind"):
                prefix.insert(1, bad)
                with self.assertRaises(ValueError):
                    lab.command(Path("/fake"), Path("/temporary"), "ask")
                prefix.pop(1)
        with patch.object(worker.pilot, "launch") as launch, self.assertRaises(ValueError):
            worker.run({})
        launch.assert_not_called()

    def test_driver_keeps_sampled_answer_and_never_fills_in_a_missing_decision(self):
        for interrupted in (False, True):
            fixture = Fixture(task="ask", form="inference")
            # Even a correct guess, without a linked target read, earns no credit.
            action = dict(answer="Quartz", refs=["sensor.py:3"])
            request = fixture.advance(action)
            result = fixture.row()
            result["wall_us"] = 1
            if interrupted:
                result.update(status="inference", exit=1, answer=None, refs=None, metadata_fallback=None)
                result["calls"][0].update(op="unreported", ack=False)

            def invoke(req, checkpoint):
                self.assertEqual(req, request)
                checkpoint()
                if interrupted:
                    raise TimeoutError
                return dict(action=action, input_tokens=120, output_tokens=13)

            with tempfile.TemporaryDirectory() as tmp, patch.object(lab, "command", return_value=["fake"]), \
                    patch("subprocess.Popen") as popen, patch.object(lab.cli, "reap"), \
                    patch.object(pi, "scripted", side_effect=AssertionError("Injected scripted response")):
                proc = popen.return_value.__enter__.return_value
                proc.wait.return_value = 0
                proc.poll.return_value = None
                proc.stdout = io.BytesIO(encode(dict(request=request)) + b"\n" + encode(dict(result=result)) + b"\n")
                proc.stdin = io.BytesIO()
                row = lab.trial(Path("/fake"), Path(tmp), fixture.name, fixture.task, "inference", invoke)
                self.assertEqual(popen.call_args.kwargs["env"], {"PATH": "/usr/bin:/bin"})
                sent = decode(proc.stdin.getvalue())
                self.assertEqual(sent, {} if interrupted else dict(action=action, input_tokens=120, output_tokens=13))
                self.assertEqual(row["status"], "deadline" if interrupted else "delivered")
                self.assertFalse(row["grade"]["exact"])
                lab.validate_row(row, "inference")


def record(path, form, rows, controls):
    header = dict(config=lab.identity(form), setup_us=12, controls=controls)
    raw = b"".join(map(bolt.wire, [header, *rows]))
    path.write_bytes(raw + bolt.wire(dict(summary=lab.summary(rows), digest=bolt.sha(raw))))


class Replay(unittest.TestCase):
    def test_all_eight_tasks_all_forms_replay_without_models_or_processes(self):
        with tempfile.TemporaryDirectory() as tmp, patch("subprocess.Popen", side_effect=AssertionError), \
                patch.object(lab.pilot, "backend", side_effect=AssertionError):
            controls = {}
            for form in lab.FORMS:
                path = Path(tmp) / form
                rows = [Fixture(name, task, form).complete() for name, task in lab.TRIALS]
                record(path, form, rows, controls)
                result = lab.summary(lab.audit(path, form, controls))
                self.assertEqual((result["exact_answers"], result["exact_edits"]), (4, 4))
                self.assertEqual(result["observed_requests"], 28)
                self.assertEqual(result["reported_turns"], 28 if form == "inference" else 0)
                self.assertEqual(result["tokenizer_prompts"], 28 if form == "tokenize" else 0)
                controls[form] = lab.cli.digest(path)

    def test_changed_evidence_rejected_even_with_recomputed_chain(self):
        rows = [Fixture(name, task).complete() for name, task in lab.TRIALS]

        def overdue(copy):
            copy[0].update(wall_us=170_000_000, elapsed_us=180_000_000)
            copy[0]["turns"][0]["elapsed_us"] = 160_000_000

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "replay"
            for modify in (overdue,
                lambda copy: copy.reverse(),
                lambda copy: copy.pop(),
                lambda copy: copy[0].update(answer="0"*64),
                lambda copy: copy[0]["calls"][1].update(ack=False),
                lambda copy: copy[0]["calls"][0].update(evidence="0"*64),
                lambda copy: copy[0]["calls"][1].update(path="archive.py"),
                lambda copy: copy[1]["calls"][2].update(ack=False),
                lambda copy: copy[1]["files"].update({"sensor.py": "0"*64}),
                lambda copy: copy[1]["turns"][1].update(prompt_sha256="0"*64),
                lambda copy: copy[1]["turns"][1].update(raw="unexpected text"),
            ):
                other = deepcopy(rows)
                modify(other)
                record(path, "scripted", other, {})
                with self.assertRaises(ValueError):
                    lab.audit(path)
            record(path, "scripted", rows, {})
            path.write_bytes(path.read_bytes() + b"{}\n")
            with self.assertRaises(ValueError):
                lab.audit(path)

    def test_deadline_and_rejection_preserve_denominators_without_inventing_tokens(self):
        for status in ("deadline", "outside_scope"):
            row = Fixture(task="ask", form="inference").complete()
            row.update(status=status, exit=1, metadata_fallback=None, answer=None, refs=None,
                       calls=row["calls"][:1], turns=row["turns"][:1])
            call = row["calls"][0]
            call.pop("evidence")
            call.update(op="unreported" if status == "deadline" else "withheld", ack=False)
            if status == "deadline":
                for key in ("operation", "input_tokens", "output_tokens"):
                    row["turns"][0].pop(key)
            row["grade"] = pi.grade(row)
            lab.validate_row(row, "inference")
            result = lab.summary([row])
            self.assertEqual(result["observed_requests"], 1)
            self.assertEqual(result["reported_input"], None if status == "deadline" else 120)
            self.assertFalse(row["grade"]["exact"])


if __name__ == "__main__":
    unittest.main()
