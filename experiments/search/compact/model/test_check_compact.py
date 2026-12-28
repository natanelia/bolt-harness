"""Fast offline tests for compact reader evidence and negative controls."""
from io import BytesIO
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_compact as model


class EvidenceTests(unittest.TestCase):
    def test_variants(self):
        variants = list(model.cases())
        self.assertEqual(29, len(variants))
        self.assertEqual(29, len({v[0] for v in variants}))
        self.assertEqual(29, len({v[1] for v in variants}))
        self.assertIn("PROPERTY Terminates", variants[0][2])
        for _, _, config, rule, steps in variants[1:]:
            self.assertEqual(config.split(), ["SPECIFICATION", "Spec", "INVARIANT", rule])
            self.assertGreater(steps, 1)

    def test_recorded_pair_matches_current_experiment(self):
        model.validate(model.read(model.REPORT))

    def test_reject_incomplete_evidence(self):
        model.validate(model.suite())
        for path, changed in (
            (["inputs", "experiments/search/compact/reader.patch"], "0" * 64),
            (["engines", "tlc"], None),
            (["engines", "tla-ts", "version"], "unknown"),
            (["engines", "tlc", "generated"], 0),
            (["engines", "tlc", "distinct"], 0),
            (["engines", "tlc", "depth"], float(model.GRAPH[2])),
            (["engines", "tlc", "witnesses", "ClosingReads"], None),
            (["engines", "tla-ts", "witnesses", "CancelBusy", "steps"], 2),
            (["engines", "tlc", "mutations", "extra_frame", "violated"], "Admitted"),
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                report = current = model.suite()
                for key in path[:-1]:
                    current = current[key]
                if changed is None:
                    del current[path[-1]]
                else:
                    current[path[-1]] = changed
                model.validate(report)
        with self.assertRaises(ValueError):
            model.validate(model.suite(replay="graph"))

    def test_reject_duplicate_keys_and_oversize(self):
        for data in (b'{"x":{"n":1,"n":1}}', b'{}' + b' ' * 262143):
            with self.assertRaises(ValueError):
                model.read(Mock(open=Mock(return_value=BytesIO(data))))

    def test_engine_failures_are_not_counterexamples(self):
        engines = [(k, [k], v) for k, v in model.VERSIONS.items()]
        with patch.object(model.check, "engines", return_value=engines[:1]), self.assertRaises(ValueError):
            model.suite("dummy")
        with patch.object(model.check, "engines", return_value=engines):
            with patch.object(model.check, "run", side_effect=RuntimeError()), self.assertRaises(RuntimeError):
                model.suite("dummy", "early_join")
            with patch.object(model.check, "run", return_value=(0, 0, 0)), self.assertRaises(ValueError):
                model.suite("dummy", "graph")
            wrong = dict(violated="Bounded", steps=1)
            with patch.object(model.check, "run", return_value=wrong), self.assertRaises(ValueError):
                model.suite("dummy", "extra_frame")


if __name__ == "__main__":
    unittest.main()
