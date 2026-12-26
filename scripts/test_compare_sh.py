"""Exercise the launcher in a disposable package without running a benchmark."""
import json
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ARCH = {"x86_64": "linux-x86_64", "aarch64": "linux-arm64", "arm64": "linux-arm64"}


@unittest.skipUnless(sys.platform == "linux" and platform.machine() in ARCH, "Linux launcher")
class CompareLauncher(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / "Bolt preview"
        self.root.mkdir()
        self.platform = ARCH[platform.machine()]
        shutil.copyfile(ROOT / "compare.sh", self.root / "compare.sh")
        (self.root / "scripts").mkdir()
        for driver in ("bench_local.py", "compare_codex.py"):
            (self.root / "scripts" / driver).write_text("import json,sys\nprint(json.dumps(sys.argv))\n")
        (self.home / "python3").symlink_to(sys.executable)

    def executable(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\nexit 93\n")
        path.chmod(0o700)

    def invoke(self, *args):
        return subprocess.run(["/bin/sh", str(self.root / "compare.sh"), *args], cwd=self.home,
                              env={"HOME": str(self.home), "PATH": f"{self.home}:/usr/bin:/bin"},
                              capture_output=True, text=True, timeout=5)

    def test_legacy_release_does_not_replace_a_missing_build(self):
        self.executable(self.root / "dist/alpha6" / self.platform / "bh")
        (self.root / "bh").mkdir()  # Searchable directories are not executables.
        result = self.invoke("--local")
        self.assertEqual(result.returncode, 2)
        self.assertIn("cargo build --locked --release", result.stderr)
        self.assertFalse(list(self.home.glob("bolt-files.*")))

    def test_packaged_binary_precedes_local_build(self):
        if not Path("/sys/fs/cgroup/cpu.max").is_file() or "model name" not in Path("/proc/cpuinfo").read_text():
            self.skipTest("Comparison requires cgroup v2 and CPU model metadata")
        for tool in ("codex", "rg"):
            self.executable(self.home / tool)
        for name, mode, driver in (("target/release/bh", "--local", "bench_local.py"),
                                   (f"bin/{self.platform}/bh", "--codex", "compare_codex.py"),
                                   ("bh", "--local", "bench_local.py")):
            with self.subTest(name=name):
                self.executable(self.root / name)
                result = self.invoke(mode, "--cycles", "1")
                self.assertEqual(result.returncode, 0, result.stderr)
                lines = result.stdout.splitlines()
                self.assertEqual(lines[0], f"Using {self.root / name}")
                argv = json.loads(lines[-1])
                self.assertEqual(argv[:2], [str(self.root / "scripts" / driver), str(self.root / name)])
                self.assertEqual(argv[-4:-2], ["--cycles", "1"])


if __name__ == "__main__":
    unittest.main()
