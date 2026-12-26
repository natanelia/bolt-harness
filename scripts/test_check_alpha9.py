"""Offline release regressions. No native executable, benchmark, guest or model is needed."""
import json
from unittest import TestCase
from unittest.mock import patch

import check_alpha9 as audit


class GroupedSearch(TestCase):
    def test_grouped_search_binds_executable_and_limits(self):
        # The development run is a parser fixture only, never a release input.
        lab = audit.ROOT / "experiments/addons/grouped-search"
        result = json.loads((lab / "conformance.json").read_bytes())
        binary = json.loads((lab / "record.json").read_bytes())["binary_sha256"]
        self.assertEqual(audit.grouped_search(json.dumps(result), binary), result)
        for change in (dict(binary="0" * 64), dict(cases=58), dict(literal_limit=23), dict(call_limit=9),
                       dict(history=0), dict(changes=True), dict(schema="bolt.search-groups/2")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                audit.grouped_search(json.dumps(dict(result, **change)), binary)
        with self.assertRaises(ValueError):
            audit.grouped_search('{"cases":0,' + json.dumps(result)[1:], binary)


class Maintenance(TestCase):
    def setUp(self):
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError))
        self.binary = audit.audit()["targets"][audit.NATIVE]["sha256"]

    def test_build_and_runtime_coverage(self):
        row = audit.audit()
        self.assertFalse(row["executable_bytes_checked"] or row["llvm_bytes_checked"])
        self.assertEqual(row["host"]["binary_sha256"], self.binary)
        self.assertEqual(row["grouped_search"]["binary"], self.binary)
        self.assertEqual({k: s["profile"] if (s := v["smoke"]) else None for k, v in row["targets"].items()},
                         {"linux-x86_64": "native", "linux-arm64": "compatibility only",
                          "windows-x86_64": "compatibility only", "windows-arm64": "compatibility only",
                          "macos-arm64": None, "macos-x86_64": None})

    def test_mismatched_host_and_executable(self):
        raw = (audit.LAB / "offline/host.json").read_bytes()
        smoke = (audit.LAB / "platforms/linux-x86_64.txt").read_text(encoding="utf-8")
        for key, value in (("bh_version", "5.0.0-alpha.8"), ("machine", "aarch64"),
                           ("os_release", "other"), ("passed", []), ("inference", 0)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                audit.host(json.dumps(dict(json.loads(raw), **{key: value})), self.binary, smoke)
        with self.assertRaises(ValueError):
            audit.host(raw, "0" * 64, smoke)

    def test_stalled_delivery_and_saved_result_are_distinct(self):
        rows = [json.loads(line) for line in (audit.LAB / "terminal/client-output.jsonl").read_bytes().splitlines()]
        for change in (dict(actual_exit=5), dict(pending_bytes=0), dict(recorded="partial"),
                       dict(client_terminal=True), dict(refs=True)):
            damaged = [*rows[:-1], dict(rows[-1], **change)]
            with self.subTest(change=change), self.assertRaises(ValueError):
                audit.clients(b"\n".join(json.dumps(r).encode() for r in damaged), self.binary)

    def test_preview_requires_the_exact_candidate_and_corpus(self):
        raw = (audit.LAB / "offline/pack.json").read_bytes()
        for change in (dict(corpus="0" * 64), dict(executable={"candidate": "0" * 64}),
                       dict(observed={"candidate": {"listed": 340}}), dict(count=339)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                audit.packs(json.dumps(dict(json.loads(raw), **change)), self.binary)
