"""Small offline fixtures for the portable marketing archive. No app binaries or downloads."""
import io
import json
from pathlib import Path
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

import package_site as web


VERSION = "5.0.0-alpha.14"
LABEL = '<span data-study>NymCode 5.0.0-alpha.7 · <code data-measure="revision">53bdf00</code></span>'.encode()
HOME = LABEL.replace(b"alpha.7", b"alpha.12").replace(b"53bdf00", b"b0ab6b8")
DOWNLOAD = b'<p class="overline" data-download>5.0.0-alpha.14</p>'
PREFIX = f"NymCode-{VERSION}-preview-"
SAMPLES = "evidence/alpha7/cli/pss.jsonl"
GUIDE = "docs/BENCH_READ_TASK.md"
CURRENT = "evidence/alpha8/cli/pss.jsonl"
RELEASE = "evidence/alpha9/cli/mcp.jsonl"
PROMPT = "evidence/alpha8/terminal/start.jsonl"
FILE = "evidence/alpha8/files/excerpts.jsonl"
LATEST = ("evidence/alpha9/terminal/start.jsonl", "evidence/alpha9/files/excerpts.jsonl",
          "evidence/alpha9/files/read-peak.jsonl")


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
                     "measurements.html": b'<a href="downloads/nymcode-measurements.zip"></a>'
                                          b'<a href="downloads/SHA256SUMS"></a>',
                     "assets/script.js": b"live", "measurement-data.js": b"data"}
        self.site["index.html"] += HOME + DOWNLOAD
        self.site["measurements.html"] += HOME
        self.site["checkout.html"] = HOME
        self.inputs = [self.root / SAMPLES, self.root / GUIDE]
        for path, contents in zip(self.inputs, (b"ok", b"guide")):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents)
        self.current = self.root / CURRENT
        self.current.parent.mkdir(parents=True)
        self.current.write_bytes(b"current")
        self.prompt = self.root / PROMPT
        self.prompt.parent.mkdir(parents=True)
        self.prompt.write_bytes(b"prompt")
        self.file = self.root / FILE
        self.file.parent.mkdir(parents=True)
        self.file.write_bytes(b"file")
        self.verify_current = self.enterContext(patch.object(web.site_cli, "verify",
                                                return_value=[self.current, self.prompt, self.file]))
        self.release = self.root / RELEASE
        self.release.parent.mkdir(parents=True)
        self.release.write_bytes(b"release")
        self.latest = [self.root / name for name in LATEST]
        for path in self.latest:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(path.name.encode())
        self.verify_release = self.enterContext(patch.object(web.site_release9, "verify",
                                               return_value=[self.release, *self.latest]))
        self.preview = self.root / "evidence/alpha12/cli/receipt.json"
        self.preview.parent.mkdir(parents=True)
        self.preview.write_bytes(b"preview")
        self.verify_preview = self.enterContext(patch.object(web.site_preview, "verify", return_value=[self.preview]))
        self.audit = self.enterContext(patch.object(web, "site_evidence", wraps=web.site_evidence))
        self.audit.inputs.return_value = ({"audit": True}, self.inputs)
        self.audit.verify_site.return_value = web.sha(self.site["measurement-data.js"])
        for name in self.names | {PREFIX + "all.zip", "extra.zip"}:
            (self.dist / name).write_bytes(name.encode())
        with zipfile.ZipFile(self.source, "w") as src:
            for name, body in self.site.items():
                src.writestr(self.source.stem + "/website/" + name, body)
            src.writestr(self.source.stem + "/" + SAMPLES, b"ok")
            src.writestr(self.source.stem + "/" + GUIDE, b"guide")
            src.writestr(self.source.stem + "/" + CURRENT, b"current")
            src.writestr(self.source.stem + "/" + RELEASE, b"release")
            src.writestr(self.source.stem + "/evidence/alpha12/cli/receipt.json", b"preview")
            for path in self.latest:
                src.writestr(self.source.stem + "/" + path.relative_to(self.root).as_posix(), path.name.encode())
            src.writestr(self.source.stem + "/" + PROMPT, b"prompt")
            src.writestr(self.source.stem + "/" + FILE, b"file")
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
        metadata = f'name="nymcode"\nversion="{VERSION}"\n'.encode()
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

    def test_mac_installer_belongs_to_this_release_and_portable_app(self):
        installer = self.root / f"NymCode-{VERSION}-macos-universal.pkg"
        installer.write_bytes(b"pkg")
        record = self.root / "evidence/alpha14/downloads/installer.json"
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps(dict(file=installer.name, version=VERSION, bytes=3,
                                         sha256=web.sha(b"pkg"), app_sha256=web.sha(b"app"))))
        portable = {PREFIX + "app-macos-universal.tar.gz": web.sha(b"app")}
        self.assertEqual(web.installer_pin(VERSION, installer, portable), web.sha(b"pkg"))
        with self.assertRaisesRegex(ValueError, "release"):
            web.installer_pin("5.0.0-alpha.12", installer, portable)
        with self.assertRaisesRegex(ValueError, "recorded app"):
            web.installer_pin(VERSION, installer, {next(iter(portable)): web.sha(b"old")})
        installer.write_bytes(b"truncated or stale package")
        with self.assertRaisesRegex(ValueError, "recorded app"):
            web.installer_pin(VERSION, installer, portable)

    def test_five_compact_apps_keep_the_source_and_guest_links(self):
        folder = self.root / "apps"
        folder.mkdir()
        compact = {}
        for target in web.TARGETS:
            ending = target + web.suffix(target)
            original, name = PREFIX + ending, PREFIX + "app-" + ending
            self.site["index.html"] = self.site["index.html"].replace(original.encode(), name.encode())
            data = b"compact " + target.encode()
            (folder / name).write_bytes(data)
            compact[name] = web.sha(data)
        self.snapshot.return_value = self.archive()
        with zipfile.ZipFile(self.source) as src:
            contents = {name: src.read(name) for name in src.namelist()}
        contents[self.source.stem + "/website/index.html"] = self.site["index.html"]
        with zipfile.ZipFile(self.source, "w") as src:
            for name, raw in contents.items():
                src.writestr(name, raw)
        sums = web.checksums(self.manifest)
        sums[self.source.name] = web.sha(self.source.read_bytes())
        self.manifest.write_text("".join(f"{v}  {k}\n" for k, v in sums.items()))
        full = SimpleNamespace(archives=sums.copy())
        with self.assertRaisesRegex(ValueError, "links"):
            self.build()
        with patch("package_apps.audited", return_value=full), patch("package_apps.check", return_value=compact):
            prefix = web.package(self.dist, self.data, self.out, folder)
            with zipfile.ZipFile(self.out) as bundle:
                links = prefix + "downloads/"
                self.assertEqual({name.removeprefix(links) for name in bundle.namelist() if name.startswith(links)},
                                 compact.keys() | {PREFIX+"source.zip", PREFIX+"linux-guest.tar.gz",
                                                   web.SUMS, web.MEASUREMENTS})
                for name, digest in compact.items():
                    self.assertEqual(web.sha(bundle.read(links + name)), digest)
            (folder / next(iter(compact))).write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "Wrong checksum"):
                web.package(self.dist, self.data, self.root / "damaged.zip", folder)
            full.archives[self.source.name] = "8" * 64
            with self.assertRaisesRegex(ValueError, "distribution changed"):
                web.package(self.dist, self.data, self.root / "stale.zip", folder)

    def test_portable_and_reproducible(self):
        preview = self.root / "website"
        preview.mkdir()
        (preview / "index.html").write_bytes(b"private draft")
        (preview / ".env").write_bytes(b"untracked")
        prefix = self.build()
        self.assertEqual(prefix, f"NymCode-{VERSION}-website/")
        self.audit.verify_site.assert_called_once_with({"audit": True})
        self.verify_current.assert_called_once_with(self.site)
        self.verify_release.assert_called_once_with(self.site)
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
        for changed in (HOME, links + b"<a href='downloads/extra.zip'></a>"):
            self.site["measurements.html"] = changed
            self.snapshot.return_value = self.archive()
            with self.assertRaisesRegex(ValueError, "download links"):
                self.build()
        self.assertFalse(self.out.exists())

    def test_requires_same_preview_capture_in_download(self):
        self.preview.write_bytes(b"different")
        with self.assertRaisesRegex(ValueError, "Current study report"):
            self.build()

    def test_specific_download_and_historical_study_pair(self):
        self.assertEqual(web.site_evidence.study_scope(VERSION, self.site), "evidence/alpha7/")
        for other in ("5.0.0-alpha.15", "5.0.0-alpha.13", "5.0.0-alpha.12", "5.0.0-alpha.10", "5.0.0-alpha.9", "5.0.0-alpha.8", "5.0.0-alpha.7", "5.0.0"):
            with self.assertRaisesRegex(ValueError, "measured versions"):
                web.site_evidence.study_scope(other, self.site)
        for name in ("index.html", "checkout.html", "measurements.html"):
            body = self.site[name]
            label, other = HOME, LABEL
            for changed in (body.replace(label, b""), body + label, body.replace(label, other),
                            body.replace(label, HOME.replace(b"5.0.0-alpha.12", b"5.0.0-alpha.9")),
                            body.replace(label, HOME.replace(b"alpha.12", b"alpha.8")),
                            body.replace(label, label.replace(b"revision", b"outdated"))):
                with self.subTest(page=name), self.assertRaisesRegex(ValueError, "study label"):
                    web.site_evidence.study_scope(VERSION, {**self.site, name:changed})
        self.site["index.html"] = self.site["index.html"].replace(DOWNLOAD, b"")
        self.snapshot.return_value = self.archive()
        with self.assertRaisesRegex(ValueError, "download version"):
            self.build()
        self.assertFalse(self.out.exists())

    def test_reject_stale_private_and_mixed_data(self):
        for name in (SAMPLES, "private.txt", "evidence/alpha7/../other", "evidence/alpha8/file", "evidence/alpha6/file"):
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

    def test_release_mcp_must_match_source(self):
        self.release.write_bytes(b"different")
        with self.assertRaisesRegex(ValueError, "Current study report"):
            self.build()
        self.assertFalse(self.out.exists())

    def test_current_offline_records_must_match_source(self):
        self.current.write_bytes(b"different")
        with self.assertRaisesRegex(ValueError, "Current study report"):
            self.build()
        self.assertFalse(self.out.exists())

    def test_disallow_a_different_prompt_run_in_the_source_package(self):
        self.prompt.write_bytes(b"unexpected substitutions")
        with self.assertRaisesRegex(ValueError, "Current study report"):
            self.build()
        self.assertFalse(self.out.exists())

    def test_disallow_a_different_file_trial_in_the_source_package(self):
        self.file.write_bytes(b"substitution")
        with self.assertRaisesRegex(ValueError, "Current study report"):
            self.build()
        self.assertFalse(self.out.exists())

    def test_release_tool_data_must_match_source(self):
        for path in self.latest:
            path.write_bytes(b"changed")
            with self.subTest(name=path.name), self.assertRaisesRegex(ValueError, "Current study report"):
                self.build()
            path.write_bytes(path.name.encode())
            self.assertFalse(self.out.exists())

    def test_reject_stale_committed_landing(self):
        self.verify_release.side_effect = ValueError("Stale first-prompt metrics")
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
