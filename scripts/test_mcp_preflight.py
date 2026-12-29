"""Replay the profile-free MCP preflight without a binary or a client."""
import io
import json
from pathlib import Path
import runpy
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PROBE = runpy.run_path(str(ROOT / "integrations/mcp/preflight.py"))
FIXTURE = runpy.run_path(str(ROOT / "scripts/test_mcp_quickstart.py"))
FILE = "shop/unit price.py"


def replies():
    rows = FIXTURE["replies"]()
    rows[2][0]["selection"][0].update(path=FILE, bytes=314)
    rows[3][0]["result"]["path"] = FILE
    receipt = rows[4][0]["receipt"]
    receipt["references"][0]["path"] = FILE
    receipt["answer"] = PROBE["ANSWER"]
    return rows


def replay(rows):
    stream = io.BytesIO()
    for ident, result in enumerate(rows, 1):
        if ident >= 3:
            text = json.dumps(dict(events=result))
            result = dict(isError=False, content=[dict(type="text", text=text)])
        reply = dict(jsonrpc="2.0", id=ident, result=result)
        stream.write(json.dumps(reply).encode() + b"\n")
    stream.seek(0)
    proc = SimpleNamespace(stdin=io.BytesIO(), stdout=stream)
    PROBE["connect"](proc, FILE, 7)
    return list(map(json.loads, proc.stdin.getvalue().splitlines()))


class Preflight(unittest.TestCase):
    def test_cites_only_the_requested_line(self):
        calls = replay(replies())
        self.assertEqual([r.get("id") for r in calls], [1, None, 2, 3, 4, 5])
        self.assertEqual([c["params"]["name"] for c in calls[3:]],
                         ["nymcode_start", "nymcode_inspect", "nymcode_finish"])
        self.assertEqual(calls[4]["params"]["arguments"], dict(path=FILE, start=7, end=7, query=""))
        self.assertEqual(calls[5]["params"]["arguments"]["refs"], ["fresh"])
        self.assertNotIn(FIXTURE["DEMO"]["LINE"].strip(), json.dumps(calls))

    def test_refuses_changed_scope_or_evidence(self):
        for change in (
            lambda r: r[1]["tools"].append(dict(name="nymcode_change")),
            lambda r: r[2][0]["selection"][0].update(editable=True),
            lambda r: r[2][0]["selection"][0].update(bytes=313),
            lambda r: r[2][0]["selection"][0].update(bytes=314.0),
            lambda r: r[3][0]["result"].update(start=6),
            lambda r: r[3][0]["result"].update(text="different\n"),
            lambda r: r[4][0].update(task="different"),
            lambda r: r[4][0]["receipt"]["references"][0].update(path="other.py"),
            lambda r: r[4][0]["receipt"]["usage"].update(checks=1),
            lambda r: r[4][0]["receipt"]["usage"].update(decisions=2.0),
            lambda r: r[4][0]["receipt"].update(host_changes=True),
            lambda r: r[4][0]["receipt"].update(unresolved_effects=["unknown"]),
        ):
            with self.subTest(change=change):
                rows = replies()
                change(rows)
                with self.assertRaises(ValueError):
                    replay(rows)

    def test_invalid_file_selection_never_launches_nymcode(self):
        binary = Path(sys.executable).resolve()
        with tempfile.TemporaryDirectory() as root, patch("subprocess.Popen") as launch:
            for path in ("../example", "/absolute", "a//b", "a\\b", "C:example", "--scope"):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    PROBE["check"](binary, Path(root), path, 7)
            launch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
