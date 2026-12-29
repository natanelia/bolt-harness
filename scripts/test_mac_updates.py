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
        self.tool("gh", """
        if [ "$1" = api ]; then cat "$TMP/rows"
        else
            [ "$FAIL" != 1 ] || exit 1
            echo pkg > "${!#}"
        fi""")
        self.tool("osascript", 'cat >/dev/null; exit ${CANCEL:-0}')
        (self.root / "rows").write_text("v5.0.0-alpha.9\nv5.0.0-alpha.102\nv5.0.0-alpha.19\n")

    def tool(self, name, body):
        path = self.bin / name
        path.write_text('#!/bin/bash\necho "' + name + ' $*" >>"$TMP/calls"\n' + body + '\n')
        path.chmod(0o755)

    def script(self, name):
        return ((HERE/name).read_text().replace("@BUILD@", "15").replace("@TEAM@", TEAM)
                .replace("/usr/bin:/bin:/usr/sbin:/sbin", f"{self.bin}:/usr/bin:/bin")
                .replace("/private/tmp/", str(self.root) + "/")
                .replace("/usr/bin/osascript", "osascript")
                .replace("/opt/homebrew/bin/gh /usr/local/bin/gh", str(self.bin / "gh")))

    def execute(self, source, *args, success=True, **env):
        result = subprocess.run(["bash", "-c", source, "fixture", *args], cwd=self.root, timeout=5,
                                env={"TMP": str(self.root), "HOME": str(self.root), **env},
                                capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return result.stdout.strip()

    def test_opt_in_cache_and_off(self):
        src = self.script("update")
        self.execute(src, "startup")
        self.assertNotIn("gh api", self.history.read_text())
        self.assertEqual(self.execute(src, "on"), "5.0.0-alpha.102")
        self.assertEqual(self.execute(src, "startup"), "5.0.0-alpha.102")
        self.assertEqual(self.execute(src, "off"), "off")
        self.execute(src, "startup")
        self.assertEqual(self.history.read_text().count("gh api"), 1)

    def test_no_downgrade_or_untrusted_output(self):
        rows = self.root / "rows"
        rows.write_text("v5.0.0-alpha.14\nv5.0.0-alpha.15\nv5.0.0-alpha.19;echo danger\n")
        self.assertEqual(self.execute(self.script("update"), "check"), "current")
        rows.write_text("not a release")
        self.execute(self.script("update"), "check", success=False)

    def test_install_exact_version_and_failure(self):
        src = self.script("update")
        for v in ("14", "15", "016", "16;exit"):
            self.execute(src, "install", v, success=False)
        self.assertNotIn("gh release", self.history.read_text())
        self.assertEqual(self.execute(src, "install", "16", FAIL="1"), "failed")
        self.assertNotIn("osascript", self.history.read_text())
        self.assertEqual(self.execute(src, "install", "16", CANCEL="1"), "failed")
        self.assertEqual(self.execute(src, "install", "16"), "installed")
        self.assertIn("gh release download v5.0.0-alpha.16", self.history.read_text())
        self.assertFalse(list(self.root.glob("bolt-update.*")))

    def test_existing_installation(self):
        src = (self.script("preinstall").replace('/usr/local', str(self.root / "usr"))
               .replace('/Library', str(self.root / "Library")))
        self.tool("stat", 'case "$2" in %l) echo 1;; *) echo 0;; esac')
        self.tool("pkgutil", 'echo "version: 5.0.0.${OLD:-14}"')
        self.tool("shasum", 'echo "$SHA"')
        self.tool("codesign", 'exit ${BAD:-0}')
        cmd = self.root / "usr/bin/bh"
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
        path = self.root / "bolt-update.12345678/update.pkg"
        path.parent.mkdir()
        path.write_text("fixture")
        self.tool("pkgutil", 'echo "   1. Developer ID Installer: Example (${TEAM})"')
        self.tool("spctl", 'exit ${BAD:-0}')
        self.tool("xar", "true")
        self.tool("xmllint", 'case "$3" in *identifier*) echo "$ID";; *) echo "$VER";; esac')
        self.tool("installer", "true")
        env = dict(TEAM=TEAM, ID="org.bolt.harness.cli", VER="5.0.0.16")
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
        for name in ("bh", "preinstall", "update", "install", "THIRD_PARTY_NOTICES.txt"):
            (self.root/name).touch()
        (self.root/"licenses").mkdir()
        pkg = self.root / f"Bolt-{VERSION}-macos-universal.pkg"
        self.execute(src, TEAM, VERDICT="Invalid", success=False)
        self.assertFalse(pkg.exists())
        self.assertNotIn("stapler", self.history.read_text())
        self.execute(src, TEAM, VERDICT="Accepted", BAD="1", success=False)
        self.assertFalse(pkg.exists())
        self.execute(src, TEAM, VERDICT="Accepted")
        self.assertTrue(pkg.exists())
        self.assertIn("stapler validate", self.history.read_text())
