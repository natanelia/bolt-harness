"""The offline CLI summary must not mix releases or trust data from a stale installation."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cli_preview as replay
from release_bundle import SIGNING


class PreviewSummary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch("subprocess.Popen", side_effect=AssertionError("unexpected live measurement")):
            cls.release = replay.current.records()
            cls.old = replay.previous.records(replay.previous.LAB, replay.previous.LAB / "inputs.json.gz")

    def setUp(self):
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("unexpected live measurement")))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.metadata = self.root / "BUILD.json"
        self.enterContext(patch.object(replay.current, "records", return_value=self.release))
        self.enterContext(patch.object(replay.previous, "records", return_value=self.old))
        self.run_study = self.enterContext(patch.object(replay.previous, "cli_study", return_value=("study", {})))
        self.enterContext(patch.object(replay.lab, "render", side_effect=lambda data: "view " + data))

    def build(self):
        p = self.release
        bins = {k: dict(sha256=v["sha256"], bytes=v["bytes"]) for k, v in p.rows.items() if not k.startswith("macos")}
        intel = p.rows["macos-x86_64"]["bytes"]
        bins["macos-universal"] = dict(sha256="3"*64, bytes=16384 + ((intel+16383)//16384)*16384 +
                                        p.rows["macos-arm64"]["bytes"])
        return dict(version=p.version, schema="bolt.distribution/1", build_revision=p.header["revision"],
                    source_revision="e"*40, platform_evidence=p.platforms, executables=bins,
                    checkpoint=True, checker=p.checker, checker_source=p.identity, signing=SIGNING,
                    guest_image=p.image)

    def test_alpha11_never_claims_the_new_build_metadata(self):
        self.metadata.write_bytes(b"Unrelated metadata")
        selected = replay.alpha11.records()
        self.assertIn("Historical controller " + selected.header["revision"],
                      replay.render(False, self.root, recorded_alpha11=True))
        self.run_study.assert_called_once_with(selected, self.root / "evidence/alpha11/cli")
        with self.assertRaises(ValueError):
            replay.render(True, self.root, recorded_alpha11=True)

    def test_each_selection_joins_only_its_own_records(self):
        self.assertIn("Controller source " + self.release.header["revision"], replay.render(False, self.root))
        self.run_study.assert_called_once_with(self.release, self.root / "evidence/alpha12/cli")
        self.metadata.write_text(json.dumps(self.build()))
        self.assertIn("Source package " + "e"*40, replay.render(False, self.root))
        self.assertIn("Historical controller " + self.old.header["revision"], replay.render(True, self.root))
        self.run_study.assert_called_with(self.old, self.root / "evidence/alpha10/cli")

    def test_changed_build_cannot_fall_back_to_a_checkout(self):
        for data in (b"{}", b'{"version":false,"version":true}',
                     json.dumps(dict(self.build(), version=self.old.version)).encode(),
                     json.dumps(dict(self.build(), checkpoint=1)).encode()):
            self.metadata.write_bytes(data)
            with self.assertRaises((KeyError, ValueError)):
                replay.render(False, self.root)
        self.metadata.unlink()
        self.metadata.symlink_to("missing.json")
        with self.assertRaises((OSError, ValueError)):
            replay.render(False, self.root)
        self.run_study.assert_not_called()

    def test_metadata_is_rechecked_before_render(self):
        def replace_on_read(*_):
            self.metadata.write_bytes(b"{}")
            return "study", {}

        self.run_study.side_effect = replace_on_read
        with self.assertRaisesRegex(ValueError, "metadata changed"):
            replay.render(False, self.root)


if __name__ == "__main__":
    unittest.main()
