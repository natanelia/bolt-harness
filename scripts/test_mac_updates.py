"""Exercise the shipped shell control flow with offline, temporary tools."""

from pathlib import Path
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent / "macos"
TEAM = "ABC1234567"
VERSION = "5.0.0-alpha.15"


class Updates(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.history = self.root / "calls"
        self.history.touch()
        self.tool("defaults", """
        f="$TMP/$3"
        if [ "$1" = write ]; then
            case "$5" in true) echo 1;; false) echo 0;; *) echo "$5";; esac >"$f"
        else cat "$f"; fi""")
        self.folder = self.root / "Library/Application Support/NymCode/Updates"
        self.tool("pkgutil", 'echo "1. Developer ID Installer: Example (ABC1234567)"')
        self.tool("spctl", 'exit ${BAD:-0}')
        self.tool("osascript", 'cat >/dev/null; exit ${CANCEL:-0}')

    def package(self, n):
        self.folder.mkdir(parents=True, exist_ok=True)
        return self.folder / f"NymCode-5.0.0-alpha.{n}-macos-universal.pkg"

    def tool(self, name, body):
        path = self.bin / name
        path.write_text('#!/bin/bash\necho "' + name + ' $*" >>"$TMP/calls"\n' + body + '\n')
        path.chmod(0o755)

    def script(self, name):
        return ((HERE/name).read_text().replace("@BUILD@", "15").replace("@TEAM@", TEAM)
                .replace("/usr/bin:/bin:/usr/sbin:/sbin", f"{self.bin}:/usr/bin:/bin")
                .replace("/private/tmp/", str(self.root) + "/")
                .replace("/usr/bin/osascript", "osascript"))

    def execute(self, source, *args, success=True, **env):
        result = subprocess.run(["bash", "-c", source, "fixture", *args], cwd=self.root, timeout=5,
                                env={"TMP": str(self.root), "HOME": str(self.root), **env},
                                capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return result.stdout.strip()

    def test_default_prompt_off_and_manual_check(self):
        src = self.script("update")
        self.assertEqual(self.execute(src, "startup"), "current")
        for n in (9, 102, 19):
            self.package(n).write_text("fixture")
        self.assertEqual(self.execute(src, "startup"), "5.0.0-alpha.102")
        self.assertEqual(self.execute(src, "off"), "off")
        self.assertEqual(self.execute(src, "startup"), "")
        self.assertEqual(self.execute(src, "check"), "5.0.0-alpha.102")
        self.assertEqual(self.execute(src, "on"), "5.0.0-alpha.102")
        self.assertNotIn("osascript", self.history.read_text())

    def test_no_downgrade_or_untrusted_output(self):
        for v in ("14", "15", "016", "16;exit", "1"*16):
            self.package(v).write_text("fixture")
        self.package(100).symlink_to(self.package(14))
        self.package(101).touch()
        self.assertEqual(self.execute(self.script("update"), "check"), "current")

    def test_install_exact_version_and_failure(self):
        src = self.script("update")
        for v in ("14", "15", "016", "16;exit"):
            self.execute(src, "install", v, success=False)
        self.package(17).write_text("another version")
        self.assertEqual(self.execute(src, "install", "16"), "failed")
        self.package(16).write_text("fixture")
        self.assertEqual(self.execute(src, "install", "16", BAD="1"), "failed")
        self.assertNotIn("osascript", self.history.read_text())
        self.assertEqual(self.execute(src, "install", "16", CANCEL="1"), "failed")
        self.assertEqual(self.execute(src, "install", "16"), "installed")
        self.assertFalse(list(self.root.glob("nymcode-update.*")))

    def test_existing_installation(self):
        src = (self.script("preinstall").replace('/usr/local', str(self.root / "usr"))
               .replace('/Library', str(self.root / "Library")))
        self.tool("stat", 'case "$2" in %l) echo 1;; *) echo 0;; esac')
        self.tool("pkgutil", 'echo "version: 5.0.0.${OLD:-14}"')
        self.tool("shasum", 'echo "$SHA"')
        self.tool("codesign", 'exit ${BAD:-0}')
        cmd = self.root / "usr/bin/nymcode"
        cmd.parent.mkdir(parents=True)
        self.execute(src, "pkg", "/", "/")
        cmd.symlink_to("missing")
        self.execute(src, "pkg", "/", "/", success=False)
        cmd.unlink()
        cmd.write_text("unrelated")
        self.execute(src, "pkg", "/", "/", success=False)
        self.execute(src, "pkg", "/", "/", SHA="0aaa5936973e7f827e19268c5101b0a0614a74bc081d888f8a9c85a5438a8bd7")
        self.execute(src, "pkg", "/", "/", OLD="15", success=False)
        self.execute(src, "pkg", "/", "/", OLD="13", BAD="1", success=False)

    def test_package_gate(self):
        src = self.script("install").replace("$EUID", "0")
        path = self.root / "nymcode-update.12345678/update.pkg"
        path.parent.mkdir()
        path.write_text("fixture")
        self.tool("pkgutil", 'echo "   1. Developer ID Installer: Example (${TEAM})"')
        self.tool("spctl", 'exit ${BAD:-0}')
        self.tool("xar", "true")
        self.tool("xmllint", 'case "$3" in *identifier*) echo "$ID";; *) echo "$VER";; esac')
        self.tool("installer", "true")
        env = dict(TEAM=TEAM, ID="org.nymcode.harness.cli", VER="5.0.0.16")
        for invalid in [dict(TEAM="other"), dict(ID="wrong"), dict(VER="5.0.0.17"), dict(BAD="1")]:
            self.execute(src, str(path), "16", **(env | invalid), success=False)
        self.assertNotIn("installer -pkg", self.history.read_text())
        self.execute(src, str(path), "16", **env)
        self.assertEqual(self.history.read_text().count("installer -pkg"), 1)

    def test_notarization_must_be_accepted_and_stapled(self):
        src = (self.script("sign.command").replace('cd "$(dirname "$0")"', 'cd "$TMP"')
               .replace("/usr/libexec/PlistBuddy", "PlistBuddy"))
        self.tool("uname", "echo Darwin")
        self.tool("security", """
        echo '1) 1111111111111111111111111111111111111111 "Developer ID Application: Example (ABC1234567)"'
        echo '2) 2222222222222222222222222222222222222222 "Developer ID Installer: Example (ABC1234567)"'
        """)
        for name in ("shasum", "lipo", "codesign", "pkgutil", "spctl"):
            self.tool(name, "true")
        self.tool("pkgbuild", 'touch "${!#}"')
        self.tool("PlistBuddy", 'echo "$VERDICT"')
        self.tool("xcrun", 'if [[ "$2" = validate ]]; then exit ${BAD:-0}; fi')
        for name in ("nymcode", "preinstall", "update", "install", "THIRD_PARTY_NOTICES.txt"):
            (self.root/name).touch()
        (self.root/"licenses").mkdir()
        pkg = self.root / f"NymCode-{VERSION}-macos-universal.pkg"
        self.execute(src, TEAM, VERDICT="Invalid", success=False)
        self.assertFalse(pkg.exists())
        self.assertNotIn("stapler", self.history.read_text())
        self.execute(src, TEAM, VERDICT="Accepted", BAD="1", success=False)
        self.assertFalse(pkg.exists())
        self.assertFalse(self.folder.exists())
        self.execute(src, VERDICT="Accepted")
        self.assertTrue((self.folder / pkg.name).is_file())
        self.assertTrue(pkg.exists())
        self.assertIn("stapler validate", self.history.read_text())
