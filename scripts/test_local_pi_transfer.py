"""Checks the local Pi compatibility protocol without launching a CLI or a model."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import local_pi_transfer as pi
from local_pi_transfer_worker import approved
from test_local_transfer import ARCHIVE


class IsolatedPi(unittest.TestCase):
    def test_gate_is_project_only_and_never_executes_commands(self):
        files = {"readme.ts": "const view = 10;\n"}
        seen = set(files)
        for path in ("readme.ts", "./readme.ts", "/work/readme.ts"):
            action = dict(name="read", arguments={"path": path})
            self.assertEqual(approved(action, files, set(), False, 0), ("read", "readme.ts"))
        forbidden = [
            dict(name="bash", arguments={"command": "example"}),
            dict(name="run", arguments={"path": "readme.ts"}),
            dict(name="write", arguments={"path": "readme.ts"}),
            dict(name="ls", arguments={"path": "/"}),
            dict(name="ls", arguments={"path": ".", "extra": True}),
            dict(name="read", arguments={"path": "../project/readme.ts"}),
            dict(name="read", arguments={"path": "/work/elsewhere.ts"}),
            dict(name="read", arguments={"path": "/proc/self/environ"}),
            dict(answer="text", refs=[], command="example"),
        ]
        for call in forbidden:
            self.assertIsNone(approved(call, files, seen, True, 0))

    def test_change_is_bounded_to_observed_files_and_checks_no_answer(self):
        files = {"example.py": "X = 1\n"}
        change = dict(name="edit", arguments=dict(path="example.py", edits=[dict(oldText="1", newText="unknown")]))
        self.assertEqual(("edit", "example.py"), approved(change, files, set(files), True, 0))
        for seen, write, count in ((set(), True, 0), (set(files), False, 0), (set(files), True, 2)):
            self.assertIsNone(approved(change, files, seen, write, count))
        for key, value in (("oldText", ""), ("newText", "x"*4097), ("newText", "\x00")):
            invalid = deepcopy(change)
            invalid["arguments"]["edits"][0][key] = value
            self.assertIsNone(approved(invalid, files, set(files), True, 0))

    def test_scripts_replay_with_no_model_or_account(self):
        with patch("subprocess.Popen", side_effect=AssertionError("Replay started a worker")):
            scripts = pi.audit(ARCHIVE/"pi-scripted.jsonl", "scripted")
            tokens = pi.audit(ARCHIVE/"pi-tokenize.jsonl", "tokenize")
        self.assertEqual(len(scripts), len(pi.bolt.TRIALS))
        for a, b in zip(scripts, tokens, strict=True):
            self.assertTrue(a["grade"]["exact"] and b["grade"]["exact"])
            self.assertEqual(a["project"], b["project"])
            self.assertTrue(all(t["prompt_tokens"] > 0 and "output_tokens" not in t for t in b["turns"]))
        ask, fix = scripts[:2]
        for key, wrong in (("answer", "0"*64), ("refs", "a"*64), ("exit", 1),
                           ("project", "b"*64), ("status", "deadline"), ("calls", [])):
            self.assertFalse(pi.grade(dict(ask, **{key: wrong}))["exact"])
        no_read = deepcopy(ask)
        no_read["calls"][1]["ack"] = False
        self.assertFalse(pi.grade(no_read)["exact"])
        self.assertFalse(pi.grade(dict(fix, project=ask["project"]))["exact"])
        with self.assertRaises(ValueError):
            pi.validate_row(no_read, "scripted")


if __name__ == "__main__":
    unittest.main()
