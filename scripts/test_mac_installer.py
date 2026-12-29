"""Exercise the macOS component package without installing or launching NymCode."""
import gzip
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import mac_installer as mac


class Installer(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix="nymcode-installer-test-")
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.local = self.root / "usr/local"
        self.bin = self.local / "bin"

    def preflight(self, volume="/"):
        # Relocate the path literals into this test's own directory. Execute
        # the shell builtins with no command search path and no privileges.
        script = mac.PREFLIGHT.replace(b"/usr", b'"$HERE"/usr')
        return subprocess.run(["/bin/sh", "-s", "--", "test.pkg", "/usr/local", volume],
                              input=script, cwd=self.root, env={"HERE": str(self.root), "PATH": ""},
                              capture_output=True, timeout=4)

    def test_preflight_is_read_only_and_requires_startup_disk(self):
        self.assertEqual(self.preflight().returncode, 0)
        self.assertNotEqual(self.preflight("/Volumes/other").returncode, 0)
        self.assertEqual(list(self.root.iterdir()), [])
        self.bin.mkdir(parents=True)
        (self.local / "share").mkdir()
        self.assertEqual(self.preflight().returncode, 0)

    def test_refuses_unrelated_executable_and_never_executes_it(self):
        self.bin.mkdir(parents=True)
        command = self.bin / "nymcode"
        original = b"#!/bin/sh\necho ran > marker\n"
        command.write_bytes(original)
        command.chmod(0o755)
        self.assertNotEqual(self.preflight().returncode, 0)
        self.assertFalse((self.root / "marker").exists())
        self.assertEqual(command.read_bytes(), original)

    def test_refuses_dangling_or_redirected_destination(self):
        self.bin.mkdir(parents=True)
        (self.bin / "nymcode").symlink_to("missing")
        self.assertNotEqual(self.preflight().returncode, 0)
        (self.bin / "nymcode").unlink()
        self.bin.rmdir()
        self.bin.symlink_to(self.root)
        self.assertNotEqual(self.preflight().returncode, 0)
        self.assertTrue(self.bin.is_symlink())

    def test_refuses_preexisting_notices_folder(self):
        (self.local / mac.NOTICES).mkdir(parents=True)
        self.assertNotEqual(self.preflight().returncode, 0)

    def test_wrong_input_and_replaced_output(self):
        with patch.object(mac, "ROOT", self.root), self.assertRaisesRegex(ValueError, "released Mac archive"):
            receipt = self.root / "evidence/alpha14/downloads/gate-replay.json"
            receipt.parent.mkdir(parents=True)
            receipt.write_text(mac.json.dumps({"checked": {"apps": {mac.APP + ".tar.gz": mac.sha(b"app")}}}))
            mac.source(b"other app")
        package = self.root / mac.PACKAGE
        sums = self.root / "SHA256SUMS"
        package.write_bytes(b"other")
        sums.write_text(f"{mac.sha(b'other')}  {mac.PACKAGE}\n")
        with self.assertRaisesRegex(ValueError, "reconstructed release"):
            mac.verify(self.root, b"expected")
        package.write_bytes(b"expected")
        with self.assertRaisesRegex(ValueError, "digest"):
            mac.verify(self.root, b"expected")
        package.unlink()
        package.symlink_to(sums)
        with self.assertRaisesRegex(ValueError, "file type"):
            mac.verify(self.root, sums.read_bytes())

    def test_payload_permissions_and_install_contract(self):
        entries = mac.payload({"bin/nymcode": b"command", mac.NOTICES + "/notice": b"license"})
        info = ET.fromstring(mac.info(entries))
        self.assertEqual(info.get("install-location"), "/usr/local")
        self.assertEqual(info.get("overwrite-permissions"), "false")
        self.assertEqual(info.find("scripts/preinstall").get("file"), "./preinstall")
        self.assertEqual(int(info.find("payload").get("numberOfFiles")), len(entries))
        stream = gzip.decompress(mac.cpio(entries, 1_700_000_000))
        # Decode portable ASCII cpio independently of bsdtar.
        for name, (mode, data) in entries.items():
            header = stream[:76]
            self.assertEqual(header[:6], b"070707")
            self.assertEqual(int(header[18:24], 8), mode)
            self.assertEqual(header[24:36], b"000000000000")
            self.assertEqual(int(header[65:76], 8), len(data))
            end = 76 + int(header[59:65], 8)
            self.assertEqual(stream[76:end], name.encode() + b"\0")
            self.assertEqual(stream[end:end + len(data)], data)
            if stat.S_ISREG(mode):
                self.assertEqual(stat.S_IMODE(mode), 0o755 if name == "./bin/nymcode" else 0o644)
            stream = stream[end + len(data):]
        self.assertEqual(stream[76:87], b"TRAILER!!!\0")

    def test_released_package(self):
        directory = mac.ROOT / "dist/alpha14"
        original = directory / "apps" / (mac.APP + ".tar.gz")
        if not original.exists() or not (directory / "installer").is_dir():
            self.skipTest("Needs the local alpha.14 app and installer")
        if not all(shutil.which(tool) for tool in ("mkbom", "lsbom", "bsdtar", "cksum")):
            self.skipTest("Needs the offline installer tools")
        raw = mac.build(mac.read(original))
        mac.verify(directory / "installer", raw)
        # No padding or old TOC fragments beyond the final declared XAR extent.
        import struct
        import zlib
        compressed = struct.unpack_from(">Q", raw, 8)[0]
        toc = ET.fromstring(zlib.decompress(raw[28:28 + compressed]))
        end = max(int(d.findtext("offset")) + int(d.findtext("length"))
                  for d in toc.findall("toc/file/data"))
        self.assertEqual(len(raw), 28 + compressed + end)
        files = mac.run("bsdtar", "-xOf", "-", "Payload", data=raw)
        nymcode = mac.run("bsdtar", "-xOf", "-", "./bin/nymcode", data=files)
        self.assertEqual(mac.sha(nymcode), mac.BINARY_SHA)
        self.assertLess(len(raw), 10 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
