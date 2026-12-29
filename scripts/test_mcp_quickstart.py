"""Check the documented shell arguments and replay the offline MCP exercise."""
import io
import json
from pathlib import Path
import re
import runpy
import shlex
import subprocess
import sys
import tempfile
import tomllib
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "integrations/mcp/checkout.py"
DEMO = runpy.run_path(str(EXAMPLE))
DRIVER = runpy.run_path(str(ROOT / "scripts/check_mcp_quickstart.py"))
PEER = runpy.run_path(str(ROOT / "scripts/read_task_peer.py"))
MESSAGES = runpy.run_path(str(ROOT / "scripts/mcp_messages.py"))


def replies():
    tools = [dict(name=n) for n in DEMO["TOOLS"]]
    info = dict(protocolVersion=DEMO["PROTOCOL"], serverInfo=dict(name="nymcode"))
    plan = dict(event="plan", selection=[dict(path=DEMO["FILE"], editable=False)],
                base="base", intent="ask", limits=dict(bare=True))
    result = dict(path=DEMO["FILE"], text=DEMO["LINE"], span="fresh", start=7, end=7, editable=False)
    seen = dict(event="observation", op="inspect", result=result)
    ref = dict(path=DEMO["FILE"], revision="base", line=7, content=DEMO["span_digest"]())
    ref.update({"from": 239, "to": 314})
    usage = dict(edits=0, decisions=2, checks=0, guest_attempts=0, api_key_calls=0, chatgpt_requests=0,
                 codex_invocations=0)
    receipt = dict(status="answered", task="task", references=[ref], base="base", answer=DEMO["ANSWER"],
                   host_changes=False, unresolved_effects=[], provider="session", usage=usage)
    terminal = dict(event="terminal", status="answered", exit=0, receipt=receipt)
    events = [plan, dict(event="decision_required"), seen, dict(event="decision_required"), terminal]
    for seq, event in enumerate(events, 1):
        event.update(task="task", seq=seq)
    return [info, dict(tools=tools), events[:2], events[2:4], events[4:]]


def replay(items):
    stream = io.BytesIO()
    for ident, result in enumerate(items, 1):
        if ident >= 3:
            text = json.dumps(dict(events=result))
            result = dict(isError=False, content=[dict(type="text", text=text)])
        reply = dict(jsonrpc="2.0", id=ident, result=result)
        stream.write(json.dumps(reply).encode() + b"\n")
    stream.seek(0)
    process = SimpleNamespace(stdin=io.BytesIO(), stdout=stream)
    DEMO["connect"](process)
    return list(map(json.loads, process.stdin.getvalue().splitlines()))


def scripted(arm, turns=3):
    """Play the exact generated SSE events back as linked Messages tool results."""
    exchange = MESSAGES["Exchange"](arm, DEMO, PEER)
    content = [dict(type="text", text=MESSAGES["PROMPT"])]
    history = [dict(role="user", content=content)]
    tools = [dict(name=exchange.prefix + name) for name in DEMO["TOOLS"]]
    if arm == "claude":
        tools.append(dict(name="DeferredToolPlaceholder"))
        history.append(dict(role="system", content="Deferred tools"))
    body = dict(messages=history, model=PEER["MODEL"], stream=True, tools=tools)
    for events in replies()[2:2+turns]:
        stream = exchange.reply(body, len(PEER["encode"](body)))
        frames = [json.loads(line[6:]) for line in stream.splitlines() if line.startswith(b"data: ")]
        use = frames[1]["content_block"]
        use["input"] = json.loads(frames[2]["delta"]["partial_json"])
        text = json.dumps(dict(events=events))
        reply = [dict(type="text", text=text)] if arm == "claude" else text
        seen = dict(type="tool_result", tool_use_id=use["id"], content=reply)
        history.extend([dict(role="assistant", content=[use]), dict(role="user", content=[seen])])
    return exchange, body


