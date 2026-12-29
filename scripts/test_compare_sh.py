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
        self.root = self.home / "NymCode preview"
        self.root.mkdir()
        self.platform = ARCH[platform.machine()]
        shutil.copyfile(ROOT / "compare.sh", self.root / "compare.sh")
        (self.root / "scripts").mkdir()
        for driver in ("bench_local.py", "compare_codex.py", "compare_recorded.py", "cli_preview.py"):
            (self.root / "scripts" / driver).write_text("import json,sys\nprint(json.dumps(sys.argv))\n")
        (self.home / "python3").symlink_to(sys.executable)

    def executable(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\nexit 93\n")
        path.chmod(0o700)

    def invoke(self, *args, path=None):
        return subprocess.run(["/bin/sh", str(self.root / "compare.sh"), *args], cwd=self.home,
                              env={"HOME": str(self.home), "PATH": path or f"{self.home}:/usr/bin:/bin"},
                              capture_output=True, text=True, timeout=5)

    def test_help_and_replay_need_no_binaries_or_output_directory(self):
        help_text = self.invoke("--help")
        self.assertEqual(help_text.returncode, 0)
        for mode in ("--recorded", "--recorded-alpha11", "--recorded-alpha10", "--recorded-alpha9", "--recorded-alpha8", "--recorded-alpha7"):
            with self.subTest(mode=mode):
                self.assertIn(mode, help_text.stdout)
                result = self.invoke(mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                args = [] if mode == "--recorded-alpha9" else [mode]
                driver = "cli_preview.py" if mode in ("--recorded", "--recorded-alpha11", "--recorded-alpha10") else "compare_recorded.py"
                self.assertEqual(json.loads(result.stdout), [str(self.root / "scripts" / driver), *args])
                self.assertEqual(self.invoke(mode, "--cycles", "1").returncode, 2)
        self.assertEqual(self.invoke("--recorded", "--recorded-alpha7").returncode, 2)
        self.assertEqual(self.invoke("--recorded-alpha8", "--recorded-alpha7").returncode, 2)
        self.assertEqual(self.invoke("--recorded-alpha10", "--recorded").returncode, 2)
        self.assertEqual(self.invoke("--recorded-alpha11", "--recorded").returncode, 2)
        self.assertEqual(self.invoke("--recorded-alpha12").returncode, 2)
        self.assertFalse(list(self.home.glob("nymcode-files.*")))

    def test_bad_counts_and_missing_codex_stop_before_creating_a_lab(self):
        self.executable(self.root / "nymcode")
        for count in ("", "-1", "0", "1001", "7" * 40):
            with self.subTest(count=count):
                self.assertEqual(self.invoke("--cycles", count).returncode, 2)
        for command in ("dirname", "uname"):
            (self.home / command).symlink_to(shutil.which(command))
        result = self.invoke("--codex", path=str(self.home))
        self.assertEqual(result.returncode, 2)
        self.assertIn("needs Codex", result.stderr)
        self.assertFalse(list(self.home.glob("nymcode-files.*")))

    def test_legacy_release_does_not_replace_a_missing_build(self):
        self.executable(self.root / "dist/alpha6" / self.platform / "nymcode")
        (self.root / "nymcode").mkdir()  # Searchable directories are not executables.
        result = self.invoke("--local")
        self.assertEqual(result.returncode, 2)
        self.assertIn("cargo build --locked --release", result.stderr)
        self.assertFalse(list(self.home.glob("nymcode-files.*")))

    def test_packaged_binary_precedes_local_build(self):
        if not Path("/sys/fs/cgroup/cpu.max").is_file() or "model name" not in Path("/proc/cpuinfo").read_text():
            self.skipTest("Comparison requires cgroup v2 and CPU model metadata")
        for tool in ("codex", "rg"):
            self.executable(self.home / tool)
        for name, mode, driver in (("target/release/nymcode", "--local", "bench_local.py"),
                                   (f"bin/{self.platform}/nymcode", "--codex", "compare_codex.py"),
                                   ("nymcode", "--local", "bench_local.py")):
            with self.subTest(name=name):
                self.executable(self.root / name)
                result = self.invoke(mode, "--cycles", "1")
                if mode == "--codex" and not shutil.which("rg", path="/usr/local/bin:/usr/bin:/bin"):
                    self.assertEqual(result.returncode, 2)
                    self.assertIn("system ripgrep", result.stderr)
                    continue
                self.assertEqual(result.returncode, 0, result.stderr)
                lines = result.stdout.splitlines()
                self.assertEqual(lines[0], f"Using {self.root / name}")
                argv = json.loads(lines[-1])
                self.assertEqual(argv[:2], [str(self.root / "scripts" / driver), str(self.root / name)])
                self.assertEqual(argv[-4:-2], ["--cycles", "1"])

    def test_default_is_nymcode_only_and_long_runs_keep_per_trial_deadlines(self):
        if not Path("/sys/fs/cgroup/cpu.max").is_file() or "model name" not in Path("/proc/cpuinfo").read_text():
            self.skipTest("Comparison requires cgroup v2 and CPU model metadata")
        for tool in ("codex", "rg"):
            self.executable(self.home / tool)
        self.executable(self.root / "nymcode")
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = json.loads(result.stdout.splitlines()[-1])
        self.assertEqual(argv[0], str(self.root / "scripts/bench_local.py"))
        self.assertEqual(argv[-4:-2], ["--cycles", "3"])
        self.assertIn("--recorded", result.stdout)
        limit = self.home / "timeout"
        limit.write_text('#!/bin/sh\n[ "$1 $2 $3" = "-k 2 15" ] || exit 97\nexit 124\n')
        limit.chmod(0o700)
        timed = self.invoke()
        self.assertEqual(timed.returncode, 124)
        self.assertIn("incomplete", timed.stderr)
        full = self.invoke("--cycles", "100")
        self.assertEqual(full.returncode, 0, full.stderr)
        self.assertEqual(json.loads(full.stdout.splitlines()[-1])[-4:-2], ["--cycles", "100"])


if __name__ == "__main__":
    unittest.main()
