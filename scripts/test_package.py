"""Release records must match the exact version, platform, binary and protocol."""
import json
import unittest

from package import ROOT, check_smoke, platform_dir, sha


class ReleaseRecords(unittest.TestCase):
    def test_preview_paths(self):
        self.assertEqual(platform_dir("5.0.0-alpha.7", True), "evidence/alpha7/platforms/")
        self.assertEqual(platform_dir("5.0.0-alpha.17", True), "evidence/alpha17/platforms/")
        self.assertEqual(platform_dir("5.0.0", False), "evidence/platforms/")
        for version in ["alpha.7", "5.0.0-alpha.07", "5.0.0-alpha.7/x", "6.0.0-alpha.7"]:
            with self.subTest(version=version), self.assertRaises(ValueError):
                platform_dir(version, True)

    def test_existing_report_provenance(self):
        # Preserve the readback path for the archived release.
        version = "5.0.0-alpha.6"
        directory = platform_dir(version, True)
        _, *rows = map(json.loads, (ROOT/directory/"builds.jsonl").read_bytes().splitlines())
        for row in rows:
            label = row["label"]
            if label.startswith("macos"):
                continue
            path = directory + label + ".txt"
            source = {path: (ROOT/path).read_bytes()}
            check_smoke(source, version, True, label, row["sha256"])
            with self.assertRaises(ValueError):
                check_smoke(source, "5.0.0-alpha.7", True, label, row["sha256"])

    def test_driver_profile_and_behavior_must_match(self):
        version = "5.0.0-alpha.7"
        label = "linux-x86_64"
        path = platform_dir(version, True) + label + ".txt"
        binary = "a" * 64
        script = (ROOT/"scripts/smoke.sh").read_bytes()
        rows = [
            f"Profile  {label}  native", f"Executable SHA-256  {binary}",
            "Smoke SHA-256  " + sha(script), "bh " + version,
            "ChatGPT sign-in help and noninteractive denial passed",
            "Private continuation under fresh grants and checks passed",
            "Grouped 128 KiB read and two citations passed",
            "Four independent literal searches passed",
            "Focused first decision and two checks passed",
            "Grouped search and exact private repair passed",
            "Independent recheck of retained revision passed",
            "Guarded export and inverse readback passed",
            "Preselected searches and identical private patch passed",
            "Filtered name listing and ordered line ranges passed",
            "Private deletion and independent patch replay passed",
            "BOLT-PORTABLE-PASS",
        ]

        def check(lines, actual_script=script):
            source = {"scripts/smoke.sh": actual_script, path: "\n".join(lines).encode()}
            check_smoke(source, version, True, label, binary)

        check(rows)
        for i in range(len(rows)):
            with self.subTest(missing=i), self.assertRaises(ValueError):
                check(rows[:i] + rows[i+1:])
        with self.assertRaises(ValueError):
            check(rows, script + b" ")
        with self.assertRaises(ValueError):
            check(rows + [rows[-1]])
        with self.assertRaises(ValueError):
            check([rows[0].replace("native", "compatibility only")] + rows[1:])


if __name__ == "__main__":
    unittest.main()
