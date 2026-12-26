"""Exercise the platform audit with synthetic records in a source tree without Git or binaries."""
from copy import deepcopy
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

import audit_platforms as lab
from compat import IMAGES
from package import TARGETS, sha


def digest(text):
    return sha(text.encode())


def transcript(label, executable, driver):
    native = label == "linux-x86_64"
    kind = "native" if native else "compatibility only"
    lines = [f"Profile  {label}  {kind}", "Executable SHA-256  " + executable, "Smoke SHA-256  " + sha(driver)]
    if not native:
        lines.append("Carrier  " + IMAGES[label])
    lines += ["bh " + lab.VERSION, f"Bolt {lab.VERSION}   ·   {label.replace('-arm64', '-aarch64')}",
              "  Linux guest   " + ("not probed" if native else "unsupported host profile"),
              "  Profile       linux-amd64/qemu-checkpoint/1", "  No inference or project code ran."]
    lines += re.findall(r"^ *echo '([^']+ passed)'$", driver.decode(), re.M)
    reason = "on unsupported platform" if label.startswith("windows") else "without launcher descriptor"
    return "\n".join([*lines, "MCP preflight blocked " + reason, "BOLT-PORTABLE-PASS", ""])


def fixture(root, label, target, driver):
    triple = target.removesuffix("llvm").replace("aarch64-apple", "arm64-apple").replace("darwin", "macosx13.0.0")
    row = dict(label=label, target=target, bytes=512, elapsed_us=123, exit=0, image_override=None,
               sha256=digest(label))
    if label.startswith("macos"):
        row.update(minimum_macos="13.0.0", libraries=["/usr/lib/libSystem.B.dylib"],
                   ad_hoc_pages_verified=1 if label == "macos-arm64" else None)
    else:
        if label.startswith("linux"):
            row.update(elf_interpreter=None)
        else:
            row.update(libraries=["kernel32.dll", "ws2_32.dll"])
        report = root / "platforms" / (label + ".txt")
        report.write_text(transcript(label, row["sha256"], driver), encoding="utf-8")
    main = dict(file="bh-1.ll", path="bh.ll", bytes=6, sha256=digest(label + "-ir"),
                verified=True, verifier="LLVMVerifyModule", definitions=4, declarations=2,
                rustc=lab.TOOLS["compiler"], llvm=lab.LLVM, target=triple)
    name = "bh.bolt_core-a.bolt_core.b-cgu.0.rcgu.o.rcgu.ll"
    core = dict(main, file=name, path="modules/" + name, sha256=digest(label + "-core"))
    manifest = dict(schema="bolt.llvm/1", revision=lab.CODE, platform=label, target=target,
                    profile="release", checkpoint=True, binary_sha256=row["sha256"],
                    controller="bh.ll", modules=[main, core])
    raw = json.dumps(manifest).encode()
    (root / "ir" / (label + ".json")).write_bytes(raw)
    row["llvm_ir"] = dict(llvm=lab.LLVM, triple=triple, modules=2, manifest_sha256=sha(raw),
                          sha256=digest(label + "-archive"), controller_sha256=main["sha256"],
                          controller_bytes=6, definitions=4, declarations=2)
    return row


class PlatformAudit(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="bolt-platform-test-")
        self.addCleanup(temp.cleanup)
        source = Path(temp.name)
        inputs = lab.source_inputs()
        for name, data in inputs.items():
            (source / name).parent.mkdir(parents=True, exist_ok=True)
            (source / name).write_bytes(data)
        self.enterContext(patch.object(lab, "ROOT", source))
        self.root = source / "evidence/alpha7"
        (self.root / "platforms").mkdir(parents=True)
        (self.root / "ir").mkdir()
        self.header = dict(schema="bolt.build/1", revision=lab.CODE, checkpoint=True,
                           host_tools="private-per-capture", tools=lab.TOOLS)
        self.rows = [fixture(self.root, label, target, inputs["scripts/smoke.sh"])
                     for label, target in TARGETS.items()]
        self.trace = self.root / "platforms/builds.jsonl"
        self.write(self.header, *self.rows)

    def write(self, *rows):
        self.trace.write_text("".join(json.dumps(r) + "\n" for r in rows))

    def test_complete_source_only(self):
        with patch("subprocess.Popen", side_effect=AssertionError("Unexpected subprocess")):
            header, builds = lab.audit(self.root)
        self.assertEqual(header, self.header)
        self.assertEqual(list(builds), list(TARGETS))
        self.assertEqual(list(builds.values()), self.rows)

    def test_missing_and_ambiguous_records(self):
        original = self.trace.read_bytes()
        self.trace.write_bytes(original.replace(b'"exit": 0', b'"exit": 1, "exit": 0', 1))
        with self.assertRaisesRegex(ValueError, "Duplicate field"):
            lab.audit(self.root)
        self.trace.write_bytes(original)
        (self.root / "ir/linux-arm64.json").unlink()
        with self.assertRaisesRegex(ValueError, "Missing"):
            lab.audit(self.root)

    def test_earlier_control_and_changed_builds(self):
        old = "dd9d27d543c8e3f88d47fd7ba3830c92e61f0d5a"
        for change in [dict(revision=old), dict(checkpoint=1), dict(tools=dict(lab.TOOLS, zig="other"))]:
            self.write(dict(self.header, **change), *self.rows)
            with self.assertRaisesRegex(ValueError, "Wrong alpha.7 build"):
                lab.audit(self.root)
        for change in [dict(exit=False), dict(elapsed_us=0), dict(image_override="other"),
                       dict(target=TARGETS["linux-arm64"]), dict(elf_interpreter="loader")]:
            self.write(self.header, dict(self.rows[0], **change), *self.rows[1:])
            with self.assertRaises(ValueError):
                lab.audit(self.root)
        for rows in (self.rows[:-1], [self.rows[0], *self.rows[:-1]], self.rows[::-1]):
            self.write(self.header, *rows)
            with self.assertRaises(ValueError):
                lab.audit(self.root)

    def test_even_rehashed_manifest_must_describe_the_same_build(self):
        path = self.root / "ir/macos-arm64.json"
        original = json.loads(path.read_bytes())
        for key, value in [("verified", False), ("rustc", "other"), ("target", "wrong"),
                           ("definitions", 0), ("definitions", True), ("llvm", "other")]:
            manifest = deepcopy(original)
            manifest["modules"][1][key] = value
            raw = json.dumps(manifest).encode()
            path.write_bytes(raw)
            self.rows[2]["llvm_ir"]["manifest_sha256"] = sha(raw)
            self.write(self.header, *self.rows)
            with self.subTest(key=key), self.assertRaises(ValueError):
                lab.audit(self.root)

    def test_stale_source_and_transcript(self):
        path = self.root / "platforms/windows-arm64.txt"
        original = path.read_text(encoding="utf-8")
        for marker in ("compatibility only", "windows-aarch64", "qemu-checkpoint", "MCP preflight",
                       "Skill selection", "Investigation", lab.SMOKE, self.rows[-1]["sha256"], IMAGES["windows-arm64"]):
            path.write_text(original.replace(marker, "wrong"), encoding="utf-8")
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                lab.audit(self.root)
        path.write_text(original, encoding="utf-8")
        (lab.ROOT / "src/main.rs").write_text("changed")
        with self.assertRaisesRegex(ValueError, "Unexpected alpha.7 source"):
            lab.audit(self.root)


if __name__ == "__main__":
    unittest.main()
