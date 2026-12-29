import hashlib
import json
import unittest

from chat_study import aggregate
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = (ROOT/"evidence/alpha16/chat-trials.jsonl").read_bytes()


class Comparison(unittest.TestCase):
    def test_actual_results(self):
        data = aggregate(RAW)
        header, *rows, end = map(json.loads, RAW.splitlines())
        baseline = json.loads((ROOT/"evidence/alpha12/cli/terminal.jsonl").read_bytes().splitlines()[0])
        for arm in ("pi", "codex", "claude", "agy"):
            self.assertEqual(header["binaries"][arm], baseline["binaries"][arm])
        for arm in ("bolt", "pi", "claude", "codex"):
            self.assertEqual(sum(row["arm"] == arm and row["cycle"] > 0 for row in rows), 100)
            totals = sorted(sum(x["pss_kib"] for x in row["ten"]) for row in rows
                            if row["arm"] == arm and "ten" in row and row["cycle"])
            self.assertEqual(len(totals), 10)
            self.assertEqual(data["ten"][arm], (totals[4]/1024, totals[0]/1024, totals[-1]/1024))
            self.assertNotIn("agy", data["ten"])
        for source, key in (("measure_chats.cpp","reader"), ("bench_chats16.py","benchmark"),
                            ("bench_first_screen.py","script"), ("screen_pss.h","pss_header")):
            content = (ROOT/"scripts"/source).read_bytes()
            self.assertEqual(hashlib.sha256(content).hexdigest(), header["drivers"][key])

    def test_unusable_samples(self):
        for defect in ("truncated", "duplicate", "expired", "missing echo", "one missing terminal", "invalid PSS"):
            with self.subTest(defect):
                rows = list(map(json.loads, RAW.splitlines()))
                row = next(row for row in rows if "ten" in row and row["cycle"] > 0)
                if defect == "truncated":
                    rows.pop()
                if defect == "duplicate":
                    rows[-2] = rows[-3]
                if defect == "expired":
                    rows[0]["versions"]["bolt"] = "5.0.0-alpha.14"
                if defect == "missing echo":
                    row["echo_ns"] = 0
                if defect == "one missing terminal":
                    row["ten"].pop()
                if defect == "invalid PSS":
                    row["ten"][0]["status"] = "changed"
                with self.assertRaises(ValueError):
                    aggregate("\n".join(map(json.dumps, rows)).encode())
