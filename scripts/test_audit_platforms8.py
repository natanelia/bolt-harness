"""Offline alpha.8 release controls. The synthetic fixture never executes native code."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import audit_platforms8 as audit
import test_audit_platforms as samples


class PreviewAudit(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(folder)
        self.lab = self.root / "evidence/alpha8"
        self.capture = self.root / "capture"
        self.profile = self.root / "BUILD.json"
        self.trace = self.lab / "platforms/builds.jsonl"
        self.trace.parent.mkdir(parents=True)
        (self.lab / "ir").mkdir()
        scripts = self.root / "scripts"
        scripts.mkdir()
        driver = (audit.ROOT / "scripts/smoke.sh").read_bytes()
        (scripts / "smoke.sh").write_bytes(driver)
        self.enterContext(patch.object(audit, "ROOT", self.root))
        self.enterContext(patch.object(audit, "LAB", self.lab))
        version = f'name = "bolt-harness"\nversion = "{audit.VERSION}"\n'
        image = "sha256:" + "a" * 64
        source = {
            "Cargo.toml": "[package]\n" + version, "Cargo.lock": "[[package]]\n" + version, "build.rs": "",
            "src/contract.rs": 'const POLICY: &str = "test";',
            "src/guest.rs": f'const CHECKPOINT_IMAGE: &str = "{image}";',
            "crates/bolt-core/Cargo.toml": '[package]\nname = "bolt-core"',
        }
        source["build.rs"] = "".join(f'    "{name}",\n' for name in sorted(source))
        for name, data in source.items():
            for dest in (self.root, self.capture / "src"):
                (dest / name).parent.mkdir(parents=True, exist_ok=True)
                (dest / name).write_bytes(data.encode())
        identity, checker = audit.check_fingerprint(audit.current_inputs(self.root), image, True)
        self.head = dict(schema="bolt.build/1", revision="a" * 40, checkpoint=True,
                         host_tools="private-per-capture", tools=audit.TOOLS)
        extra = "examples/checkout/shop/pricing.py"
        for dest in (self.root, self.capture / "src"):
            (dest / extra).parent.mkdir(parents=True)
            (dest / extra).write_bytes(b"example")
        source[extra] = "example"
        source["scripts/smoke.sh"] = driver.decode()
        self.archive = self.lab / "inputs.json.gz"
        payload = dict(controller=self.head["revision"], source=source)
        raw = gzip.compress(json.dumps(payload).encode(), mtime=0)
        self.archive.write_bytes(raw)
        self.enterContext(patch.object(audit, "INPUTS_SHA", audit.sha(raw)))
        self.rows = []
        (self.capture / "revision").write_text(self.head["revision"] + "\n")
        # Only native format inspection is stubbed. Real byte, source, distribution,
        # guest, LLVM module and transcript checks run on each tiny fixture.
        self.enterContext(patch("package.inspect_native", return_value={}))
        with patch.object(samples.lab, "VERSION", audit.VERSION), patch.object(samples.lab, "CODE", self.head["revision"]):
            for label, target in audit.TARGETS.items():
                row = samples.fixture(self.lab, label, target, driver)
                data = (label + identity + image).encode()
                binary = self.capture / "bin" / target / ("bh.exe" if label.startswith("windows") else "bh")
                binary.parent.mkdir(parents=True)
                binary.write_bytes(data)
                manifest = self.lab / "ir" / (label + ".json")
                raw = manifest.read_bytes().replace(row["sha256"].encode(), audit.sha(data).encode())
                manifest.write_bytes(raw)
                row.update(sha256=audit.sha(data), bytes=len(data))
                row["llvm_ir"]["manifest_sha256"] = audit.sha(raw)
                if not label.startswith("macos"):
                    body = samples.transcript(label, row["sha256"], driver)
                    (self.lab / "platforms" / (label + ".txt")).write_bytes(body.encode())
                self.rows.append(row)
        self.save()
        (self.capture / "builds.jsonl").write_bytes(self.trace.read_bytes())
        self.pin = audit.binding(self.capture)
        self.enterContext(patch.object(audit, "PIN", self.pin))
        files = {row["label"]: dict(bytes=row["bytes"], sha256=row["sha256"])
                 for row in self.rows if not row["label"].startswith("macos")}
        files["macos-universal"] = dict(bytes=self.pin[1], sha256=self.pin[2])
        self.bundle = dict(schema="bolt.distribution/1", checkpoint=True, version=audit.VERSION,
                           build_revision=self.head["revision"], source_revision="b" * 40,
                           platform_evidence=audit.EVIDENCE, checker_source=identity, checker=checker,
                           guest_image=image, executables=files)

    def save(self):
        self.trace.write_bytes(b"".join(json.dumps(r).encode() + b"\n" for r in [self.head, *self.rows]))

    def test_source_and_bundle_without_launching_any_program(self):
        with patch("subprocess.Popen", side_effect=AssertionError):
            self.assertEqual(audit.audit(self.lab)[0], self.head)
            self.profile.write_text(json.dumps(self.bundle))
            _, rows = audit.audit(self.lab, capture=self.capture)
            self.assertEqual(list(rows.values()), self.rows)

    def test_bundle_must_match_every_deliverable_and_scope(self):
        for label in self.bundle["executables"]:
            changed = deepcopy(self.bundle)
            changed["executables"][label]["sha256"] = "0" * 64
            self.profile.write_text(json.dumps(changed))
            with self.subTest(label=label), self.assertRaises(ValueError):
                audit.audit(self.lab)
        for key, value in [("version", "5.0.0-alpha.7"), ("checkpoint", 1), ("checker", "old"),
                           ("checker_source", "wrong"), ("guest_image", "old"), ("build_revision", "c" * 40),
                           ("schema", "other"), ("source_revision", "short"), ("platform_evidence", "other")]:
            self.profile.write_text(json.dumps(dict(self.bundle, **{key:value})))
            with self.subTest(key=key), self.assertRaises(ValueError):
                audit.audit(self.lab)

    def test_check_archive_before_decoding(self):
        with patch("gzip.decompress", side_effect=AssertionError):
            self.archive.write_bytes(self.archive.read_bytes() + b"x")
            with self.assertRaisesRegex(ValueError, "input archive"):
                audit.audit(self.lab)

    def test_different_controller_blocks_a_new_binding(self):
        self.head["revision"] = "0" * 40
        self.save()
        with self.assertRaisesRegex(ValueError, "archived controller"):
            audit.records(self.lab)

    def test_later_sources_use_the_reviewed_controller_and_staged_files(self):
        for name in ("Cargo.toml", "Cargo.lock"):
            p = self.root / name
            p.write_bytes(p.read_bytes().replace(b"alpha.8", b"alpha.9"))
        for name in ("src/contract.rs", "examples/checkout/shop/pricing.py", "scripts/smoke.sh"):
            (self.root / name).write_bytes(b"new release")
        with patch("subprocess.Popen", side_effect=AssertionError):
            self.assertEqual(audit.audit(self.lab, capture=self.capture)[0], self.head)
            self.profile.write_text(json.dumps(self.bundle))
            with self.assertRaisesRegex(ValueError, "Version mismatch"):
                audit.audit(self.lab)
            self.profile.write_text(json.dumps(dict(self.bundle, version="5.0.0-alpha.9", checker="new")))
            self.assertEqual(audit.audit(self.lab)[0], self.head)
            (self.capture / "src/examples/checkout/shop/pricing.py").write_bytes(b"new release")
            with self.assertRaisesRegex(ValueError, "Build sources differ"):
                audit.audit(self.lab, capture=self.capture)

    def test_reviewed_binding_cannot_follow_drift(self):
        with patch.object(audit, "PIN", None), self.assertRaises(ValueError):
            audit.audit(self.lab)
        for path in ("scripts/smoke.sh", "src/contract.rs", "examples/checkout/shop/pricing.py",
                     "evidence/alpha8/platforms/linux-x86_64.txt"):
            target = self.root / path
            original = target.read_bytes()
            target.write_bytes(b" " + original)
            with self.subTest(path=path), self.assertRaises(ValueError):
                audit.audit(self.lab)
            target.write_bytes(original)
        self.rows[1]["elapsed_us"] += 1
        self.save()
        with self.assertRaisesRegex(ValueError, "Unpinned"):
            audit.audit(self.lab)

    def test_old_manifest_or_tampered_binary(self):
        arm = self.capture / "bin" / audit.TARGETS["macos-arm64"] / "bh"
        arm.write_bytes(arm.read_bytes() + b".")
        with self.assertRaisesRegex(ValueError, "Unexpected build output"):
            audit.audit(self.lab, capture=self.capture)
        for name in ("Cargo.lock", "Cargo.toml"):
            manifest = self.root / name
            manifest.write_bytes(manifest.read_bytes().replace(b"alpha.8", b"alpha.7"))
            with self.assertRaises(ValueError):
                audit.audit(self.lab)

    def test_invalid_data_rejected_before_pinning(self):
        original = self.trace.read_bytes()
        for broken in (original.replace(b'"checkpoint": true', b'"checkpoint": 1', 1),
                       original.replace(b'"exit": 0', b'"exit": 1, "exit": 0', 1),
                       b"\n".join(original.splitlines()[:-1])):
            self.trace.write_bytes(broken)
            with self.assertRaises(ValueError):
                audit.records(self.lab)
        self.trace.write_bytes(original)
        path = self.lab / "platforms/windows-arm64.txt"
        payload = path.read_bytes()
        for marker in (b"compatibility only", b"windows-aarch64", b"MCP preflight", b"Skill selection"):
            path.write_bytes(payload.replace(marker, b"unexpected"))
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                audit.records(self.lab)
        path.write_bytes(payload)
        manifest = self.lab / "ir/windows-arm64.json"
        raw = manifest.read_bytes().replace(b'"verified": true', b'"verified": false', 1)
        manifest.write_bytes(raw)
        self.rows[-1]["llvm_ir"]["manifest_sha256"] = audit.sha(raw)
        self.save()
        with self.assertRaisesRegex(ValueError, "Unverified"):
            audit.records(self.lab)


if __name__ == "__main__":
    unittest.main()
