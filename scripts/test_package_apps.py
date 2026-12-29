"""Exercise the compact Linux, macOS and Windows archive path using inert data."""
from contextlib import redirect_stdout
import hashlib
import io
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import check_app_install as clean
import package_apps as app
from package_apps import sha

EPOCH = 1_700_000_000


class SmallDownloads(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.apps = self.root / "new"
        self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("App audit ran a program")))
        paths = set(app.KEEP) | app.packages.EXAMPLES | app.GUEST_FIXTURE | {
            "integrations/local/peer.py", "examples/addons/vouchers.json",
            "licenses/rust/licenses/LICENSE", "src/main.rs", "scripts/smoke.sh", "benchmark/raw.csv"}
        self.shared = {name: ("public " + name).encode() for name in paths}
        self.shared[app.START] = (Path(__file__).resolve().parents[1]/app.START).read_bytes()
        self.binaries = {t: t.encode() for t in app.packages.TARGETS}
        all_files = dict(self.shared)
        for t, data in self.binaries.items():
            all_files[f"bin/{t}/{app.program(t)}"] = data
        self.all_archive = app.package.make_archive(self.root, app.release.TITLE + "-all", all_files, EPOCH, True)
        self.bundle = SimpleNamespace(
            common={k: sha(v) for k, v in self.shared.items()},
            archives={self.all_archive.name: sha(self.all_archive.read_bytes())},
            meta={"version": app.release.VERSION, "executables": {k: {"sha256": sha(v), "bytes": len(v)} for k, v in self.binaries.items()}})

    def test_five_portable_packages_reproducible_exact_contents(self):
        app.make(self.apps, self.root, self.bundle)
        actual = app.check(self.apps, self.bundle)
        other = self.root / "second"
        app.make(other, self.root, self.bundle)
        self.assertEqual(app.check(other, self.bundle), actual)
        self.assertEqual(len(actual), 5)
        for t, value in self.binaries.items():
            path = self.apps / app.archive_name(t)
            self.assertEqual(actual[path.name], hashlib.sha256(path.read_bytes()).hexdigest())
            contents = app.inspect(path.read_bytes(), t, self.bundle, include=True)
            self.assertEqual(contents[app.program(t)], value)
            self.assertEqual(contents["START.md"], self.shared[app.START])
            self.assertFalse({"src/main.rs", "benchmark/raw.csv", "scripts/smoke.sh", app.START} & contents.keys())
            for name in ("integrations/local/peer.py", "scripts/check_install.py", "THIRD_PARTY_NOTICES.txt",
                         "tests/fixtures/lanes/graph.py", "BUILD.json"):
                self.assertEqual(contents[name], self.shared[name])
        with self.assertRaises(FileExistsError):
            app.make(self.apps, self.root, self.bundle)

    def test_clean_install_blocks_unrelated_archive_or_unbound_result(self):
        self.bundle.meta["checker"] = "c" * 64
        app.make(self.apps, self.root, self.bundle)
        path = self.apps / app.archive_name(clean.TARGET)
        digest = sha(path.read_bytes())
        data = self.binaries[clean.TARGET]

        def pretend(folder):
            self.assertEqual((folder / "nymcode").read_bytes(), data)
            self.assertEqual((folder / "nymcode").stat().st_mode & 0o777, 0o755)
            self.assertFalse((folder / "src").exists())
            return dict(installation=dict(host=dict(binary_sha256=sha(data)), checker="c" * 64,
                                          build_sha256=self.bundle.common["BUILD.json"]))

        with patch.object(app, "audited", return_value=self.bundle) as checked:
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                clean.probe(path, "0" * 64, self.root)
            checked.assert_not_called()
            other = self.apps / app.archive_name("linux-arm64")
            with self.assertRaisesRegex(ValueError, "Linux x86"):
                clean.probe(other, sha(other.read_bytes()), self.root)
            with patch.object(clean, "isolated", side_effect=pretend) as probe:
                status = clean.probe(path, digest, self.root)
                self.assertEqual(status["sha256"], digest)
                self.assertFalse(probe.call_args.args[0].exists())
                self.bundle.meta["checker"] = "a" * 64
                with self.assertRaisesRegex(ValueError, "Installed results"):
                    clean.probe(path, digest, self.root)
                self.assertFalse(probe.call_args.args[0].exists())
                self.bundle.common["scripts/check_install.py"] = "0" * 64
                with self.assertRaisesRegex(ValueError, "App member"):
                    clean.probe(path, digest, self.root)
                self.assertEqual(probe.call_count, 2)

    def test_guest_setup_includes_the_probe_inputs(self):
        for name in app.GUEST_FIXTURE:
            with self.assertRaisesRegex(ValueError, "Missing app"):
                app.select(self.shared.keys() - {name})

    def test_version_bound_to_full_bundle(self):
        app.make(self.apps, self.root, self.bundle)
        target = clean.TARGET
        raw = (self.apps / app.archive_name(target)).read_bytes()
        self.bundle.meta["version"] = "5.0.0-alpha.10"
        with self.assertRaisesRegex(ValueError, "member"):
            app.inspect(raw, target, self.bundle)
        with self.assertRaisesRegex(ValueError, "matching release"):
            app.make(self.root / "wrong", self.root, self.bundle)
        with self.assertRaisesRegex(ValueError, "Invalid package version"):
            app.archive_name(target, "../archive")

    def test_no_partial_or_unaudited_input(self):
        with self.assertRaisesRegex(ValueError, "Missing app"):
            app.select({k: v for k, v in self.shared.items() if k != "scripts/check_host.py"})
        self.all_archive.write_bytes(b"unknown")
        with self.assertRaisesRegex(ValueError, "Combined package changed"):
            app.make(self.apps, self.root, self.bundle)
        self.assertFalse(self.apps.exists())

    def test_mixed_directory_and_bad_hash(self):
        app.make(self.apps, self.root, self.bundle)
        old = self.apps / "expired"
        old.write_bytes(b"old")
        with self.assertRaisesRegex(ValueError, "Unexpected or missing"):
            app.check(self.apps, self.bundle)
        old.unlink()
        item = self.apps / app.archive_name("linux-x86_64")
        item.write_bytes(item.read_bytes() + b"changed")
        with self.assertRaisesRegex(ValueError, "Wrong app checksum"):
            app.check(self.apps, self.bundle)

    def test_wrong_app_rejected_even_after_repack(self):
        for t in ("linux-x86_64", "windows-arm64", "macos-universal"):
            for change in ("program", "without_license", "installer", "extra"):
                with self.subTest(t=t, change=change), tempfile.TemporaryDirectory() as tmp:
                    fields = {k: self.shared[v] for k, v in app.select(self.bundle.common).items()}
                    fields[app.program(t)] = self.binaries[t]
                    if change == "program":
                        fields[app.program(t)] = b"different file"
                    elif change == "without_license":
                        del fields["licenses/rust/licenses/LICENSE"]
                    elif change == "installer":
                        fields["scripts/check_install.py"] = b"wrong script"
                    else:
                        fields["unexpected.py"] = b"more"
                    path = app.package.make_archive(Path(tmp), app.TITLE + "-" + t, fields, EPOCH,
                                                    t.startswith("windows"))
                    with self.assertRaises(ValueError):
                        app.inspect(path.read_bytes(), t, self.bundle)


if __name__ == "__main__":
    unittest.main()
