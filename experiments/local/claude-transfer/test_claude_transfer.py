"""Exercise the offline protocol with synthetic Messages frames only."""
from contextlib import redirect_stderr
from copy import deepcopy
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claude_transfer as lab
import local_pi_transfer as pi

worker, bolt = lab.worker, lab.bolt
encode, decode = worker.encode, worker.decode
CASE = bolt.CASES["witness"]
LIST, READ, EDIT, FINISH = [lab.scripted(CASE, "fix", i) for i in range(4)]


class Fixture:
    """Act as a client. Derive the reported operation from the actual returned SSE stream."""

    def __init__(self, case="witness", task="fix", form="scripted"):
        self.case, self.task, self.form = case, task, form
        data = bolt.CASES[case]
        self.files = dict(data["files"])
        model = "offline-fixture" if form == "scripted" else bolt.MODEL
        spec = dict(files=data["files"], edit=task == "fix", model=model, goal=data[task])
        self.session = worker.Exchange(spec)
        self.turns = []
        tools = [dict(name=name, description=name + " native description", input_schema={"type": "object"})
                 for name in ("Glob", "Read", "Edit") if name != "Edit" or spec["edit"]]
        self.body = dict(model=model, stream=True, tools=tools, system=[dict(type="text", text="Native preamble")],
                         messages=[dict(role="user", content=[dict(type="text", text=spec["goal"])])],
                         tool_choice=dict(type="auto"), thinking=dict(type="disabled"), metadata={"not_visible": 42})

    def step(self, action):
        prompt_tokens, output_tokens = (101, 8) if self.form == "inference" else (0, 0)
        reply = dict(input_tokens=prompt_tokens, output_tokens=output_tokens, action=action)
        with patch.object(worker, "decide", return_value=reply) as mock, \
                patch.object(worker.messages, "MODEL", self.body["model"]), \
                patch.object(worker, "snapshot", return_value=self.files):
            raw = self.session.reply(self.body, len(encode(self.body)))
        request, = mock.call_args.args
        prompt = request["prompt"]
        stat = dict(operation=lab.classify(action), elapsed_us=1, prompt_bytes=len(prompt.encode()))
        if self.form == "tokenize":
            stat["prompt_tokens"] = 99
        if self.form == "inference":
            stat.update(input_tokens=prompt_tokens, output_tokens=output_tokens)
        self.turns.append(stat)
        events = [decode(line[6:]) for line in raw.splitlines() if line.startswith(b"data: ")]
        block, delta = events[1]["content_block"], events[2]["delta"]
        if block["type"] == "tool_use":
            block["input"] = decode(delta["partial_json"])
            args = block["input"]
            if block["name"] == "Glob":
                content = "\n".join(sorted(self.files, reverse=True))
            elif block["name"] == "Read":
                text = self.files[args["file_path"].removeprefix("/work/")]
                content = "\n".join(f"{i}\t{x}" for i, x in enumerate(text.split("\n"), 1))
            else:
                path = args["file_path"].removeprefix("/work/")
                self.files[path] = self.files[path].replace(args["old_string"], args["new_string"], 1)
                content = worker.edit.MESSAGES["claude"].replace("label.py", path)
            result = dict(type="tool_result", tool_use_id=block["id"], content=content)
            self.body["messages"] += [dict(role="assistant", content=[block]), dict(role="user", content=[result])]
        return request, events

    def row(self, status="delivered"):
        s = self.session
        result = dict(case=self.case, task=self.task, status=status, calls=s.calls, seen=sorted(s.inspected),
                      turns=self.turns, answer=s.answer, refs=s.refs, project=worker.project(self.files),
                      exit=0, auxiliary=0, stdout_bytes=10, stderr_bytes=0, child_rss_kib=10, elapsed_us=30, wall_us=25)
        result["grade"] = lab.grade(result)
        return result

    def control(self):
        for i in range(3 if self.task == "ask" else 4):
            self.step(lab.scripted(bolt.CASES[self.case], self.task, i))
        return self.row()


