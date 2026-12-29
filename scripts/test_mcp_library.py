"""Test the trusted reference launcher. Pass --nymcode /absolute/path/to/nymcode for offline client tests."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch


def module(name, path):
    spec = spec_from_file_location(name, path)
    item = module_from_spec(spec)
    spec.loader.exec_module(item)
    return item


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "integrations/addons/library/reference.py"
ref = module("reference", SCRIPT)
RULE = "The invoice total must include delivery. Vouchers apply to merchandise only. ✓\n".encode()
NYMCODE = None
SUPPORTED = sys.platform in ("linux", "darwin")


@unittest.skipUnless(SUPPORTED, "Unix socketpair client")
class Selection(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.project = self.root / "checkout"
        self.project.mkdir()
        self.rule = self.root / "invoice rule.md"
        self.rule.write_bytes(RULE)
        self.rule.chmod(0o600)
        self.argv = [sys.executable, "--base", str(self.project), "--reference", str(self.rule),
                     "--provider", "session"]
        self.task = ["--", "ask", "Find the invoice sum", "--read", "invoice.py"]
        isolated = patch.dict(os.environ, {}, clear=True)
        isolated.start()
        self.addCleanup(isolated.stop)

    def read(self):
        return ref.read_reference(self.rule, self.project)

    def test_profile_and_review(self):
        data = self.read()
        self.assertEqual(data, RULE)
        with patch.object(ref, "launch", side_effect=AssertionError), redirect_stdout(StringIO()) as output:
            self.assertEqual(ref.main([*self.argv, "--review", *self.task]), 0)
        review = json.loads(output.getvalue())
        self.assertEqual(review["profile"]["arguments"], {"sha256": sha256(RULE).hexdigest()})
        self.assertEqual(review["bytes"], len(RULE))
        self.assertNotIn("delivery", output.getvalue())
        self.assertNotIn(self.task[2], output.getvalue())

    def test_profile_check_uses_private_one_shot_metadata_and_no_payload(self):
        paths = []
        os.environ.update(NYMCODE_MANAGED_POLICY="/tmp/policy", NYMCODE_LOCAL_SECRET="local",
                          AWS_BEARER_TOKEN_BEDROCK="bedrock")

        def probe(argv, env, data):
            path = argv[6]
            self.assertEqual(argv, [Path(sys.executable).resolve(), "--bare", "mcp-probe",
                                    "--base", self.project, "--mcp-server", path, "--json"])
            self.assertEqual(env, {"PATH": "/usr/bin:/bin", "NYMCODE_MANAGED_POLICY": "/tmp/policy"})
            self.assertEqual(data, b"")
            self.assertFalse(path.is_relative_to(self.project))
            self.assertEqual(path.stat().st_mode & 0o077, 0)
            self.assertEqual(path.read_bytes(), ref.compact(ref.profile(self.rule.read_bytes())))
            self.assertNotIn(path, paths)
            paths.append(path)
            return 2

        with patch.object(ref, "launch", side_effect=probe):
            for rule in (RULE, b"Changed rule."):
                self.rule.write_bytes(rule)
                self.assertEqual(ref.main([*self.argv[:-2], "--check-profile"]), 2)
                self.assertFalse(paths[-1].parent.exists())
        self.assertEqual(len(paths), 2)

    def test_profile_check_rejects_task_provider_missing_or_unsafe_reference(self):
        with patch.object(ref, "launch", side_effect=AssertionError), redirect_stderr(StringIO()):
            for args in (self.argv[:3], self.argv, [*self.argv[:-2], *self.task],
                         [*self.argv[:-2], "--probe"], [*self.argv[:-2], "--review"],
                         [*self.argv[:-2], "--approve", "unknown"]):
                with self.assertRaises(SystemExit):
                    ref.main(["--check-profile", *args])
            self.rule.write_bytes(b"api_key=example")
            with self.assertRaises(ref.SelectionError):
                ref.main([*self.argv[:-2], "--check-profile"])

    def test_scope_changes_stop_before_launch(self):
        with redirect_stdout(StringIO()) as output:
            ref.main([*self.argv, "--review", *self.task])
        approve = ["--approve", json.loads(output.getvalue())["approval"]]
        with patch.object(ref, "launch", side_effect=AssertionError), redirect_stderr(StringIO()):
            for edits in ([*self.task, "--read", "tax.py"], [*self.task, "--provider=local"],
                          [*self.task, "--base=."], [*self.task, "--mcp-server", "file.json"]):
                with self.assertRaises(SystemExit):
                    ref.main([*self.argv, *approve, *edits])
            with self.assertRaises(SystemExit):
                ref.main([*self.argv[:-1], "chatgpt", *approve, *self.task])
            self.rule.write_bytes(RULE.replace(b"must", b"must not"))
            with self.assertRaises(SystemExit):
                ref.main([*self.argv, *approve, *self.task])

    def test_reject_links_special_files_and_checkout(self):
        inside = self.project / "invoice.md"
        self.rule.rename(inside)
        with self.assertRaises(ValueError):
            ref.read_reference(inside, self.project)
        self.rule.symlink_to(inside)
        with self.assertRaises(ValueError):
            self.read()
        self.rule.unlink()
        os.link(inside, self.rule)
        with self.assertRaises(ValueError):
            self.read()
        self.rule.unlink()
        os.mkfifo(self.rule)
        with self.assertRaises(ValueError):
            self.read()
        link = self.root / "alias"
        link.symlink_to(self.project)
        with self.assertRaises(OSError):
            ref.read_reference(link / "invoice.md", self.project)

    def test_invalid_payloads_and_boundary(self):
        for value in (b"", b" ", b"x" * 4097, b"\xff", b"\x1b[3m", b"api_key=example", b'{"a":"b"}', "x\u202ey".encode()):
            self.rule.write_bytes(value)
            with self.assertRaises(ValueError):
                self.read()
        self.rule.write_bytes(b"one " * 1024)
        self.assertEqual(len(self.read()), 4096)
        self.rule.chmod(0o622)
        with self.assertRaises(ValueError):
            self.read()

    def test_only_selected_nymcode_credentials_and_mandatory_policy(self):
        os.environ.update(NYMCODE_MANAGED_POLICY="/tmp/policy", NYMCODE_LOCAL_SECRET="local",
                          AWS_BEARER_TOKEN_BEDROCK="bedrock", PYTHONPATH="untrusted")
        for provider, key in [("bedrock", "AWS_BEARER_TOKEN_BEDROCK"), ("local", "NYMCODE_LOCAL_SECRET"),
                              ("chatgpt", None), ("session", None), (None, None)]:
            env = ref.environment(provider)
            self.assertEqual(env.pop("NYMCODE_MANAGED_POLICY"), "/tmp/policy")
            self.assertEqual(set(env), {"PATH", key} if key else {"PATH"})


class Peer(unittest.TestCase):
    @staticmethod
    def frames():
        def frame(method, **fields):
            return ref.compact(dict(jsonrpc="2.0", method=method, **fields)) + b"\n"

        return [
            frame("initialize", id=1, params={"clientInfo": {"name": "nymcode", "version": "5"},
                                              "capabilities": {}, "protocolVersion": ref.PROTOCOL}),
            frame("notifications/initialized"),
            frame("tools/list", id=2, params={}),
            frame("tools/call", id=3, params={"name": "reference.read",
                                             "arguments": {"sha256": sha256(RULE).hexdigest()}}),
        ]

    def test_probe_and_exact_one_use(self):
        frames = self.frames()
        payload = BytesIO(RULE)
        output = BytesIO()
        ref.serve(payload, BytesIO(b"".join(frames[:3])), output)
        self.assertEqual(payload.tell(), 0)
        self.assertEqual(len(output.getvalue().splitlines()), 2)
        with self.assertRaisesRegex(ValueError, "probe only"):
            ref.serve(BytesIO(), BytesIO(b"".join(frames)), BytesIO())
        incoming = BytesIO(b"".join(frames + [frames[-1]]))
        output = BytesIO()
        ref.serve(payload, incoming, output)
        self.assertEqual(incoming.read(), frames[-1])
        self.assertEqual(json.loads(output.getvalue().splitlines()[-1])["result"]["content"],
                         [{"type": "text", "text": RULE.decode()}])

    def test_wrong_order_argument_duplicate_and_incomplete(self):
        frames = self.frames()
        for bad in (frames[0], frames[-1][:-1], frames[-1].replace(b'"id":3', b'"id":3,"id":3'),
                    frames[-1].replace(b'"sha256":"', b'"sha256":"0'), b"x" * 65536 + b"\n"):
            output = BytesIO()
            with self.assertRaises(ValueError):
                ref.serve(BytesIO(RULE), BytesIO(b"".join(frames[:3]) + bad), output)
            self.assertEqual(len(output.getvalue().splitlines()), 2)


class Candidate(unittest.TestCase):
    """Only the real session adapter and terminal commands. Never submit to a model."""
    def setUp(self):
        if not SUPPORTED or not NYMCODE:
            self.skipTest("Pass --nymcode PATH for local client exercises")
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name).resolve()
        self.project = self.home / "project"
        self.project.mkdir()
        self.file = self.project / "invoice.py"
        self.file.write_bytes(b"total = goods + delivery\n")
        self.rule = self.home / "invoice.md"
        self.rule.write_bytes(RULE)
        self.rule.chmod(0o600)
        self.policy = self.home / "managed.json"
        self.allow(["read", "session", "mcp"])
        self.env = dict(HOME=str(self.home), LANG="C.UTF-8", TERM="dumb", PATH="",
                        NYMCODE_MANAGED_POLICY=str(self.policy))
        self.argv = [sys.executable, "-IS", str(SCRIPT), str(NYMCODE), "--base", str(self.project)]
        self.args = ["--reference", str(self.rule), "--provider", "session"]
        self.ask = ["--", "ask", "How is the total computed?", "--read", "invoice.py", "--json",
                    "--state", str(self.home / "state")]

    def allow(self, rights):
        policy = dict(schema="bolt.policy/1", version=1, expires_ms=int(time.time()*1000)+300000,
                      projects=[str(self.project)], require_contract=True, allow=rights,
                      seconds=60, memory_mib=1024, max_edits=0, max_decisions=3)
        self.policy.write_text(json.dumps(policy))

    def invoke(self, *args, actions=(), code=0):
        raw = b"".join(ref.compact(action) + b"\n" for action in actions)
        result = subprocess.run([*self.argv, *args], cwd=self.project, env=self.env, input=raw,
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, code, (result.stderr, result.stdout[-500:]))
        self.assertFalse(result.stderr)
        return [json.loads(row) for row in result.stdout.splitlines()]

    def approved(self, args, task):
        review = subprocess.check_output([*self.argv, *args, "--review", *task], cwd=self.project,
                                         env=self.env, timeout=10)
        return [*args, "--approve", json.loads(review)["approval"], *task]

    def test_probe_and_session(self):
        probe, = self.invoke("--probe")
        self.assertEqual(probe["result"]["inventory"], ref.INVENTORY)
        self.assertEqual(probe["result"]["tools"][0]["name"], "reference.read")
        checked, = self.invoke("--check-profile", "--reference", str(self.rule))
        self.assertEqual((checked["event"], checked["status"]), ("terminal", "answered"))
        self.assertNotIn("receipt", checked)
        self.assertIsNone(checked.get("task"))
        self.assertIs(checked["result"]["profile_matches"], True)
        self.assertIs(checked["result"]["tool_invoked"], False)
        self.assertEqual(checked["result"]["inventory"], ref.INVENTORY)
        binding = checked["result"]["selection"]
        self.assertEqual(binding["tool"], "reference.read")
        self.assertNotIn(b"Vouchers apply", ref.compact(checked))
        self.assertNotIn(sha256(RULE).hexdigest().encode(), ref.compact(checked))
        self.assertFalse((self.home / "state").exists())
        moves = [dict(op="run", name="mcp", input='{"name":"reference"}'),
                 dict(op="inspect", path="invoice.py"),
                 dict(op="finish", answer="The total adds goods and delivery.", refs=["s1"])]
        events = self.invoke(*self.approved(self.args, self.ask), actions=moves)
        advice, source = [event["result"] for event in events if event["event"] == "observation"]
        self.assertEqual(advice, dict(advisory=True, calls=1, tool="mcp", value=RULE.decode()))
        self.assertEqual(source["span"], "s1")
        receipt = events[-1]["receipt"]
        self.assertEqual(receipt["addons"]["mcp"], binding)
        self.assertEqual(receipt["status"], "answered")
        self.assertEqual(receipt["usage"]["mcp_requests"], 1)
        self.assertEqual(receipt["references"][0]["path"], self.file.name)
        self.assertFalse(receipt["host_changes"])
        self.assertEqual(receipt["provider"], "session")
        self.assertFalse(receipt["unresolved_effects"])
        self.assertNotIn(b"Vouchers apply", ref.compact(receipt))
        journal, = (self.home / "state").glob("*.nymcode")
        self.assertNotIn(b"Vouchers apply", journal.read_bytes())
        self.assertEqual(list(self.project.iterdir()), [self.file])
        self.assertEqual(self.file.read_bytes(), b"total = goods + delivery\n")

    def test_managed_denial(self):
        approved = self.approved(self.args, self.ask)
        self.allow(["read", "session"])
        for args in (["--probe"], ["--check-profile", "--reference", str(self.rule)], approved):
            denied, = self.invoke(*args, code=2)
            self.assertEqual(denied["status"], "blocked")
            self.assertNotIn(b"Vouchers apply", ref.compact(denied))

    def test_profile_check_recomputes_selection_when_file_changes(self):
        self.allow(["mcp"])
        check = ["--check-profile", "--reference", str(self.rule)]
        first, = self.invoke(*check)
        self.rule.write_bytes(b"A different reference.\n")
        second, = self.invoke(*check)
        old, new = (event["result"]["selection"] for event in (first, second))
        self.assertEqual(old["inventory"], new["inventory"])
        self.assertNotEqual(old["id"], new["id"])
        self.assertNotEqual(old["arguments_id"], new["arguments_id"])
        self.assertNotIn(b"A different reference", ref.compact(second))
        self.assertFalse((self.home / "state").exists())

    def test_cancel_selected_but_unused_service(self):
        approved = self.approved(self.args, self.ask)
        with subprocess.Popen([*self.argv, *approved], cwd=self.project, env=self.env, bufsize=0,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as cli:
            try:
                for expected in ("plan", "decision_required"):
                    self.assertTrue(select.select([cli.stdout], [], [], 5)[0])
                    self.assertEqual(json.loads(cli.stdout.readline())["event"], expected)
                cli.send_signal(signal.SIGINT)
                self.assertEqual(cli.wait(timeout=5), 130)
                terminal = json.loads(cli.stdout.read())
                self.assertEqual((terminal["event"], terminal["status"]), ("terminal", "cancelled"))
                self.assertFalse(cli.stderr.read())
                self.assertNotIn(b"Vouchers apply", ref.compact(terminal))
            finally:
                if cli.poll() is None:
                    cli.stdin.close()
                    cli.terminate()

    def test_chat_inspect_and_clear_without_a_request(self):
        chat = module("check_chat", ROOT / "scripts/check_chat.py")
        args = self.approved([*self.args[:-1], "chatgpt"], ["--", "chat", "--account", "default"])
        with chat.terminal(sys.executable, self.home, [*self.argv[1:], *args],
                           NYMCODE_MANAGED_POLICY=str(self.policy)) as (_, fd, _):
            for command, expected in [(None, b"reference.read"), (b"/mcp", b"reference.read"),
                                      (b"/mcp clear", b"No add-ons selected.")]:
                if command:
                    os.write(fd, command + b"\r")
                reply = chat.receive(fd, chat.PROMPT)
                self.assertIn(expected, reply)
                self.assertNotIn(b"Vouchers apply", reply)
            os.write(fd, b"/exit\r")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, add_help=False)
    parser.add_argument("--nymcode", type=Path)
    opts, args = parser.parse_known_args()
    NYMCODE = opts.nymcode.resolve(strict=True) if opts.nymcode else None
    unittest.main(argv=[sys.argv[0], *args])
