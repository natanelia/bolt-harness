"""Offline release checks using committed manifests, without executing packaged code."""
import json
import unittest

from package import ROOT, platform_dir
from package_ir import CORE_MANIFEST, check_records


class PairedRecords(unittest.TestCase):
    def setUp(self):
        self.directory = platform_dir("5.0.0-alpha.6", True)
        self.header, *self.rows = map(json.loads, (ROOT/self.directory/"builds.jsonl").read_bytes().splitlines())
        self.source = {path.relative_to(ROOT).as_posix(): path.read_bytes()
                       for path in (ROOT/"evidence/alpha6/ir").glob("*.json")}

    def test_archived_six_platforms_retain_their_own_evidence(self):
        check_records(self.source, self.directory, self.header, self.rows)
        with self.assertRaisesRegex(ValueError, "Missing committed"):
            check_records(self.source, platform_dir("5.0.0-alpha.7", True), self.header, self.rows)
        with self.assertRaisesRegex(ValueError, "one module per Bolt crate"):
            check_records({**self.source, CORE_MANIFEST: b""}, self.directory, self.header, self.rows)

    def test_mixed_targets_and_wrong_records_are_rejected_before_packaging(self):
        def check(rows, source=self.source):
            with self.assertRaises(ValueError):
                check_records(source, self.directory, self.header, rows)

        check(self.rows[:-1])
        check(self.rows[::-1])
        check([*self.rows[:-1], self.rows[0]])
        for i, row in enumerate(self.rows):
            with self.subTest(label=row["label"]):
                path = f'evidence/alpha6/ir/{row["label"]}.json'
                check(self.rows, {k: v for k, v in self.source.items() if k != path})
                check(self.rows, {**self.source, path: self.source[path] + b" "})
                check([*self.rows[:i], {k: v for k, v in row.items() if k != "llvm_ir"}, *self.rows[i+1:]])
                check([*self.rows[:i], dict(row, sha256="0"*64), *self.rows[i+1:]])


if __name__ == "__main__":
    unittest.main()
