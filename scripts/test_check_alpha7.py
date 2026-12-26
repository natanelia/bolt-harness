"""Check links across the alpha.7 reports without invoking the measured clients."""
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

import check_alpha7 as check
import site_evidence as site


class CrossChecks(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)

    def test_discovery_matches_comparison(self):
        root = check.LAB / "cli"
        real = root / "mcp.jsonl"
        commands = root / "commands.jsonl"
        check.match_clients(commands, real)
        record = check.header(commands)
        for arm, key in (("agy", "version"), ("bolt", "sha256"),
                         ("pi", "modules"), ("pi", "node")):
            with self.subTest(arm=arm, key=key):
                changed = copy.deepcopy(record)
                client = changed["binaries"][arm]
                if key in ("modules", "node"):
                    client[key]["sha256"] = "1" * 64
                else:
                    client[key] = "old"
                path = self.folder / "wrong.jsonl"
                path.write_text(json.dumps(changed) + "\n")
                with self.assertRaises(ValueError):
                    check.match_clients(path, real)
        # Reusing a row cannot cover a missing client.
        rows = real.read_bytes().splitlines(keepends=True)
        path = self.folder / "duplicate.jsonl"
        path.write_bytes(b"".join(rows[:-1] + rows[:1]))
        with self.assertRaises(ValueError):
            check.match_clients(commands, path)

    def test_review_patch_is_exact(self):
        # Copy the reports only. No access to executable or checkout state is needed.
        from shutil import copytree
        for name in ("platforms", "offline", "lanes", "cli"):
            dest = self.folder / name
            if name in ("offline", "lanes"):
                copytree(check.LAB / name, dest)
            else:
                dest.mkdir()
                file = "mcp.jsonl" if name == "cli" else "builds.jsonl"
                (dest / file).write_bytes((check.LAB / name / file).read_bytes())
        # This relocated archive must use its original checker. An arbitrary copy
        # is otherwise checked against the current development build.
        for driver, name in ((check.audit_offline, "offline"), (check.check_addon_repair, "offline"),
                             (check.audit_lanes, "lanes")):
            self.enterContext(mock.patch.object(driver, "LAB", (self.folder / name).resolve()))
        binary = check.audit_offline.binary_id(self.folder / "offline", None)
        self.assertEqual(check.functional(self.folder, binary)["checkout"]["human_review"], "pending")
        patch = self.folder / "offline/checkout.patch"
        patch.write_bytes(patch.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "review patch"):
            check.functional(self.folder, binary)

    def test_code_mode_header(self):
        path = check.LAB / "terminal/code-mode.jsonl"
        capture = check.header(path)
        binary = capture["binary"]["sha256"]
        samples = check.code_mode(path, binary)
        self.assertEqual([samples[k]["decisions"] for k in ("ordinary", "code")], [3, 2])
        capture["pairs"] = 99
        bad = self.folder / "code.jsonl"
        bad.write_text(json.dumps(capture) + "\n")
        with self.assertRaisesRegex(ValueError, "trial count"):
            check.code_mode(bad, binary)

    def test_home_uses_same_nearest_rank_data(self):
        data = dict(bh=dict(trial=[991234] * 50 + [3234567] * 50, memory=[768] * 50 + [2222] * 50,
                            revision="abcd123"))
        page = site.TARGET.with_name("index.html").read_text(encoding="utf-8")
        html = site.landing(data, page)
        self.assertIn('data-measure="time">0.99</span> <small>ms</small>', html)
        self.assertIn('data-measure="pss">0.75</span> <small>MiB</small>', html)
        self.assertIn('data-measure="revision">abcd123</code>', html)
        self.assertEqual(site.landing(data, html), html)
        for broken in (html + html, html.replace('data-measure="time"', "")):
            with self.assertRaises(ValueError):
                site.landing(data, broken)

    def test_pss_gap_is_visible_and_never_substituted(self):
        # A missing helper sample can neither be zero nor disappear into a
        # percentile calculated from a smaller set of launches.
        from unittest.mock import patch
        h = dict(cycles=100, binaries={}, versions={}, markers={}, environment={}, host={})
        view = dict(metrics=[], tools=[dict(id=name, series={}) for name in ("full", "gap")])
        records = [dict(cycle=i, arm=name, pss=dict(pss_kib=None if i == 50 and name == "gap" else 1024))
                   for i in range(1, 101) for name in ("full", "gap")]
        stats = {name: dict(complete=name == "full", missing=n, sampled=100 - n,
                            pss_kib=dict(n=100 - n, p50=1024, p95=1024)) for name, n in (("full", 0), ("gap", 1))}
        with (patch.object(site.bench_first_screen, "audit_pss", return_value=(h, stats)),
              patch.object(site, "same_tools")):
            site.add_screen_memory(None, view, h, None, lambda _: [h, *records, {}])
            self.assertEqual(view["tools"][0]["series"]["pss_kib"], [1024] * 100)
            self.assertIsNone(view["tools"][1]["series"]["pss_kib"])
            self.assertEqual(view["tools"][1]["pssReason"], "99 of 100 sampled")
            with self.assertRaisesRegex(ValueError, "profiles differ"):
                site.add_screen_memory(None, view, dict(h, cycles=99), None, None)

    def test_guest_evidence_keeps_both_conditions(self):
        from shutil import copytree
        folder = self.folder / "guest"
        copytree(check.LAB / "guest", folder)
        outcomes = check.guest(self.folder)
        self.assertEqual(outcomes["quiet"]["typescript"], "passed")
        self.assertEqual(outcomes["compile_load"]["typescript"], "limit-exceeded")
        (folder / "compile-load.txt").write_bytes((folder / "quiet.txt").read_bytes())
        with self.assertRaisesRegex(ValueError, "Guest workload"):
            check.guest(self.folder)

    def test_file_headers_pin_cpu_and_driver(self):
        reference = check.header(check.LAB / "cli/commands.jsonl")
        for name, driver in (("find-128-1", site.bench_find_all), ("excerpts", site.bench_ranges)):
            profile = check.header(check.LAB / f"files/{name}.jsonl")
            site.file_profile(profile, reference, driver)
            for field in ("quota", "cpu", "script", "arch" if name.startswith("find") else "host"):
                with self.subTest(driver=name, field=field), self.assertRaises(ValueError):
                    site.file_profile(dict(profile, **{field: "other"}), reference, driver)

    def test_paced_retention_thresholds(self):
        from unittest.mock import patch
        path = self.folder / "header.jsonl"
        row = dict(binary="0" * 64, size_mib=4, cycles=204, interval_ms=300000, pages=3, page_bytes=12288,
                   script=check.sha(check.ROOT / "scripts/bench_churn.py"))
        path.write_text(json.dumps(row) + "\n")
        result = dict(sessions=10, total_pages=6120, pss_growth_kib=[2047] * 10, fds_growth=[0] * 10,
                      threads_growth=[0] * 10)
        with patch.object(check.check_churn, "audit", return_value=dict(complete=True, samples=[result])):
            self.assertIs(check.soak(path, row["binary"]), result)
            for field in ("pss_growth_kib", "fds_growth", "threads_growth"):
                result[field][0] += 1
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, "retention guard"):
                    check.soak(path, row["binary"])
                result[field][0] -= 1

    def test_paced_prefix_is_not_complete(self):
        path = self.folder / "early.jsonl"
        row = dict(binary="0" * 64, schema="bolt.terminal-churn/1", size_mib=4, cycles=204,
                   interval_ms=300000, pages=3, page_bytes=12288, warmups=5,
                   script=check.sha(check.ROOT / "scripts/bench_churn.py"))
        path.write_text(json.dumps(row) + "\n")
        with self.assertRaises(ValueError):
            check.soak(path, row["binary"])


if __name__ == "__main__":
    unittest.main()
