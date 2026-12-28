"""Offline checks of candidate configuration and archived control separation."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compare_readers as compare
import prepare


class Compact(unittest.TestCase):
    def test_reader_configurations_change_only_the_reader(self):
        baseline = prepare.release.input_files()
        with TemporaryDirectory() as tmp:
            identities = set()
            for key, (n, pages) in prepare.CONFIGS.items():
                root = Path(tmp) / key
                info = prepare.create(key, root)
                self.assertEqual((n, pages), (info["readers"], info["pages_per_helper"]))
                self.assertEqual([prepare.FILE], [p for p, data in baseline.items() if data != (root / p).read_bytes()])
                identities.add(info["fingerprint"])
            self.assertEqual(len(identities), len(prepare.CONFIGS))
            with self.assertRaises(FileExistsError):
                prepare.create("compact", Path(tmp) / "compact")
        with self.assertRaises(ValueError):
            prepare.variant(b"wrong implementation", "pair")

    def test_counts_and_protocol_are_separate(self):
        study = compare.protocol()
        self.assertEqual(study.BASE, prepare.release.EXECUTABLE)
        self.assertEqual(study.SCHEMA, "bolt.compact-reader/1")
        arms = study.arms({"release": 3, "pair": 2})
        self.assertEqual(arms["pair-parallel"], ("pair", 2))
        self.assertEqual(arms["pair-single"], ("pair", 0))
        for label, count in (("pair", 3), ("pair", 2.0), ("compact", 2), ("self", 4)):
            with self.subTest(label=label, count=count), self.assertRaises(ValueError):
                study.arms({"release": 3, label: count})

    def test_wrong_build_or_relabelled_treatment(self):
        pins = {name: dict(version=prepare.release.VERSION, base=prepare.release.CONTROLLER, name=name, readers=n,
                           pages_per_helper=pages, sha256=str(i)*64)
                for i, (name, (n, pages)) in enumerate(prepare.CONFIGS.items())}
        trials = {"release": 3, "compact": 3}
        labels = {"compact": pins["compact"]}
        compare.check_builds(trials, labels, pins)
        for field, value in (("base", "b"*40), ("pages_per_helper", 2), ("readers", 4),
                             ("name", "buffered"), ("sha256", pins["buffered"]["sha256"])):
            bad = dict(pins, compact={**pins["compact"], field: value})
            with self.subTest(field=field), self.assertRaises(ValueError):
                compare.check_builds(trials, labels, bad)


if __name__ == "__main__":
    unittest.main()
