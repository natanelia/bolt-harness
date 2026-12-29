"""Release records must match the exact version, platform, binary and protocol."""
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest

from compat import IMAGES
from package import ROOT, SUMS, checksums, check_smoke, inspect_native, platform_dir, sha


class MachOSignature(unittest.TestCase):
    @staticmethod
    def signed_image(padding=b"\x00", align_directory=False):
        # One page with a single ad hoc CodeDirectory inside a SuperBlob.
        def library(tag, name):
            return struct.pack("<3I", tag, 12 + len(name), 12) + name
        commands = (library(0xE, b"/usr/lib/dyld\0") + library(0xC, b"/usr/lib/libSystem.B.dylib\0")
                    + struct.pack("<4I", 0x32, 16, 1, 13 << 16))
        header = struct.pack("<8I", 0xfeedfacf, 0x100000C, 0, 2, 4, len(commands) + 16, 0, 0)
        offset = 24 if align_directory else 20
        total = offset + 123
        code = (header + commands + struct.pack("<4I", 0x1D, 16, 256, total + len(padding))).ljust(256, b"\0")
        signature = (struct.pack(">5I", 0xfade0cc0, total, 1, 0, offset).ljust(offset, b"\0")
                     + struct.pack(">9I4B", 0xfade0c02, 123, 0x20400, 0x20002, 91, 88,
                                   0, 1, len(code), 32, 2, 0, 14).ljust(88, b"\0")
                     + b"bh\0" + hashlib.sha256(code).digest())
        return code + signature + padding

    def test_exact_and_aligned_code_signatures(self):
        for image in (self.signed_image(b""), self.signed_image(), self.signed_image(b"", True)):
            profile = inspect_native("macos-arm64", image)
            self.assertEqual(profile["ad_hoc_pages_verified"], 1)

    def test_modified_page_hash_lengths_and_padding_rejected(self):
        image = self.signed_image()
        cases = [self.signed_image(b"\x01"), self.signed_image(b"\x00\x00"),
                 image[:-1], image + b"\x00"]
        aligned = bytearray(self.signed_image(b"", True))
        aligned[276] = 1
        cases.append(aligned)
        for index in (250, 263, 267, 275, 283, 295, 398):
            damaged = bytearray(image)
            damaged[index] ^= 1
            cases.append(damaged)
        for i, broken in enumerate(cases):
            with self.subTest(case=i), self.assertRaises(ValueError):
                inspect_native("macos-arm64", broken)


