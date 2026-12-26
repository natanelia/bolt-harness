"""Offline release checks using committed manifests, without executing packaged code."""
import json
from pathlib import Path
import tempfile
import unittest

import check_alpha6
from package import ROOT, package_version, platform_dir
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


class ArchivedLab(unittest.TestCase):
    def test_extracted_preview_checks_the_correct_executable(self):
        source, _ = check_alpha6.historical_inputs()
        version = package_version(source)
        later = "5.0.0-alpha.7"
        checker_source, checker = "1"*64, "2"*64
        host = json.loads((check_alpha6.PLATFORMS/"native-linux.json").read_bytes())
        meta = dict(version=version, checker_source=checker_source, checker=checker,
                    checkpoint=True, executables={"linux-x86_64": {"sha256": host["binary_sha256"]}})
        with tempfile.TemporaryDirectory() as tmp:
            def check():
                check_alpha6.check_package(Path(tmp), host, checker_source, checker)

            for key in ("Cargo.toml", "Cargo.lock"):
                (Path(tmp)/key).write_bytes(source[key])
            manifest = Path(tmp)/"BUILD.json"
            manifest.write_text(json.dumps(meta))
            check()
            for bad in ({"checker": "0"*64}, {"checker_source": "0"*64}, {"checkpoint": False},
                        {"executables": {"linux-x86_64": {"sha256": "0"*64}}}):
                manifest.write_text(json.dumps(dict(meta, **bad)))
                with self.assertRaisesRegex(ValueError, "packaged checker"):
                    check()
            manifest.write_text(json.dumps(dict(meta, version=later, checker="0"*64)))
            with self.assertRaisesRegex(ValueError, "Version mismatch"):
                check()
            for key in ("Cargo.toml", "Cargo.lock"):
                (Path(tmp)/key).write_bytes(source[key].replace(version.encode(), later.encode()))
                if key == "Cargo.toml":
                    with self.assertRaisesRegex(ValueError, "lockfile"):
                        check()
            check()


if __name__ == "__main__":
    unittest.main()
