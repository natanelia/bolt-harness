"""Negative controls for the isolated Cargo developer loop."""
import contextlib
import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

import bench_build as lab

AREA = Path(__file__).resolve().parents[1]/"evidence/development/build"


class EditBuild(unittest.TestCase):
    def test_kept_binary_is_the_initial_verified_application(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root/"release"
            folder.mkdir()
            binary = folder/("bh.exe" if lab.os.name == "nt" else "bh")
            body = b"fixture"
            binary.write_bytes(body)
            verified = dict(phase="initial", binary=hashlib.sha256(body).hexdigest(),
                            executable_bytes=len(body), test=None)
            destination = root/"retained"
            for bad in (dict(test="demo"), dict(binary="a"*64), dict(phase="edit"),
                        dict(executable_bytes=3)):
                with self.assertRaises(ValueError):
                    lab.keep_product(root,"release",{**verified,**bad},destination)
                self.assertFalse(destination.exists())
            lab.keep_product(root,"release",verified,destination)
            with self.assertRaises(FileExistsError):
                lab.keep_product(root,"release",verified,destination)
            self.assertEqual(destination.read_bytes(), body)
            destination.chmod(0o600)

    def test_published_one_unit_trials_have_the_same_probe_and_flags(self):
        with contextlib.redirect_stdout(io.StringIO()):
            old, before = lab.audit(AREA/"unit-before.jsonl")
            new, after = lab.audit(AREA/"unit-after.jsonl")
        self.assertEqual((old["leaf"], new["leaf"]), (lab.LEAF, lab.CORE))
        for key in ("arms", "action", "count", "driver", "rustc", "cargo", "jobs", "overrides"):
            self.assertEqual(old[key], new[key])
        self.assertEqual(new["action"], "unit")
        self.assertEqual(new["arms"], ["quick"])
        self.assertEqual(new["count"], 5)
        for b, a in zip(before, after, strict=True):
            self.assertEqual(b["test"], lab.TEST)
            self.assertEqual(a["test"], lab.TEST)
            self.assertEqual((a["index"], a["phase"]), (b["index"], b["phase"]))
            self.assertNotEqual(a["fingerprint"], b["fingerprint"])

    def test_prototype_preserved_selected_tests_and_produced_each_cli(self):
        sample = AREA/"split.jsonl"
        header, *rows, end = map(json.loads, sample.read_text().splitlines())
        self.assertEqual(header["schema"], "bolt.component/1")
        self.assertEqual(header["driver"], hashlib.sha256((AREA/"prototype.py").read_bytes()).hexdigest())
        self.assertEqual(header["edits"], 3)
        self.assertEqual(header["arms"], ["core", "mono"])
        self.assertEqual(end, dict(complete=True))
        self.assertEqual([(r["goal"], r["phase"], r["index"], r["arm"]) for r in rows],
                         [(action, *item) for action in ("test", "build")
                          for item in lab.sequence(header["arms"], 3)])
        names = rows[0]["passed"]
        self.assertEqual(len(names), 30)
        self.assertEqual(sorted(set(names)), names)
        self.assertIn(lab.TEST, names)
        for r in rows:
            self.assertGreater(r["wall_ns"], 0)
            self.assertGreaterEqual(r["target_bytes"], r["executable_bytes"])
            self.assertEqual(r["fresh"], r["phase"] == "unchanged")
            self.assertEqual(r["cargo"] == 0, r["fresh"])
            if r["phase"] != "initial":
                self.assertEqual(r["dependencies"], 0)
            if r["goal"] == "test":
                self.assertEqual(r["passed"], names)
                continue
            self.assertEqual(r["version"], "bh 5.0.0-alpha.6")
            self.assertRegex(r["identity"], r"^[a-f0-9]{64}$")
            self.assertRegex(r["binary"], r"^[a-f0-9]{64}$")
        for arm in header["arms"]:
            apps = [r for r in rows if r["goal"] == "build" and r["arm"] == arm]
            for key in ("identity", "binary"):
                self.assertEqual(apps[0][key], apps[1][key])
                self.assertEqual(len({r[key] for r in apps}), 4)

    def test_an_isolated_unit_does_not_claim_a_controller_build(self):
        self.assertEqual(lab.selectors("test", lab.LEAF), ("bh", lab.TEST))
        self.assertEqual(lab.selectors("unit", lab.LEAF), ("bh", lab.TEST))
        self.assertEqual(lab.selectors("unit", lab.CORE), ("bolt_core", lab.TEST))
        self.assertEqual(lab.selectors("test", lab.CORE), ("bh", "bolt_edit_probe"))
        self.assertEqual(lab.selectors("build", lab.CORE), ("bh", None))
        for action in ("build", "check"):
            self.assertEqual(lab.selectors(action, lab.CONTROLLER), ("bh", None))
        for action in ("test", "unit"):
            with self.assertRaises(ValueError):
                lab.selectors(action, lab.CONTROLLER)
        self.assertTrue(lab.title_for(2, lab.DIAGNOSTIC).endswith(" 0002"))
        self.assertIn(b"BOLT_CHECKER_SOURCES", lab.PROBE)
        self.assertNotIn(b"BOLT_CHECKER_SOURCES", lab.UNIT_PROBE)
        self.assertIn(b"Status::Partial.title()", lab.UNIT_PROBE)
        with self.assertRaises(ValueError):
            lab.selectors("unit", "src/wrong.rs")
        messages = [dict(reason="build-finished", success=True)]
        exe = dict(target=dict(name="bolt_core"), profile=dict(test=True), executable=__file__)
        lines = [f"test {lab.TEST} ... ok", "test result: ok. 1 passed;"]
        result = lab.check_result("unit", None, None, "", "abc", lines, messages, exe)
        self.assertEqual(result["test"], lab.TEST)
        with self.assertRaises(ValueError):
            lab.check_result("test", None, None, "", "abc", lines, messages, exe)
        with self.assertRaises(ValueError):
            lab.check_result("unit", None, None, "", "abc", [], messages, exe)

    def test_require_the_right_source_even_for_a_type_check(self):
        exe = dict(profile=dict(test=False), executable=None)
        rows = [dict(reason="build-script-executed", env=[["BOLT_CHECKER_SOURCES", "abc"]]),
                dict(reason="build-finished", success=True)]

        def result(messages):
            return lab.check_result("check", None, None, "", "abc", [], messages, exe)

        self.assertEqual(result(rows), dict(test=None, executable_bytes=0))
        for bad in (rows[1:], rows[:-1], [rows[0], *rows],
                    [dict(rows[0], env=[["BOLT_CHECKER_SOURCES", "wrong"]]), rows[1]]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                result(bad)
        exe["executable"] = "bh"
        with self.assertRaises(ValueError):
            result(rows)

    def test_profile_and_action_must_agree(self):
        for action in lab.MODES:
            lab.validate_action(action, ["stock", "quick"])
        for action, arm in [("check", "cranelift"), ("build", "llvm"), ("test", "release"), ("noop", "stock")]:
            with self.subTest(action=action, arm=arm), self.assertRaises(ValueError):
                lab.validate_action(action, [arm])

    def test_verify_the_backend_on_the_program_not_a_dependency(self):
        live = "Running rustc --crate-name bh -Z codegen-backend=cranelift --test"
        lab.confirm_backend(live, "cranelift", "edit")
        lab.confirm_backend("", "cranelift", "unchanged")
        for bad in ("", live+"\n"+live, live.replace("name bh", "name helper"),
                    live.replace("cranelift", "llvm"), live.replace("cranelift", "cranelift-custom")):
            with self.subTest(log=bad), self.assertRaises(ValueError):
                lab.confirm_backend(bad, "cranelift", "initial")
        with self.assertRaises(ValueError):
            lab.confirm_backend(live, "cranelift", "unchanged")

    def test_alternate_codegen_must_select_the_backend_for_every_edit(self):
        with contextlib.redirect_stdout(io.StringIO()):
            header, rows = lab.audit(AREA/"nightly.jsonl")
        self.assertEqual(header["arms"], ["cranelift", "llvm"])
        self.assertEqual(header["action"], "test")
        self.assertEqual(len(rows), 14)
        for row in rows:
            self.assertEqual(row.get("backend"), None if row["fresh"] else row["arm"])
            self.assertTrue(row["overflow"])

    def test_stock_and_session_have_identical_edits(self):
        with contextlib.redirect_stdout(io.StringIO()):
            h, rows = lab.audit(AREA/"stable.jsonl")
        self.assertEqual(h["arms"], ["lean", "session", "stock", "lines"])
        self.assertEqual(h["count"], 5)
        for row in rows:
            self.assertEqual(row["debug"], {"lean": 0, "session": 0, "stock": 2,
                                             "lines": "line-tables-only"}[row["arm"]])
            if row["phase"] == "edit":
                self.assertEqual(row["compiled"], 1)
                self.assertEqual(row["dependencies"], 0)

    def test_reject_stale_success_and_different_builds(self):
        sample = list(map(json.loads, (AREA/"stable.jsonl").read_text().splitlines()))
        with tempfile.TemporaryDirectory() as tmp:
            trial = Path(tmp)/"log"
            for change in ("missing", "stale", "unchanged", "wrong_edit", "reused_edit",
                           "unchecked", "name", "dependencies", "size", "time", "release", "settings"):
                rows = copy.deepcopy(sample)
                h, first, final = rows[0], rows[1], rows[-2]
                if change == "missing":
                    rows.pop(-2)
                if change == "stale":
                    final["fresh"] = True
                if change == "unchanged":
                    rows[5]["compiled"] = 1
                if change == "wrong_edit":
                    final["fingerprint"] = "0"*64
                if change == "reused_edit":
                    for r in rows[-5:-1]:
                        r["fingerprint"] = first["fingerprint"]
                if change == "unchecked":
                    final["verified"] = False
                if change == "name":
                    final["test"] = "other"
                if change == "dependencies":
                    final["dependencies"] = 1
                if change == "size":
                    final["executable_bytes"] = final["target_bytes"]+1
                if change == "time":
                    final["wall_ns"] = -1
                if change == "release":
                    final["debug_assertions"] = False
                if change == "settings":
                    h["overrides"]["session"]["CARGO_INCREMENTAL"] = "1"
                trial.write_text("".join(json.dumps(r)+"\n" for r in rows))
                with self.subTest(change=change), self.assertRaises(ValueError):
                    lab.audit(trial)


if __name__ == "__main__":
    unittest.main()
