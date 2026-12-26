"""Offline release checks using committed manifests, without executing packaged code."""
import io
import json
from pathlib import Path
import re
import tempfile
import unittest
import zipfile

import check_alpha6
from package import ROOT, check_fingerprint, package_version, platform_dir
from package_ir import CORE_MANIFEST, check_records
from verify_release import check_source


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


class SourceReadback(unittest.TestCase):
    @staticmethod
    def seal(source):
        image, = re.findall(rb'const CHECKPOINT_IMAGE: &str =\s*"([^"]+)";', source["src/guest.rs"])
        identity, checker = check_fingerprint(source, image.decode(), True)
        build = dict(schema="bolt.distribution/1", version=package_version(source), checkpoint=True,
                     source_revision="1"*40, build_revision="2"*40, guest_image=image.decode(),
                     checker=checker, checker_source=identity)
        binaries = {"linux-x86_64": image + identity.encode(), "windows-arm64": identity.encode()}
        return build, binaries

    def test_old_example_files_stay_outside_the_historical_checker(self):
        source, _ = check_alpha6.historical_inputs()
        build, binaries = self.seal(source)
        with zipfile.ZipFile(io.BytesIO(), "w") as cli:
            for k, v in source.items():
                cli.writestr("bolt/" + k, v)
            cli.writestr("bolt/tests/fixtures/lanes/graph.py", b"example")
            check_source(cli, "bolt/", build, binaries)
            cli.writestr("bolt/src/new.rs", b"")
            with self.assertRaisesRegex(ValueError, "omits or reorders"):
                check_source(cli, "bolt/", build, binaries)

    def test_rederive_version_guest_checker_and_every_controller(self):
        image = b"sha256:" + b"1"*64
        source = {
            "Cargo.toml": b'[package]\nname="bolt-harness"\nversion="5.0.0-alpha.7"\n',
            "Cargo.lock": b'[[package]]\nname="bolt-harness"\nversion="5.0.0-alpha.7"\n',
            "src/contract.rs": b'const POLICY: &str = "fixture";',
            "src/guest.rs": b'const CHECKPOINT_IMAGE: &str = "' + image + b'";',
            CORE_MANIFEST: b"[package]\n",
            "tests/fixtures/lanes/graph.py": b"reviewed",
        }
        source["build.rs"] = "".join(f'    "{k}",\n' for k in sorted([*source, "build.rs"])).encode()
        build, binaries = self.seal(source)
        with zipfile.ZipFile(io.BytesIO(), "w") as cli:
            for k, v in source.items():
                cli.writestr("bolt/" + k, v)
            check_source(cli, "bolt/", build, binaries)
            check_source(cli, "bolt/", {k: v for k, v in build.items() if k != "guest_image"}, binaries)
            for key, value in [("schema", "other"), ("version", "5.0.0-alpha.6"), ("source_revision", ""),
                               ("guest_image", "other"), ("checker", "0"*64), ("checker_source", "0"*64)]:
                with self.subTest(key=key), self.assertRaises(ValueError):
                    check_source(cli, "bolt/", dict(build, **{key: value}), binaries)
            for label in binaries:
                with self.subTest(label=label), self.assertRaises(ValueError):
                    check_source(cli, "bolt/", build, {**binaries, label: b"stale executable"})
            stale, stale_bins = self.seal({**source, "tests/fixtures/lanes/graph.py": b"changed"})
            with self.assertRaisesRegex(ValueError, "source identity"):
                check_source(cli, "bolt/", stale, stale_bins)


if __name__ == "__main__":
    unittest.main()
