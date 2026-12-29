"""Exercise exact download names without starting the site or loading app bytes."""
import unittest
from build import FORMATS, downloads, parts, sha
from io import BytesIO
from unittest.mock import patch


def rows(version, compact):
    root = f"Bolt-5.0.0-alpha.{version}-preview-"
    names = [root + ("app-" if compact and i < 5 else "") + fmt for i, fmt in enumerate(FORMATS)]
    if version >= 13:
        names.append(f"Bolt-5.0.0-alpha.{version}-macos-universal.pkg")
    return root, "".join("0"*64 + "  " + n + "\n" for n in names + ["bolt-measurements.zip"]).encode()


class Releases(unittest.TestCase):
    def test_source_and_guest_have_no_app_marker(self):
        for version, new in ((8, False), (9, False), (10, True), (11, True), (12, True), (13, True), (14, True)):
            title, content = rows(version, new)
            checks = downloads(content, title)
            self.assertIn(title + "source.zip", checks)
            self.assertIn(title + "linux-guest.tar.gz", checks)
            self.assertEqual(len(checks), 8 + (version >= 13))
            with self.assertRaises(ValueError):
                downloads(rows(version, not new)[1], title)

    def test_current_release_requires_its_own_installer(self):
        title, content = rows(13, True)
        for changed in (b"".join(row for row in content.splitlines(True) if b".pkg" not in row),
                        content.replace(b"alpha.13-macos-universal.pkg", b"alpha.12-macos-universal.pkg")):
            with self.assertRaisesRegex(ValueError, "missing download"):
                downloads(changed, title)
            with self.assertRaises(ValueError):
                downloads(content.replace(b"linux-guest", b"app-linux-guest"), title)

    def test_mixed_or_duplicate_entries(self):
        title, content = rows(12, True)
        for edited in (content.replace(b"app-linux", b"linux", 1), content + content,
                       content.replace(b"alpha.12", b"alpha.11", 1)):
            with self.assertRaises(ValueError):
                downloads(edited, title)


class Screenshots(unittest.TestCase):
    def test_capture_is_scoped_to_release_and_form(self):
        import json
        from build import capture
        version = 'Bolt-5.0.0-alpha.12'
        record = dict(schema='bolt.chat-capture/1', version=version[5:], provider="scripted local peer",
                      columns=52, inference=False,
                      images={name: {"sha256": str(digit) * 64} for digit, name in
                              enumerate(("answer", "patch", "draft", "welcome"))})
        data = json.dumps(record).encode()
        path = "assets/terminal/phone/capture.json"
        screenshots = capture(path, data, version)
        self.assertEqual(screenshots["assets/terminal/phone/draft.svg"], "2" * 64)
        self.assertEqual(len(screenshots), 4)
        for name in ("capture.json", path.replace("phone", "desktop"), path.replace("capture", "data")):
            with self.assertRaises(ValueError):
                capture(name, data, version)
        for changes in ({"version": "5.0.0-alpha.9"}, {"images": {}}, {"inference": True}):
            with self.assertRaises(ValueError):
                capture(path, json.dumps(record | changes).encode(), version)

    def test_responsive_picture_needs_a_phone_asset(self):
        from build import References, links
        pages = {"index.html": References(b'<source srcset="assets/phone.svg"><img src="assets/normal.svg">')}
        with self.assertRaises(ValueError):
            links(pages, {"assets/normal.svg"})
        self.assertEqual(links(pages, {"assets/normal.svg", "assets/phone.svg"}), 2)


class SplitSource(unittest.TestCase):
    @patch("build.PART", 3)
    def test_source_archive_parts_and_digest(self):
        data = b"zip-test"
        files = dict(parts(BytesIO(data), "source.zip", len(data), sha(data), "source"))
        self.assertEqual(b"".join(files[f"downloads/source-{i:02}.bin"] for i in range(1, 4)), data)
        self.assertIn(b"source-meta.js", files["source.html"])
        self.assertNotIn(b"Linux guest", files["source.html"])
        self.assertIn(sha(data).encode(), files["source-meta.js"])
        with self.assertRaisesRegex(ValueError, "differs"):
            list(parts(BytesIO(data), "source.zip", len(data), sha(b"other"), "source"))


if __name__ == "__main__":
    unittest.main()