def transcript(form, rows=None):
    if rows is None:
        rows = [Fixture(name, task, form).control() for name, task in bolt.TRIALS]
    header = dict(config=lab.identity(form), setup_us=1)
    raw = b"".join(bolt.wire(r) for r in (header, *rows))
    return raw + bolt.wire(dict(digest=sha256(raw).hexdigest(), exact=sum(r["grade"]["exact"] for r in rows)))


class Gate(unittest.TestCase):
    def test_only_exact_native_arguments(self):
        files, read = CASE["files"], {CASE["path"]}
        for action, expected in ((LIST, ("ls", None)), (READ, ("read", CASE["path"])),
                                 (EDIT, ("edit", CASE["path"])), (FINISH, ("finish", None))):
            self.assertEqual(worker.approved(action, files, read, True, 0), expected)
            self.assertIsNone(worker.approved(dict(action, extra="ignored"), files, read, True, 0))
        for path in ("sensor.py", "./sensor.py", "/work/sensor.py"):
            self.assertEqual(worker.approved(dict(READ, arguments=dict(file_path=path)), files, set(), False, 0),
                             ("read", "sensor.py"))
        unsafe = [dict(name=n, arguments=READ["arguments"]) for n in ("Bash", "Write", "X", "Task", "WebFetch")]
        unsafe.extend(dict(READ, arguments=dict(file_path=p)) for p in (
            "/etc/passwd", "/work/../sensor.py", "/proc/self/environ", "/work/x", "/work//sensor.py"))
        unsafe.extend(dict(LIST, arguments=dict(pattern=p, path=root))
                      for p, root in (("**", "/work"), ("*.py", "."), ("*", ".."), ("*", "/tmp")))
        unsafe.extend(dict(EDIT, arguments=dict(EDIT["arguments"], **damage))
                      for damage in (dict(replace_all=True), dict(replace_all=0), dict(old_string=""),
                                     dict(old_string="missing"), dict(old_string="="), dict(new_string="a"*4097),
                                     dict(new_string="\0"), dict(new_string=EDIT["arguments"]["old_string"])))
        unsafe.extend([dict(READ, arguments=dict(READ["arguments"], limit=1)), dict(answer="", refs=[]),
                       dict(answer="a", refs=["x"]*9), dict(answer="ok", refs=[], command="hidden")])
        for action in unsafe:
            with self.subTest(action=action):
                self.assertIsNone(worker.approved(action, files, read, True, 0))
        for inspected, edit, count in ((set(), True, 0), (read, False, 0), (read, True, 2)):
            self.assertIsNone(worker.approved(EDIT, files, inspected, edit, count))
        overlap = dict(EDIT, arguments=dict(EDIT["arguments"], old_string="aa"))
        self.assertIsNone(worker.approved(overlap, {"sensor.py": "aaa"}, read, True, 0))

    def test_refused_call_stops_the_exchange_without_recording_the_arguments(self):
        f = Fixture(task="ask", form="inference")
        invalid = dict(READ, arguments=dict(file_path="outside-the-project"))
        response = dict(action=invalid, input_tokens=1, output_tokens=1)
        with patch.object(worker, "decide", return_value=response) as decide, \
                patch.object(worker, "snapshot", return_value=f.files):
            for _ in range(2):
                with self.assertRaises(ValueError):
                    f.session.reply(f.body, 3000)
        decide.assert_called_once()
        self.assertEqual(f.session.status, "outside_scope")
        self.assertEqual(f.session.calls[-1]["op"], "withheld")
        self.assertTrue(f.session.failed and f.session.fault)
        self.assertNotIn("outside-the-project", json.dumps(f.session.calls))

    def test_native_instructions_and_schemas_pass_through(self):
        for task in ("ask", "fix"):
            fixture = Fixture(task=task, form="inference")
            original = deepcopy(fixture.body)
            request, events = fixture.step(LIST)
            self.assertEqual(request["max_tokens"], 4096)
            self.assertTrue(request["prompt"].startswith(worker.ADAPTER))
            self.assertEqual(decode(request["prompt"].removeprefix(worker.ADAPTER)),
                             {k: original[k] for k in ("system", "messages", "tools", "tool_choice", "thinking")})
            self.assertNotIn(CASE["path"], request["prompt"])
            self.assertNotIn("archive.py", request["prompt"])
            self.assertEqual("Edit" in json.dumps(request["response_schema"]), task == "fix")
            self.assertEqual(events[0]["message"]["usage"]["input_tokens"], 101)
            self.assertEqual(events[-2]["usage"]["output_tokens"], 8)
            self.assertEqual(events[1]["content_block"]["name"], "Glob")
            self.assertEqual(decode(events[2]["delta"]["partial_json"]), LIST["arguments"])
            self.assertFalse(fixture.session.calls[-1]["ack"])

    def test_missing_or_extra_native_tools_and_wrong_prompt_fail_closed(self):
        for change in (lambda d: d.update(model="wrong"), lambda d: d.pop("system"),
                       lambda d: d["tools"].append(dict(name="Bash")), lambda d: d["tools"].pop(),
                       lambda d: d["tools"][0].pop("description"), lambda d: d.update(stream=False),
                       lambda d: d["messages"][0]["content"][0].update(text="other")):
            fixture = Fixture()
            change(fixture.body)
            with patch.object(worker, "decide", side_effect=AssertionError), self.assertRaises((KeyError, ValueError)):
                fixture.session.reply(fixture.body, 5000)

    def test_native_deferred_marker_is_visible_but_never_callable(self):
        f = Fixture()
        marker = dict(name="DeferredToolPlaceholder")
        f.body["tools"].append(marker)
        request, _ = f.step(LIST)
        self.assertIn(marker, decode(request["prompt"].removeprefix(worker.ADAPTER))["tools"])
        self.assertNotIn(marker["name"], json.dumps(request["response_schema"]))
        self.assertIsNone(worker.approved(dict(marker, arguments={}), f.files, set(), True, 0))
        f.body["tools"].append(marker)
        with self.assertRaises(ValueError):
            f.step(READ)

    def test_wrong_id_arguments_partial_read_or_stale_result(self):
        for change in (lambda h: h[-1]["content"][0].update(tool_use_id="wrong"),
                       lambda h: h[-2]["content"][0].update(name="Edit"),
                       lambda h: h[-2]["content"][0]["input"].update(offset=1),
                       lambda h: h[-1]["content"][0].update(is_error=True),
                       lambda h: h[-1]["content"][0].update(content="1\tWrong"),
                       lambda h: h[2]["content"][0].update(content="sensor.py"),
                       lambda h: h[2].update(role="assistant"), lambda h: h.extend(deepcopy(h[-2:]))):
            f = Fixture()
            f.step(LIST)
            f.step(READ)
            change(f.body["messages"])
            with patch.object(worker, "decide", side_effect=AssertionError), self.assertRaises(ValueError):
                f.session.reply(f.body, 5000)
            self.assertFalse(f.session.calls[-1]["ack"])
            self.assertFalse(f.session.inspected)

    def test_only_confirmed_literal_edits_count(self):
        for change in (lambda f: f.files.update(CASE["files"]),
                       lambda f: f.files.update({"metrics.py": "changed"}),
                       lambda f: f.body["messages"][-1]["content"][0].update(content="ok"),
                       lambda f: f.body["messages"][-2]["content"][0]["input"].update(replace_all=0)):
            f = Fixture()
            f.step(READ)
            f.step(EDIT)
            self.assertTrue(f.session.calls[0]["ack"])
            self.assertFalse(f.session.calls[1]["ack"])
            change(f)
            with self.assertRaises(ValueError):
                f.step(FINISH)
            self.assertFalse(f.session.calls[1]["ack"])
        f = Fixture()
        f.step(READ)
        f.step(EDIT)
        with self.assertRaises(ValueError):
            f.step(dict(EDIT, arguments=dict(EDIT["arguments"], old_string="Ruby", new_string="Unknown")))
        self.assertEqual(f.session.calls[-1]["op"], "withheld")
        self.assertEqual(f.session.status, "outside_scope")

    def test_four_decisions_and_no_guessed_success(self):
        f = Fixture(form="inference")
        for _ in range(4):
            f.step(LIST)
        with self.assertRaises(ValueError):
            f.step(FINISH)
        self.assertEqual(len(f.session.calls), 4)
        self.assertEqual(f.session.status, "decisions")
        f = Fixture(task="ask", form="inference")
        f.step(lab.scripted(CASE, "ask", 2))
        row = f.row()
        self.assertTrue(row["grade"]["answered"] and row["grade"]["cited"])
        self.assertFalse(row["grade"]["exact"])
        lab.validate_row(row, "inference")

    def test_native_delivery_requires_exact_output_and_clean_exit(self):
        f = Fixture()
        f.control()
        row = dict(type="result", subtype="success", num_turns=4, result=FINISH["answer"], is_error=False)
        output = encode(row) + b"\n"
        self.assertTrue(worker.delivered(f.session, 0, output, worker.edit.LOG["claude"]))
        for damage in (dict(is_error=True), dict(num_turns=3), dict(result="other"), dict(permission_denials=[{}])):
            self.assertFalse(worker.delivered(f.session, 0, encode(dict(row, **damage))+b"\n", b""))
        for rc, data, err in ((1, output, b""), (0, output, b"unexpected"), (0, output+output, b"")):
            self.assertFalse(worker.delivered(f.session, rc, data, err))
        f.session.calls[1]["ack"] = False
        self.assertFalse(worker.delivered(f.session, 0, output, b""))