class Quickstart(unittest.TestCase):
    def test_client_commands_match_quickstart(self):
        docs = (ROOT / "docs/MCP_QUICKSTART.md").read_text(encoding="utf-8")
        server = DEMO["definition"]("$NYMCODE", "$CHECKOUT")
        self.assertEqual(server["args"], ["mcp", "--bare", "--base", "$CHECKOUT", "--read", "shop/pricing.py"])
        for client in ("codex", "pi", "claude", "agy"):
            commands = re.findall(rf"^{client} mcp .+$", docs, re.M)
            remove, = re.findall(rf"`({client} mcp remove [^`]+)`", docs)
            observed = [shlex.split(command) for command in [*commands, remove]]
            expected = [[client, *args] for args in DRIVER["commands"](client, server)]
            self.assertEqual(observed, expected)
            self.assertIn('"$NYMCODE"', commands[0])
            self.assertIn('"$CHECKOUT"', commands[0])

    def test_codex_session_uses_same_single_file_grant(self):
        docs = (ROOT / "docs/MCP_QUICKSTART.md").read_text(encoding="utf-8")
        command, = re.findall(r"^codex -c .+$", docs, re.M)
        program, flag, option = shlex.split(command)
        self.assertEqual([program, flag], ["codex", "-c"])
        expected = DEMO["definition"]("/opt/NymCode demo/nymcode", "/opt/NymCode demo/examples/checkout")
        self.assertEqual(tomllib.loads(option), {"mcp_servers": {"nymcode-demo": expected}})

    def test_config_is_print_only_with_absolute_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            # A non-executable placeholder is intentional. This path must never launch it.
            path = Path(folder) / "NymCode demo"
            path.touch()
            out = subprocess.check_output([sys.executable, "-IS", EXAMPLE, path.name, "--config"],
                                          cwd=folder, timeout=5)
            expected = {"command": str(path.resolve()),
                        "args": ["mcp", "--bare", "--base", str(ROOT / "examples/checkout"),
                                 "--read", "shop/pricing.py"]}
            self.assertEqual(json.loads(out), expected)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_exact_bundled_witness(self):
        source = (DEMO["CHECKOUT"] / DEMO["FILE"]).read_bytes()
        self.assertEqual(source.splitlines(keepends=True)[6], DEMO["LINE"].encode())
        self.assertEqual(source.index(DEMO["LINE"].encode()), DEMO["OFFSET"])

    def test_finishes_with_live_span(self):
        sent = replay(replies())
        self.assertEqual([r.get("id") for r in sent], [1, None, 2, 3, 4, 5])
        self.assertEqual([r["params"]["name"] for r in sent[3:]],
                         ["nymcode_start", "nymcode_inspect", "nymcode_finish"])
        self.assertEqual(sent[-1]["params"]["arguments"]["refs"], ["fresh"])

    def test_fresh_review_must_match_and_use_the_task_id(self):
        saved = replies()[-1][0]
        receipt = saved["receipt"]
        receipt["task"] = "c" * 32
        response = SimpleNamespace(returncode=0, stdout=json.dumps(saved).encode() + b"\n")
        with patch("subprocess.run", return_value=response) as run:
            DEMO["review"]("nymcode", receipt)
            self.assertEqual(run.call_args.args[0], ["nymcode", "--bare", "--json", "review", "c" * 32])
            with self.assertRaises(ValueError):
                DEMO["review"]("nymcode", dict(receipt, answer="Different answer"))
            run.reset_mock()
            with self.assertRaises(ValueError):
                DEMO["review"]("nymcode", dict(receipt, task="--help"))
            run.assert_not_called()

    def test_rejects_different_inventory_source_receipt_and_authority(self):
        for change in (
            lambda rows: rows[1]["tools"].append(dict(name="nymcode_change")),
            lambda rows: rows[2][0]["selection"][0].update(editable=True),
            lambda rows: rows[3][0]["result"].update(text="another line"),
            lambda rows: rows[3][0].update(seq=8),
            lambda rows: rows[4][0]["receipt"]["usage"].update(guest_attempts=1),
            lambda rows: rows[4][0]["receipt"].update(unresolved_effects=["pending"]),
            lambda rows: rows[4][0]["receipt"]["references"][0].update(content="0" * 64),
            lambda rows: rows[4][0]["receipt"]["references"][0].update(revision="stale"),
            lambda rows: rows[4][0]["receipt"]["references"][0].update(to=315),
        ):
            rows = replies()
            change(rows)
            with self.subTest(change=change), self.assertRaises(ValueError):
                replay(rows)

    def test_both_native_tool_result_shapes(self):
        for arm in ("claude", "pi"):
            with self.subTest(arm=arm):
                exchange, body = scripted(arm)
                self.assertFalse(exchange.done)
                self.assertEqual(exchange.calls[2]["input"]["refs"], ["fresh"])
                response = exchange.reply(body, len(PEER["encode"](body)))
                self.assertIn(DEMO["ANSWER"].encode(), response)
                self.assertTrue(exchange.done)
                with self.assertRaises(ValueError):
                    exchange.reply(body, len(PEER["encode"](body)))

    def test_rejects_broken_links_and_changed_messages(self):
        for change in (
            lambda body: body["tools"].append(dict(name="unexpected")),
            lambda body: body["messages"][0]["content"][0].update(text="Another task"),
            lambda body: body["messages"][-1]["content"][0].update(is_error=True),
            lambda body: body["messages"][-1]["content"][0].update(tool_use_id="toolu_previous"),
            lambda body: body["messages"][-2]["content"][0].update(name="another_tool"),
            lambda body: body["messages"][-2]["content"][0]["input"].update(refs=["s1"]),
            lambda body: body["messages"][2]["content"][0].update(content='{"events":[]}'),
            lambda body: body["messages"].pop(),
        ):
            exchange, body = scripted("pi")
            change(body)
            with self.subTest(change=change), self.assertRaises(ValueError):
                exchange.reply(body, len(PEER["encode"](body)))


if __name__ == "__main__":
    unittest.main()
