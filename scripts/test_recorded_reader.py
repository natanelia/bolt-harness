"""A pinned recording is independent of live code and cannot delegate reader choice."""
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest

import archived10
import archived11
import archived12
import check_pricing11
import check_pricing12
import check_release11
import check_release12
import recorded_reader
from recorded_drivers import PROFILES


class Reader(unittest.TestCase):
    def test_exact_path_and_reviewed_bytes_required(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        path, other = root / "fixture.py", root / "other.py"
        pin, live = [sha256(s).hexdigest() for s in (b"old", b"reviewed")]
        versions = {path.name: (pin, live)}
        for p in (path, other):
            p.write_bytes(b"reviewed")
        self.assertEqual(recorded_reader.verified(path, versions, "demo", root=root), pin)
        self.assertEqual(recorded_reader.verified(other, versions, "demo", root=root), live)
        path.write_bytes(b"old")
        with self.assertRaisesRegex(ValueError, "Unreviewed"):
            recorded_reader.verified(path, versions, "demo", root=root)
        path.unlink()
        with self.assertRaisesRegex(ValueError, "Missing"):
            recorded_reader.verified(path, versions, "demo", root=root)
        try:
            path.symlink_to(other)
        except OSError:
            return
        with self.assertRaisesRegex(ValueError, "linked"):
            recorded_reader.verified(path, versions, "demo", root=root)

    def test_all_recorded_inputs_match_reviewed_readers(self):
        for archive in (archived10, archived11, archived12):
            for path, (recorded, live) in archive.RECORDS.items():
                with self.subTest(path=path, archive=archive.__name__):
                    self.assertNotEqual(live, recorded)
                    self.assertEqual(archive.recorder(recorded_reader.ROOT / path), recorded)

    def test_no_capture_uses_an_earlier_recorder(self):
        def summary(archived):
            driver = check_pricing11.driver(archived=archived)
            return driver.reference(check_release11.LAB / check_pricing11.REPAIR, check_release11.EXECUTABLE)[0]
        before, current = summary(True), summary(False)
        for name, key in (("check_addon_repair", "producer"), ("check_pricing11", "wrapper")):
            recorded, reviewed = archived11.RECORDS[f"scripts/{name}.py"]
            self.assertEqual(before.pop(key), recorded)
            self.assertEqual(current.pop(key), reviewed)
        self.assertEqual((before.pop("handbook"), current.pop("handbook")), PROFILES["handbook.py"])
        self.assertEqual(before, current)

    def test_new_checkout_capture_keeps_live_identities(self):
        def summary(archived):
            driver = check_pricing12.driver(archived=archived)
            return driver.reference(check_release12.LAB / check_pricing12.REPAIR, check_release12.EXECUTABLE)[0]
        before, current = summary(True), summary(False)
        for name, key in (("check_addon_repair", "producer"), ("check_pricing11", "wrapper"),
                          ("check_pricing12", "recorder")):
            recorded, reviewed = archived12.RECORDS[f"scripts/{name}.py"]
            self.assertEqual(before.pop(key), recorded)
            self.assertEqual(current.pop(key), reviewed)
        self.assertEqual((before.pop("handbook"), current.pop("handbook")), PROFILES["handbook.py"])
        self.assertEqual(before, current)


if __name__ == "__main__":
    unittest.main()
