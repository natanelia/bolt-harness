"""Exercise distribution checks without launching any packaged program."""
import contextlib
import io
import json
import shlex
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import check_package_examples as examples
import package
import test_package

TITLE = "NymCode-5.0.0-alpha.7-preview"


def source():
    files = {name: b"example" for name in examples.REQUIRED}
    files["Cargo.toml"] = b'[package]\nname="nymcode"\nversion="5.0.0-alpha.7"\n'
    files["Cargo.lock"] = b'[[package]]\nname="nymcode"\nversion="5.0.0-alpha.7"\n'
    files["build.rs"] = b'"Cargo.lock",\n"Cargo.toml",\n"build.rs",\n'
    fake = dict(bytes=1, sha256=package.sha(b"x"))
    files["BUILD.json"] = json.dumps(dict(
        schema="bolt.distribution/1", version="5.0.0-alpha.7", checkpoint=True,
        checker_source=package.source_fingerprint(files), executables=dict.fromkeys(examples.TARGETS, fake)
    )).encode()
    return files


class PackageExamples(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.folder = Path(root.name)

    def archive(self, files, target="source"):
        with contextlib.redirect_stdout(io.StringIO()):
            return package.make_archive(self.folder, TITLE + "-" + target, files, 1700000000,
                                        examples.suffix(target) == ".zip")

    def test_tour_shows_the_checked_program(self):
        page = Path(__file__).resolve().parents[1] / "docs/QUICKSTART.md"
        blocks = page.read_text(encoding="utf-8").split("```sh\n")[1:]
        commands = [shlex.split(block.partition("```")[0]) for block in blocks]
        self.assertIn(["./nymcode", *examples.RULE_AND_TOTAL], commands)

    def test_source_archive_never_runs_code(self):
        path = self.archive(source())
        digest = package.sha(path.read_bytes())
        with patch.object(examples, "smoke") as smoke:
            self.assertEqual(examples.check(path, digest), ["source"])
            with self.assertRaisesRegex(ValueError, "Linux"):
                examples.check(path, digest, run_linux=True)
            smoke.assert_not_called()

    def test_linux_run_needs_the_exact_digest_before_parsing(self):
        path = self.archive(source(), examples.LINUX)
        with (patch.object(examples, "inventory") as audit, patch.object(examples, "smoke") as smoke,
              patch.object(examples.sys, "platform", "linux"),
              patch.object(examples.platform, "machine", return_value="x86_64")):
            for digest in (None, "bad", "0"*64):
                with self.assertRaisesRegex(ValueError, "sha256|SHA-256"):
                    examples.check(path, digest, run_linux=True)
            audit.assert_not_called()
            smoke.assert_not_called()

    def test_sibling_mismatch_stops_before_running_the_selected_example(self):
        files = source()
        fake = bytes(test_package.LinuxLayout.image(False)) + package.source_fingerprint(files).encode()
        build = json.loads(files["BUILD.json"])
        build["executables"][examples.LINUX] = dict(bytes=len(fake), sha256=package.sha(fake))
        files["BUILD.json"] = json.dumps(build).encode()
        path = self.archive(dict(files, nymcode=fake), examples.LINUX)
        digest = package.sha(path.read_bytes())
        files[examples.SKILL] = b"a different example"
        self.archive(files)
        with (patch.object(examples, "smoke") as smoke, patch.object(examples.sys, "platform", "linux"),
              patch.object(examples.platform, "machine", return_value="x86_64"),
              patch.object(examples, "PACKAGES", (examples.LINUX, "source"))):
            self.assertEqual(examples.check(path, digest), [examples.LINUX])
            with self.assertRaisesRegex(ValueError, "Shared files differ"):
                examples.check(path, digest, run_linux=True, siblings=True)
            smoke.assert_not_called()

    def test_checkout_snapshot_includes_modes_and_empty_directories(self):
        example = self.folder / "file.py"
        example.write_bytes(b"constant")
        before = examples.snapshot(self.folder)
        example.chmod(0o500)
        self.assertNotEqual(before, examples.snapshot(self.folder))
        before = examples.snapshot(self.folder)
        (self.folder / "new").mkdir()
        self.assertNotEqual(before, examples.snapshot(self.folder))

    def test_missing_skill_or_platform_executable(self):
        files = source()
        del files[examples.SKILL]
        with self.assertRaisesRegex(ValueError, "SKILL.md"):
            examples.check(self.archive(files))
        with self.assertRaisesRegex(ValueError, "nymcode.exe"):
            examples.check(self.archive(source(), "windows-arm64"))

    def test_reject_changed_checker_and_broken_guide(self):
        files = source()
        files["Cargo.toml"] += b"\n"
        with self.assertRaisesRegex(ValueError, "identity"):
            examples.check(self.archive(files))
        files = source()
        files["docs/MCP_CLIENT.md"] = b"[broken](../missing.md)"
        with self.assertRaisesRegex(ValueError, "link"):
            examples.inventory(self.archive_in_memory(files), TITLE, "source")

    def archive_in_memory(self, files):
        with tempfile.TemporaryDirectory(dir=self.folder) as temp, contextlib.redirect_stdout(io.StringIO()):
            return package.make_archive(Path(temp), TITLE+"-source", files, 1700000000, True).read_bytes()

    def test_unsupported_forms_and_ambiguous_paths(self):
        for bad in ("source.tar.gz", "windows-arm64.tar.gz", "linux-guest.tar.gz", "linux-x86_64.zip"):
            with self.assertRaises(ValueError):
                examples.identify(self.folder / (TITLE + "-" + bad))
        for path in ("README.MD", "foo/../doc", "/absolute", "C:/root", "alias\\file", "bin/extra/nymcode"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "path"):
                examples.inventory(self.archive_in_memory({**source(), path: b"x"}), TITLE, "source")

    def test_archive_links_are_not_materialized(self):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w:gz") as archive:
            row = tarfile.TarInfo(TITLE + "-linux-x86_64/nymcode")
            row.type = tarfile.SYMTYPE
            row.linkname = "elsewhere"
            archive.addfile(row)
        with self.assertRaisesRegex(ValueError, "TAR entry"):
            examples.inventory(data.getvalue(), TITLE, examples.LINUX)
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            entry = zipfile.ZipInfo(TITLE + "-source/README.md")
            entry.external_attr = 0o120644 << 16
            archive.writestr(entry, b"elsewhere", compress_type=zipfile.ZIP_DEFLATED)
        with self.assertRaisesRegex(ValueError, "ZIP entry"):
            examples.inventory(data.getvalue(), TITLE, "source")


if __name__ == "__main__":
    unittest.main()