class Replay(unittest.TestCase):
    def test_all_eight_cases_all_forms_no_subprocess_or_inference(self):
        with tempfile.TemporaryDirectory(dir=lab.HERE.parent) as tmp, \
                patch("subprocess.Popen", side_effect=AssertionError), \
                patch("socket.socket", side_effect=AssertionError), \
                patch.object(lab.pilot, "backend", side_effect=AssertionError):
            path = Path(tmp) / "synthetic.jsonl"
            for form in lab.FORMS:
                path.write_bytes(transcript(form))
                rows = lab.audit(path, form)
                report = lab.audit(path, form, report=True)
                self.assertEqual(len(rows), len(bolt.TRIALS))
                self.assertEqual(report["form"], form)
                self.assertEqual(report["attempts"], 8)
                self.assertEqual(report["exact_answers"], 4)
                self.assertEqual(report["exact_edits"], 4)
                self.assertEqual(report["requests"], 28)
                self.assertEqual(report["reported_turns"], 28 if form == "inference" else 0)
                self.assertEqual(report["tokenizer_only"], 28*99 if form == "tokenize" else None)
                self.assertNotIn(b"Native preamble", path.read_bytes())
                self.assertNotIn(b"Quartz", path.read_bytes())
            self.assertIsNot(pi.worker, lab.base.worker)
            self.assertEqual(pi.identity("scripted")["schema"], "bolt.local-pi-transfer/1")

    def test_recomputed_digest_cannot_hide_missing_or_corrupt_results(self):
        rows = [Fixture(n, t, "inference").control() for n, t in bolt.TRIALS]
        with tempfile.TemporaryDirectory(dir=lab.HERE.parent) as tmp:
            path = Path(tmp) / "synthetic.jsonl"
            for change in (lambda r: r.reverse(), lambda r: r.pop(), lambda r: r.append(deepcopy(r[0])),
                           lambda r: r[0].update(answer="0"*64), lambda r: r[0].update(refs="1"*64),
                           lambda r: r[0].update(extra="leak"), lambda r: r[1].update(project=r[0]["project"]),
                           lambda r: r[1]["calls"][2].update(ack=False),
                           lambda r: r[1]["calls"][2].update(path="archive.py"),
                           lambda r: r[1]["calls"][1].update(observed="a"*64),
                           lambda r: r[0]["turns"][0].update(input_tokens=True),
                           lambda r: r[0]["turns"][0].update(output_tokens=4097),
                           lambda r: r[0]["turns"][0].update(input_tokens=16384),
                           lambda r: r[0]["turns"][0].update(operation="read")):
                damaged = deepcopy(rows)
                change(damaged)
                path.write_bytes(transcript("inference", damaged))
                with self.assertRaises(ValueError):
                    lab.audit(path)
            raw = transcript("inference", rows)
            for data in (raw + b"\n", raw[:-1], raw.replace(b'"threads":2', b'"threads":1'),
                         raw.replace(b'"setup_us":1', b'"setup_us":2')):
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    lab.audit(path)

    def test_failed_inference_remains_in_denominator(self):
        f = Fixture(form="inference")
        f.step(LIST)
        row = f.row("outside_scope")
        row["calls"][0]["op"] = "withheld"
        lab.validate_row(row, "inference")
        self.assertFalse(row["grade"]["exact"])
        row["status"] = "backend_error"
        row["calls"][0]["op"] = "unreported"
        for key in ("operation", "input_tokens", "output_tokens"):
            del row["turns"][0][key]
        lab.validate_row(row, "inference")
        report = lab.summary([row], "inference", 1)
        self.assertEqual((report["attempts"], report["requests"], report["reported_turns"]), (1, 1, 0))
        self.assertIsNone(report["input_tokens"])


