import json
from pathlib import Path
import tempfile
import unittest

import audit_reader as audit

DATA = Path(__file__).resolve().parents[1] / "evidence" / "development"


class SourceTrialAudit(unittest.TestCase):
    def test_paired_orders_and_all_classifier_observations_are_required(self):
        path = DATA / "avx7-language.json"
        self.assertEqual(len(audit.audit(path)), 5)
        data = json.loads(path.read_text())
        group = data["results"][0]
        first = group["observations"][0]
        first["order"].reverse()
        with self.assertRaises(ValueError):
            audit.classifier(data)
        first["order"].reverse()
        first["rust"] = -1
        with self.assertRaises(ValueError):
            audit.classifier(data)
        group["observations"].pop()
        with self.assertRaises(ValueError):
            audit.classifier(data)

    def test_summary_is_derived_from_intervals(self):
        item = json.loads((DATA / "avx7-language-native.json").read_text())
        self.assertEqual(len(audit.classifier(item)), 5)
        item["results"][-1]["timings"]["clang"]["p95_ns"] += 1
        with self.assertRaisesRegex(ValueError, "statistics"):
            audit.classifier(item)

    def test_warmups_missing_arms_and_modified_summaries(self):
        path = DATA / "count-full.jsonl"
        self.assertIn("identifier", audit.audit(path))
        rows = path.read_bytes().splitlines(keepends=True)
        header, first, second, *rest = rows
        last = json.loads(rows[-1])
        last["summary"]["python"]["candidate_faster"] += 1
        fake = json.dumps(last).encode() + b"\n"
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "input.jsonl"
            for altered in [[header, *rest], [header, second, first, *rest],
                            rows[:-1], [*rows[:-1], fake], [*rows, b"\n"]]:
                copy.write_bytes(b"".join(altered))
                with self.assertRaises(ValueError):
                    audit.audit(copy)

    def test_duplicate_fields_and_torn_lines_fail(self):
        from io import BytesIO
        for raw in (b'{"n":1,"n":2}\n', b'{"n":1}'):
            with self.assertRaises(ValueError):
                audit.record(BytesIO(raw))


if __name__ == "__main__":
    unittest.main()
