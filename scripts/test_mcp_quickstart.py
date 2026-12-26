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
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "integrations/mcp/checkout.py"
DEMO = runpy.run_path(str(EXAMPLE))
DRIVER = runpy.run_path(str(ROOT / "scripts/check_mcp_quickstart.py"))


def replies():
    tools = [dict(name=n) for n in DEMO["TOOLS"]]
    info = dict(protocolVersion=DEMO["PROTOCOL"], serverInfo=dict(name="bolt"))
    plan = dict(event="plan", selection=[dict(path=DEMO["FILE"], editable=False)],
                base="base", intent="ask", limits=dict(bare=True))
    result = dict(path=DEMO["FILE"], text=DEMO["LINE"], span="fresh", start=7, end=7, editable=False)
    seen = dict(event="observation", op="inspect", result=result)
    ref = dict(path=DEMO["FILE"], revision="base", line=7, content=DEMO["span_digest"]())
    ref.update({"from": 239, "to": 314})
    receipt = dict(status="answered", task="task", references=[ref], base="base", answer=DEMO["ANSWER"],
                   host_changes=[], unresolved_effects=[], usage=dict(edits=0))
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


class Quickstart(unittest.TestCase):
    def test_client_commands_match_quickstart(self):
        docs = (ROOT / "docs/MCP_QUICKSTART.md").read_text(encoding="utf-8")
        server = DEMO["definition"]("$BH", "$CHECKOUT")
        for client in ("codex", "pi", "claude", "agy"):
            commands = re.findall(rf"^{client} mcp .+$", docs, re.M)
            remove, = re.findall(rf"`({client} mcp remove [^`]+)`", docs)
            observed = [shlex.split(command) for command in [*commands, remove]]
            expected = [[client, *args] for args in DRIVER["commands"](client, server)]
            self.assertEqual(observed, expected)
            self.assertIn('"$BH"', commands[0])
            self.assertIn('"$CHECKOUT"', commands[0])

    def test_config_is_print_only_with_absolute_paths(self):
        with tempfile.TemporaryDirectory() as folder:
            # A non-executable placeholder is intentional. This path must never launch it.
            path = Path(folder) / "Bolt demo"
            path.touch()
            out = subprocess.check_output([sys.executable, "-IS", EXAMPLE, path.name, "--config"],
                                          cwd=folder, timeout=5)
            self.assertEqual(json.loads(out), DEMO["definition"](path.resolve()))
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_exact_bundled_witness(self):
        source = (DEMO["CHECKOUT"] / DEMO["FILE"]).read_bytes()
        self.assertEqual(source.splitlines(keepends=True)[6], DEMO["LINE"].encode())
        self.assertEqual(source.index(DEMO["LINE"].encode()), DEMO["OFFSET"])

    def test_finishes_with_live_span(self):
        sent = replay(replies())
        self.assertEqual([r.get("id") for r in sent], [1, None, 2, 3, 4, 5])
        self.assertEqual([r["params"]["name"] for r in sent[3:]],
                         ["bolt_start", "bolt_inspect", "bolt_finish"])
        self.assertEqual(sent[-1]["params"]["arguments"]["refs"], ["fresh"])

    def test_rejects_different_inventory_source_receipt_and_authority(self):
        for change in (
            lambda rows: rows[1]["tools"].append(dict(name="bolt_change")),
            lambda rows: rows[2][0]["selection"][0].update(editable=True),
            lambda rows: rows[3][0]["result"].update(text="another line"),
            lambda rows: rows[3][0].update(seq=8),
            lambda rows: rows[4][0]["receipt"].update(unresolved_effects=["pending"]),
            lambda rows: rows[4][0]["receipt"]["references"][0].update(content="0" * 64),
            lambda rows: rows[4][0]["receipt"]["references"][0].update(revision="stale"),
            lambda rows: rows[4][0]["receipt"]["references"][0].update(to=315),
        ):
            rows = replies()
            change(rows)
            with self.subTest(change=change), self.assertRaises(ValueError):
                replay(rows)


if __name__ == "__main__":
    unittest.main()