class Isolation(unittest.TestCase):
    def test_identity_binds_offline_trial_and_current_peer(self):
        for form in lab.FORMS:
            cfg = lab.identity(form)
            self.assertEqual((cfg["form"], cfg["peer"], cfg["fixture"]), (form, lab.PEER, lab.FIXTURE))
            self.assertEqual(cfg["package"], lab.release.header("read-task")["binaries"]["claude"])
            self.assertEqual(cfg["order"], bolt.TRIALS)
            self.assertEqual(cfg["model"], None if form == "scripted" else bolt.MODEL)
            self.assertEqual([cfg[k] for k in ("decisions", "edits", "seconds", "request_seconds",
                                              "process_address_mib", "paid_api_limit_microusd")],
                             [4, 2, 240, 150, 4096, 0])
        with patch.object(lab, "PEER", "a"*64), self.assertRaises(ValueError):
            lab.identity("scripted")

    def test_transfer_loop_with_in_memory_pipes(self):
        # Test the actual parent loop, including which arm is allowed to call
        # the scripted helper. No CLI, server, tokenizer or model is started.
        for form in lab.FORMS:
            for task in ("ask", "fix"):
                fixture = Fixture(task=task, form=form)
                actions = [lab.scripted(CASE, task, i) for i in range(3 if task == "ask" else 4)]
                pending = {}

                def receive(limit):
                    if fixture.session.rendered:
                        row = fixture.row()
                        for key in ("task", "case", "turns", "elapsed_us", "grade"):
                            del row[key]
                        return encode(dict(result=row)) + b"\n"
                    shown = worker.visible(fixture.body, fixture.session.spec)
                    pending["request"] = dict(prompt=worker.ADAPTER + encode(shown).decode(),
                                              response_schema=worker.schema(task == "fix"), max_tokens=4096)
                    return encode(pending) + b"\n"

                def send(raw):
                    response = decode(raw)
                    self.assertEqual(response["input_tokens"], 101 if form == "inference" else 0)
                    request, _ = fixture.step(response["action"])
                    self.assertEqual(request, pending["request"])
                    return len(raw)

                def backend(request, checkpoint):
                    checkpoint()
                    self.assertEqual(pending["request"], request)
                    self.assertNotEqual(form, "scripted")
                    if form == "tokenize":
                        return 99
                    return dict(action=actions[len(fixture.turns)], input_tokens=101, output_tokens=8)

                with tempfile.TemporaryDirectory(dir=lab.HERE.parent) as tmp, \
                        patch("subprocess.Popen") as launch, patch.object(lab.cli, "reap"), \
                        patch.object(lab.base, "scripted", wraps=lab.scripted) as scripted:
                    proc = launch.return_value.__enter__.return_value
                    proc.stdout.readline.side_effect = receive
                    proc.stdout.read.return_value = b""
                    proc.stdin.write.side_effect = send
                    proc.poll.return_value = None
                    proc.wait.return_value = 0
                    root = Path(tmp)
                    row = lab.base.trial(lab.HERE, root, "witness", task, form, backend)
                    self.assertEqual(launch.call_args.kwargs["env"], lab.cli.HOST_ENV)
                    generated = {p.name: p.read_text() for p in (root / "project").iterdir()}
                    self.assertEqual(generated, CASE["files"] if task == "ask" else {})
                    self.assertEqual(scripted.call_count, 0 if form == "inference" else len(actions))
                    lab.validate_row(row, form)
                    self.assertTrue(row["grade"]["exact"])

    def test_private_project_and_no_shell(self):
        with tempfile.TemporaryDirectory(dir=lab.HERE.parent) as tmp:
            root = Path(tmp)
            for task in ("ask", "fix"):
                cmd = list(map(str, lab.command(lab.HERE, root, task)))
                self.assertEqual(cmd[cmd.index("--")+1:], ["/usr/bin/python3", "-ISB", "/measure", "/app/claude"])
                self.assertTrue({"--unshare-all", "--clearenv", "--new-session", "--die-with-parent"} <= set(cmd))
                self.assertTrue({"--share-net", "--bind", "--dev-bind", "/bin/sh", "/usr/bin/cat"}.isdisjoint(cmd))
                pos = cmd.index("/work")
                self.assertEqual(cmd[pos-2:pos], ["--ro-bind", str(root / "project")] if task == "ask"
                                 else ["1048576", "--tmpfs"])
            unsafe = lab.cli.sandbox("claude", lab.HERE, launcher=lab.WORKER)
            unsafe.remove("--clearenv")
            with patch.object(lab.cli, "sandbox", return_value=unsafe), self.assertRaises(ValueError):
                lab.command(lab.HERE, root, "ask")
            (root / "claude").write_bytes(b"different")
            with self.assertRaises(ValueError):
                lab.validate(root, lab.identity("scripted"))

    def test_exact_cli_grants_and_memory_snapshot(self):
        for task in ("ask", "fix"):
            f = Fixture(task=task)
            args = ["--bare", "--model", "offline-fixture", "--tools", "Read", "--allowedTools", "Read",
                    "--no-session-persistence", "--max-turns", "2", "--output-format", "json", "-p", CASE[task]]
            with patch.object(worker.messages, "arguments", return_value=args):
                command = worker.arguments(f.session)
            expected = "Glob,Read" + (",Edit" if task == "fix" else "")
            self.assertEqual(command, ["--model", "offline-fixture", "--tools", expected, "--allowedTools", expected,
                                       "--no-session-persistence", "--max-turns", "4", "--output-format", "json",
                                       "-p", CASE[task]])
        with tempfile.TemporaryDirectory(dir=lab.HERE.parent) as tmp, patch.object(worker, "ROOT", Path(tmp)):
            path = Path(tmp) / "case.py"
            path.write_text("unused")
            self.assertEqual(worker.snapshot([path.name]), {path.name: "unused"})
            (Path(tmp) / "link.py").symlink_to(path)
            with self.assertRaises(ValueError):
                worker.snapshot([path.name, "link.py"])

    def test_missing_controls_and_mixed_modes_cannot_start_captures(self):
        for argv in (["--capture", "tokenize", "--gguf", "g"], ["--capture", "inference", "--scripted", "s"],
                     ["--capture", "scripted", "--gguf", "g"], ["--smoke", "--gguf", "g"], ["--audit", "r"]):
            with patch.object(sys, "argv", ["test", "--stage", "x", "--out", "y", *argv]), \
                    patch.object(lab.base, "capture", side_effect=AssertionError), redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit):
                lab.main()


if __name__ == "__main__":
    unittest.main()