class Manifest(unittest.TestCase):
    def test_require_unique_hashes_for_flat_download_names(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        manifest = root / SUMS
        good = "a" * 64 + "  NymCode-1.0.0-app_linux.tar.gz\n"
        manifest.write_text(good)
        self.assertEqual(checksums(manifest), {"NymCode-1.0.0-app_linux.tar.gz": "a" * 64})
        linked = root / "link"
        linked.symlink_to(manifest)
        with self.assertRaises(ValueError):
            checksums(linked)
        for bad in [good + good, good[1:], good.replace("  ", " "), good.replace("NymCode", "../NymCode"),
                    good.replace("  NymCode", "  EXAMPLE/"), "A" * 65537]:
            with self.subTest(sample=bad[:80]), self.assertRaises(ValueError):
                manifest.write_text(bad)
                checksums(manifest)


class LinuxLayout(unittest.TestCase):
    @staticmethod
    def image(arm):
        page = 65536 if arm else 4096
        data = bytearray(1024)
        data[:7] = b"\x7fELF\x02\x01\x01"
        struct.pack_into("<HHIQQ", data, 16, 2, 183 if arm else 62, 1, page + 513, 64)
        struct.pack_into("<HHH", data, 52, 64, 56, 4)
        for i, (tag, flags, pos, addr, length, memory, alignment) in enumerate([
            (1, 4, 0, 0, 512, 512, page),
            (1, 5, 512, page + 512, 256, 256, page),
            (1, 6, 768, 2*page + 768, 256, 512, page),
            (0x6474e551, 6, 0, 0, 0, 0x1000000, 0),
        ]):
            struct.pack_into("<IIQQQQQQ", data, 64+i*56, tag, flags, pos, addr, addr, length, memory, alignment)
        return data

    def test_both_static_targets(self):
        for arm, label in ((False, "linux-x86_64"), (True, "linux-arm64")):
            self.assertEqual(inspect_native(label, self.image(arm)), dict(elf_interpreter=None))
            with self.assertRaisesRegex(ValueError, "architecture"):
                inspect_native(label, self.image(not arm))

    def test_arm_code_cannot_share_a_64k_page_with_read_only_data(self):
        # Four KiB boundaries can look disjoint on an x86 build host.
        data = self.image(True)
        data.extend(bytes(4096))
        code = 64 + 56
        struct.pack_into("<Q", data, 24, 4096 + 513)
        struct.pack_into("<QQ", data, code + 8, 4096 + 512, 4096 + 512)
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            inspect_native("linux-arm64", data)

    def test_reject_incomplete_and_inconsistent_headers(self):
        code = 64 + 56
        data = code + 56
        stack = data + 56
        for fmt, offset, value, why in [
            ("H", 54, 55, "program headers"),
            ("H", 56, 22, "program headers"),
            ("I", code + 4, 7, "permissions"),
            ("I", stack + 4, 7, "stack"),
            ("I", stack, 0, "stack"),
            ("I", stack, 3, "dynamic loader"),
            ("Q", 24, 1, "entry point"),
            ("Q", 24, 4096+768, "entry point"),
            ("Q", code + 32, 1, "entry point"),
            ("Q", data + 16, 4096+768, "Overlapping"),
            ("Q", code + 8, 513, "alignment"),
            ("Q", code + 48, 8192, "alignment"),
            ("Q", data + 32, 257, "Incomplete"),
            ("Q", data + 40, 255, "Incomplete"),
        ]:
            with self.subTest(field=offset, value=value), self.assertRaisesRegex(ValueError, why):
                binary = self.image(False)
                struct.pack_into("<" + fmt, binary, offset, value)
                inspect_native("linux-x86_64", binary)
        for n in (0, 36, 63, 64, 64 + 4*56 - 1, 1023):
            with self.subTest(truncated=n), self.assertRaises(ValueError):
                inspect_native("linux-x86_64", self.image(False)[:n])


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
        binary = "a" * 64
        script = (ROOT/"scripts/smoke.sh").read_bytes()
        linux_mcp = "MCP preflight blocked without launcher descriptor"
        windows_mcp = "MCP preflight blocked on unsupported platform"
        rows = [
            f"Profile  {label}  native", f"Executable SHA-256  {binary}",
            "Smoke SHA-256  " + sha(script), "nymcode " + version,
            "ChatGPT sign-in help and noninteractive denial passed",
            "Private continuation under fresh grants and checks passed",
            "Grouped 128 KiB read and two citations passed",
            "Four independent literal searches passed",
            "Focused first decision and two checks passed",
            "Skill selection and private preview passed",
            "Code Mode, extension lookup and two citations passed",
            linux_mcp,
            "Grouped search and exact private repair passed",
            "Independent recheck of retained revision passed",
            "Guarded export and inverse readback passed",
            "Preselected searches and identical private patch passed",
            "Filtered name listing and ordered line ranges passed",
            "Pinned 1 MiB search and withheld stale preview passed",
            "Private deletion and independent patch replay passed",
            "NYMCODE-PORTABLE-PASS",
        ]

        def check(lines, actual_script=script, profile=label):
            path = platform_dir(version, True) + profile + ".txt"
            source = {"scripts/smoke.sh": actual_script, path: "\n".join(lines).encode()}
            check_smoke(source, version, True, profile, binary)

        check(rows)
        # Later previews must also demonstrate a direct pack invocation and
        # a linked session task, without changing alpha.7's historical checks.
        version = "5.0.0-alpha.8"
        current = ["nymcode " + version if line.startswith("nymcode ") else line for line in rows]
        extra = ["Direct extension invocation under read-only selection passed",
                 "Project session navigation and latest checkpoint passed"]
        check(current[:-1] + extra + current[-1:])
        for omit in extra:
            with self.subTest(missing=omit), self.assertRaises(ValueError):
                check(current[:-1] + [item for item in extra if item != omit] + current[-1:])
        version = "5.0.0-alpha.7"
        for i in range(len(rows)):
            with self.subTest(missing=i), self.assertRaises(ValueError):
                check(rows[:i] + rows[i+1:])
        with self.assertRaises(ValueError):
            check(rows, script + b" ")
        with self.assertRaises(ValueError):
            check(rows + [rows[-1]])
        with self.assertRaises(ValueError):
            check([rows[0].replace("native", "compatibility only")] + rows[1:])
        with self.assertRaises(ValueError):
            check([*rows, "nymcode 5.0.0-alpha.6"])
        with self.assertRaises(ValueError):
            check([*rows, rows[1]])
        with self.assertRaises(ValueError):
            check([*rows, "Carrier  " + IMAGES["windows-arm64"]])
        with self.assertRaises(ValueError):
            check([*rows, windows_mcp])

        for other, image in IMAGES.items():
            header = [f"Profile  {other}  compatibility only", *rows[1:3]]
            correct, alternate = (windows_mcp, linux_mcp) if other.startswith("windows-") else (linux_mcp, windows_mcp)
            body = [correct if line == linux_mcp else line for line in rows[3:]]
            check([*header, "Carrier  " + image, *body], profile=other)
            with self.subTest(label=other, wrong_mcp=alternate), self.assertRaises(ValueError):
                wrong_body = [alternate if line == correct else line for line in body]
                check([*header, "Carrier  " + image, *wrong_body], profile=other)
            with self.subTest(label=other), self.assertRaises(ValueError):
                check([*header, *body], profile=other)
            for wrong in set(IMAGES.values()) - {image}:
                with self.subTest(label=other, wrong=wrong), self.assertRaises(ValueError):
                    check([*header, "Carrier  " + wrong, *body], profile=other)


if __name__ == "__main__":
    unittest.main()
