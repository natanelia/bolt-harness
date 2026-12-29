"""A reader upgrade may recognize an old run but cannot relabel or create one."""
import json
from pathlib import Path
import tempfile
import unittest

import audit_terminal
import bench_welcome
import recorded_drivers as drivers
import repeated_flood

ROOT = Path(__file__).resolve().parents[1]


class HistoricalReaders(unittest.TestCase):
    def test_every_pin_is_distinct_and_current(self):
        for name, (old, new) in drivers.PROFILES.items():
            with self.subTest(name=name):
                folder = {"checkout.py": "integrations/mcp", "handbook.py": "integrations/addons",
                          "bench_grouped.py": "experiments/addons/grouped-search",
                          "peer.py": "integrations/local", "chatgpt_server.py": "tests/fixtures"}.get(
                    name, "scripts")
                self.assertNotEqual(old, new)
                self.assertEqual(drivers.historical_recorder(ROOT / folder / name), old)
                with self.assertRaisesRegex(ValueError, "Unreviewed"):
                    drivers.archived_map({name: old})

    def test_changed_reader_never_accepts_the_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bench_welcome.py"
            path.write_bytes(Path(bench_welcome.__file__).read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "Unreviewed"):
                drivers.historical_recorder(path)

    def test_keep_current_and_historical_recorder_checks_distinct(self):
        folder = ROOT / "evidence/alpha9/terminal"
        with self.assertRaisesRegex(ValueError, "Wrong run or provenance"):
            repeated_flood.audit(folder / "flood.jsonl", None, "full")
        with self.assertRaisesRegex(ValueError, "Different binary, driver"):
            audit_terminal.check_chat_flow.audit(folder / "flow.jsonl")

        actual = json.loads((folder / "chat.json").read_bytes())
        actual["script"] = drivers.PROFILES["check_chat.py"][1]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "chat.json"
            path.write_text(json.dumps(actual))
            with self.assertRaisesRegex(ValueError, "Different idle"):
                audit_terminal.idle(path, actual["binary"])
