"""Test the preview checker driver without running either model checker."""
import copy
import hashlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify


class Static(unittest.TestCase):
    def test_prefixes_and_mutation_sites(self):
        rows = list(verify.variants(verify.MODEL.read_text(), verify.CONFIG.read_text()))
        self.assertEqual(verify.coverage(), (629, 344, 11))
        self.assertEqual((len(verify.MUTATIONS), len(verify.PROBES)), (62, 21))
        self.assertEqual(len({row[2] for row in rows}), 83)
        self.assertIn(r'/\ (q.after = "full" \/ q.after = "missing")',
                      verify.MUTATIONS["grade_missing"][1])
        with self.assertRaisesRegex(ValueError, "Invalid"):
            list(verify.variants(verify.MODEL.read_text().replace('d = "identity"', 'FALSE'),
                                 verify.CONFIG.read_text()))

    def test_damage_is_rejected_even_when_engines_agree(self):
        # Fake metadata is kept in memory and exercises only the parser.
        base = dict(model=hashlib.sha256(verify.MODEL.read_bytes()).hexdigest(),
                    config=hashlib.sha256(verify.CONFIG.read_bytes()).hexdigest(),
                    generated=629, distinct=344, depth=11, mutations={}, witnesses={})
        for kind, name, _, rule in verify.variants(verify.MODEL.read_text(), verify.CONFIG.read_text()):
            base[kind][name] = {"steps": 3, "violated": rule}
        raw = Path.open

        def audit(pair):
            def stream(path, *args, **kwargs):
                if path.name in pair:
                    return io.BytesIO(json.dumps(pair[path.name]).encode())
                return raw(path, *args, **kwargs)

            with patch.object(Path, "open", stream):
                return verify.audit(Path("."))

        reports = {"report.json": dict(engine="tla-ts", version="0.0.24", **copy.deepcopy(base)),
                   "report-tlc.json": dict(engine="tlc", version="1.8.0", **copy.deepcopy(base))}
        self.assertEqual(audit(reports)["states"], 344)
        for damage in (
            lambda r: r.update(distinct=1),
            lambda r: r.update(model="x"),
            lambda r: r["mutations"]["omit_route"].update(violated="Other"),
            lambda r: r["witnesses"]["Checked"].update(steps=True),
            lambda r: r["witnesses"].pop("AgentCannotGrant"),
        ):
            damaged = copy.deepcopy(reports)
            for row in damaged.values():
                damage(row)
            with self.assertRaises(ValueError):
                audit(damaged)
        reports["report.json"]["witnesses"]["ReadAnswer"]["steps"] += 1
        with self.assertRaisesRegex(ValueError, "disagree"):
            audit(reports)


if __name__ == "__main__":
    unittest.main()
