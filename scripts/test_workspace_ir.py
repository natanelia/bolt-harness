"""Release IR must be searchable even when code moves between workspace crates."""
import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from index_ir import index
from package import ROOT, TARGETS
from package_ir import check_manifest, local_indexes
from verify_release import check_index, check_tables


CORE = "modules/nymcode.nymcode_core-52ba6d.nymcode_core.d02a5c-cgu.0.rcgu.o.rcgu.ll"
CONTROLLER = {"nymcode.ll": dict(definitions=1)}
SPLIT = {**CONTROLLER, CORE: dict(definitions=1)}


class WorkspaceIr(unittest.TestCase):
    def test_older_release_without_the_core(self):
        lab = ROOT/"evidence/alpha6"
        header, *rows = map(json.loads, (lab/"platforms/builds.jsonl").read_bytes().splitlines())
        self.assertEqual(len(rows), len(TARGETS))
        for row in rows:
            raw = (lab/"ir"/(row["label"]+".json")).read_bytes()
            modules = check_manifest(header, row, raw)
            self.assertEqual(local_indexes(modules, False), {"bh.ll": "functions.tsv"})
            with self.assertRaises(ValueError):
                local_indexes(modules, True)

    def test_exactly_one_nonempty_core(self):
        self.assertEqual(local_indexes(SPLIT, True),
                         {"nymcode.ll": "functions.tsv", CORE: "core-functions.tsv"})
        with self.assertRaises(ValueError):
            local_indexes(SPLIT, False)
        for bad in (CONTROLLER, {**CONTROLLER, CORE: dict(definitions=0)},
                    {**SPLIT, CORE.replace("d02a5c", "abc"): dict(definitions=1)},
                    {**CONTROLLER, CORE.replace("cgu.0", "cgu.1"): dict(definitions=1)},
                    {**CONTROLLER, CORE.replace(".nymcode_core.d", ".other.d"): dict(definitions=1)}):
            with self.subTest(modules=bad), self.assertRaises(ValueError):
                local_indexes(bad, True)

    def test_both_tables_and_no_extras_per_target(self):
        expected = ["linux/functions.tsv", "linux/core-functions.tsv"]
        for entries in [expected, expected[:1], expected[1:], [*expected, "linux/extra.tsv"]]:
            with self.subTest(files=entries), zipfile.ZipFile(io.BytesIO(), "w") as bundle:
                for name in [*entries, "other/functions.tsv"]:
                    bundle.writestr(name, b"")
                if entries == expected:
                    self.assertEqual(check_tables(bundle, "linux", SPLIT, True), local_indexes(SPLIT, True))
                else:
                    with self.assertRaises(ValueError):
                        check_tables(bundle, "linux", SPLIT, True)

    def test_indexes_use_offsets_in_their_own_module(self):
        with tempfile.TemporaryDirectory() as tmp:
            controller = Path(tmp)/"nymcode.ll"
            core = Path(tmp)/"core.ll"
            controller.write_bytes(b"define i32 @one() {\n  ret i32 1\n}\n")
            core.write_bytes(b"; header\n\ndefine i32 @two() {\n  ret i32 2\n}\n")
            for src, other in ((controller, core), (core, controller)):
                with src.open("rb") as stream:
                    table = index(stream, 1)
                check_index(src, table, 1)
                with self.assertRaises(ValueError):
                    check_index(other, table, 1)


if __name__ == "__main__":
    unittest.main()
