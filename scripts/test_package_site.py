"""Small offline fixtures for the portable marketing archive. No app binaries or downloads."""
import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import package_site as web


VERSION = "5.0.0-alpha.7"
PREFIX = f"Bolt-{VERSION}-preview-"
SAMPLES = "evidence/alpha7/cli/pss.jsonl"
GUIDE = "docs/BENCH_READ_TASK.md"


class SitePackage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dist = self.root / "release"
        self.dist.mkdir()
        self.out = self.root / "site.zip"
        self.data = self.root / "raw.zip"
        self.source = self.dist / (PREFIX + "source.zip")
        self.names = {PREFIX + n for n in ("linux-arm64.tar.gz", "linux-x86_64.tar.gz",
                      "windows-x86_64.zip", "windows-arm64.zip", "macos-universal.tar.gz",
                      "source.zip", "linux-guest.tar.gz")}
        self.site = {"index.html": "".join(f'<a href="downloads/{n}"></a>' for n in sorted(self.names)).encode(),
                     "measurements.html": b'<a href="downloads/bolt-measurements.zip"></a>'
                                          b'<a href="downloads/SHA256SUMS"></a>',
                     "assets/script.js": b"live", "measurement-data.js": b"data"}
        self.inputs = [self.root / SAMPLES, self.root / GUIDE]
        for path, contents in zip(self.inputs, (b"ok", b"guide")):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents)
        self.audit = self.enterContext(patch.object(web, "site_evidence", spec=["inputs", "verify_site", "landing"]))
        self.audit.inputs.return_value = ({"audit": True}, self.inputs)
        self.audit.verify_site.return_value = web.sha(self.site["measurement-data.js"])
        self.audit.landing.side_effect = lambda results, home: home
        for name in self.names | {PREFIX + "all.zip", "extra.zip"}:
            (self.dist / name).write_bytes(name.encode())
        with zipfile.ZipFile(self.source, "w") as src:
            for name, body in self.site.items():
                src.writestr(self.source.stem + "/website/" + name, body)
            src.writestr(self.source.stem + "/" + SAMPLES, b"ok")
            src.writestr(self.source.stem + "/" + GUIDE, b"guide")
            src.writestr(self.source.stem + "/docs/EXTRA.md", b"extra")
        self.measure()
        self.manifest = self.dist / web.SUMS
        self.manifest.write_text("".join(f"{web.sha(p.read_bytes())}  {p.name}\n" for p in self.dist.iterdir()))
        self.enterContext(patch.object(web, "ROOT", self.root))
        self.snapshot = self.enterContext(patch.object(web.subprocess, "check_output"))
        self.snapshot.return_value = self.archive()

    def measure(self, name=SAMPLES, body=b"ok"):
        with zipfile.ZipFile(self.data, "w") as raw:
            raw.writestr(name, body)
            raw.writestr(GUIDE, b"guide")

    def archive(self):
        buf = io.BytesIO()
        metadata = f'name="bolt-harness"\nversion="{VERSION}"\n'.encode()
        files = {"Cargo.toml": b"[package]\n" + metadata, "Cargo.lock": b"[[package]]\n" + metadata,
                 "website/.gitignore": b"/downloads/", "website/downloads/old": b"old"}
        with tarfile.open(fileobj=buf, mode="w") as tar:
            for name, body in {**files, **{"website/" + n: d for n, d in self.site.items()}}.items():
                info = tarfile.TarInfo(name)
                info.size = len(body)
                tar.addfile(info, io.BytesIO(body))
        return buf.getvalue()

    def build(self):
        return web.package(self.dist, self.data, self.out)

    def test_portable_and_reproducible(self):
        preview = self.root / "website"
        preview.mkdir()
        (preview / "index.html").write_bytes(b"private draft")
        (preview / ".env").write_bytes(b"untracked")
        prefix = self.build()
        self.assertEqual(prefix, f"Bolt-{VERSION}-website/")
        self.audit.verify_site.assert_called_once_with({"audit": True})
        self.assertIn("HEAD", self.snapshot.call_args.args[0])
        downloads = {n: (self.dist / n).read_bytes() for n in self.names}
        downloads[web.MEASUREMENTS] = self.data.read_bytes()
        downloads[web.SUMS] = "".join(f"{web.sha(b)}  {n}\n" for n, b in sorted(downloads.items())).encode()
        with zipfile.ZipFile(self.out) as z:
            files = {name.removeprefix(prefix): z.read(name) for name in z.namelist()}
            self.assertEqual(files, {**self.site, **{"downloads/" + n: b for n, b in downloads.items()}})
            self.assertTrue(all(m.compress_type == zipfile.ZIP_STORED for m in z.infolist()))
        self.assertEqual((preview / "index.html").read_bytes(), b"private draft")
        with self.assertRaises(ValueError):
            self.build()
        second = self.root / "second.zip"
        web.package(self.dist, self.data, second)
        self.assertEqual(self.out.read_bytes(), second.read_bytes())
        with self.assertRaises(ValueError):
            web.package(self.dist, self.data, preview / "new.zip")

    def test_no_partial_output_or_unchecked_download(self):
        path = self.dist / (PREFIX + "windows-arm64.zip")
        path.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Wrong checksum"):
            self.build()
        self.assertFalse(self.out.exists())
        self.manifest.write_bytes(self.manifest.read_bytes() * 2)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.build()

    def test_stale_or_extra_links(self):
        links = self.site["measurements.html"]
        for changed in (b"", links + b"<a href='downloads/extra.zip'></a>"):
            self.site["measurements.html"] = changed
            self.snapshot.return_value = self.archive()
            with self.assertRaisesRegex(ValueError, "download links"):
                self.build()
        self.assertFalse(self.out.exists())

    def test_reject_stale_private_and_mixed_data(self):
        for name in (SAMPLES, "private.txt", "evidence/alpha7/../other", "evidence/alpha6/file"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.measure(name, b"changed")
                self.build()
        self.measure()
        self.site["assets/script.js"] = b"changed"
        self.snapshot.return_value = self.archive()
        with self.assertRaisesRegex(ValueError, "differs from release"):
            self.build()
        self.assertFalse(self.out.exists())

    def test_reject_incomplete_or_extra_release_evidence(self):
        with zipfile.ZipFile(self.data, "w") as raw:
            raw.writestr(SAMPLES, b"ok")
        with self.assertRaisesRegex(ValueError, "audited file set"):
            self.build()
        self.measure()
        with zipfile.ZipFile(self.data, "a") as raw:
            raw.writestr("docs/EXTRA.md", b"extra")
        with self.assertRaisesRegex(ValueError, "audited file set"):
            self.build()
        self.assertFalse(self.out.exists())

    def test_reject_drift_from_audited_files_and_chart(self):
        self.inputs[0].write_bytes(b"working copy changed")
        with self.assertRaisesRegex(ValueError, "audited input"):
            self.build()
        self.audit.verify_site.return_value = web.sha(b"new chart")
        with self.assertRaisesRegex(ValueError, "Committed charts"):
            self.build()
        self.assertFalse(self.out.exists())

    def test_reject_stale_committed_landing(self):
        self.audit.landing.side_effect = lambda results, home: home + "changed"
        with self.assertRaisesRegex(ValueError, "first-prompt"):
            self.build()
        self.assertFalse(self.out.exists())

    def test_readback_rejects_wrong_name_and_digest(self):
        with zipfile.ZipFile(self.out, "w") as z:
            z.writestr(web.member("site/index.html"), b"content")
        for expected in ({"site/index.html": web.sha(b"other")}, {"other": web.sha(b"content")}):
            with self.assertRaises(ValueError):
                web.verify(self.out, expected)


if __name__ == "__main__":
    unittest.main()
