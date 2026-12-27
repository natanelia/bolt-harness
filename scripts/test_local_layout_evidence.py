"""Independent negative controls for the recorded local rendering experiment."""
from copy import deepcopy
import json
import os
import secrets
import sys
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_local_layout_trial as run


HERE = Path(__file__).resolve()
ARCHIVE = HERE.parents[1]/"evidence/development/local-layout/pair.jsonl"


def reference(case, start, end):
    data = case["before"].encode()
    return {"path": case["path"], "revision": run.revision(case, "before", False),
            "line": 1 + data[:start].count(b"\n"), "from": start, "to": end,
            "content": run.digest(b"bolt.span/1", data[start:end])}


# Additional counterexample probe. Delimiters are explicitly part of the answer.
LITERAL = dict(path="places.py", before="DEFAULT = 'Perth'\nDEPOT = 'Lyon'\n",
               after="DEFAULT = 'Perth'\nDEPOT = 'Nice'\n", line=2, answer="'Lyon'",
               goals=dict(ask="What is the exact Python source literal assigned to DEPOT?\n"
                              "Include both single quotes. Return only that literal and cite its definition."),
               checks={})
QUOTES = ARCHIVE.with_name("literal.jsonl")


def literal_capture(binary, model, output):
    """One fresh read per arm. Use the exact same peer wrapper as the paired trials."""
    require = run.require
    binary, model = binary.resolve(strict=True), model.resolve(strict=True)
    require(run.lab.sha(binary) == run.BINARY and run.lab.sha(model) == run.MODEL
            and run.lab.sha(run.lab.PEER) == run.PEER, "Different experimental inputs")
    settings = SimpleNamespace(python=Path(sys.executable), gguf=model, memory_mib=run.MEMORY, fixture=False,
                               threads=2, batch_tokens=512, sha256=run.MODEL, operation_first=True, reuse_prefix=True)
    os.umask(0o077)
    with output.open("xb") as stream:
        for arm in ("layout", "control"):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                env = dict(PATH="", HOME=tmp, TMPDIR=tmp, BOLT_LOCAL_SECRET=secrets.token_hex(32),
                           NO_COLOR="1", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="2")
                with run.lab.session(settings, root, env, service=("-B", run.HERE, "--serve", arm)) as ready:
                    proc, profile, launch = ready
                    row = run.trial(binary, root/"0", env, proc, profile, LITERAL, "ask", "fresh")
                    row.update(arm=arm, startup_us=launch)
                    record = dict(test="explicit-quotes", config=run.identity(), case=run.sha(run.encode(LITERAL)),
                                  driver=run.lab.sha(HERE), row=row)
                    stream.write(run.encode(dict(record, checksum=run.sha(run.encode(record)))))
                    stream.flush()
                    os.fsync(stream.fileno())
                    run.check(row, LITERAL, arm)
                    run.lab.display(row)


def literal_audit(path):
    ids = set()
    with path.open("rb") as stream:
        for arm in ("layout", "control"):
            line = stream.readline(65537)
            record = json.loads(line)
            run.require(run.encode(record) == line and len(line) <= 65536, "Invalid record")
            checksum = record.pop("checksum")
            row = record["row"]
            run.require(run.sha(run.encode(record)) == checksum and record["test"] == "explicit-quotes"
                        and run.encode(record["config"]) == run.encode(run.identity())
                        and record["case"] == run.sha(run.encode(LITERAL))
                        and record["driver"] == run.lab.sha(HERE) and row["id"] not in ids
                        and (row["arm"], row["task"], row["mode"]) == (arm, "ask", "fresh")
                        and row["startup_us"] > 0, "Missing or altered boundary case")
            ids.add(row["id"])
            run.check(row, LITERAL, arm)
        run.require(not stream.read(1), "Extra trial")


class Grading(unittest.TestCase):
    def test_unquoted_value_and_a_current_citation_are_both_required(self):
        case = run.HOLDOUT
        data = case["before"].encode()
        start = data.index(b"\n") + 1
        end = data.index(b"\n", start)
        first = reference(case, 0, start)
        exact = reference(case, start, end)
        proof = dict(answer=run.sha(case["answer"].encode()), refs=[first], patch=run.sha(b""),
                     before=None, after=None)
        row = dict(proof=proof, task="ask", base=exact["revision"], status="answered")
        self.assertFalse(run.verdict(case, row)["cited"])
        proof["refs"] = [exact]
        self.assertTrue(run.lab.exact(dict(row, **run.verdict(case, row))))
        for wrong in ("'Oslo'", "Oslo.", "Dawn", "Oslo\n"):
            proof["answer"] = run.sha(wrong.encode())
            self.assertFalse(run.lab.exact(dict(row, **run.verdict(case, row))))
        for field, changed in (("content", "0"*64), ("revision", "0"*64), ("line", 1), ("path", "old.ts")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                run.citation(case, [dict(exact, **{field: changed})])

    def test_fixture_targets_are_independent(self):
        self.assertEqual(run.patch_for(run.DEV), run.lab.EXPECTED)
        self.assertNotEqual(run.HOLDOUT["path"], run.DEV["path"])
        self.assertNotEqual(run.HOLDOUT["answer"], run.DEV["answer"])
        self.assertIn("\n", run.HOLDOUT["goals"]["ask"])
        for case in run.CASES.values():
            self.assertEqual(len(case["checks"]["cases"]), 3)
            for key in ("before", "after"):
                for check in case["checks"]["cases"]:
                    self.assertEqual(case[key].count(check["literal"]), check[key])


class Recorded(unittest.TestCase):
    def test_no_inference_or_host_process_on_replay(self):
        with patch("subprocess.Popen", side_effect=AssertionError("Audit started a process")):
            rows = run.audit(ARCHIVE)
            literal_audit(QUOTES)
        self.assertEqual(len(rows), len(run.BLOCKS)*len(run.ORDER))
        for row in rows:
            self.assertEqual(row["usage"]["local_requests"], len([s for s in row["spans"] if s["op"] == "local"]))

    def test_tampering_fails_even_after_recomputing_record_hash(self):
        records = [json.loads(line) for line in ARCHIVE.read_bytes().splitlines()]
        controls = next(i for i, row in enumerate(records) if row.get("task") and row["arm"] == "control")
        question = next(i for i, row in enumerate(records) if row.get("cited") and row.get("correct_answer"))
        repair = next(i for i, row in enumerate(records) if row.get("exact_patch"))
        cases = (
            lambda seq: seq[0]["config"].update(layout="0"*64),
            lambda seq: seq[controls]["operations"][0].update(extra=50),
            lambda seq: seq[controls]["usage"].update(input_tokens=999),
            lambda seq: seq[controls].update(checkout_unchanged=False),
            lambda seq: seq[question]["proof"].update(answer=run.sha(b"quoted")),
            lambda seq: seq[question]["proof"]["refs"][0].update(content="b"*64),
            lambda seq: seq[repair]["proof"]["after"].update(skips=1),
            lambda seq: seq[repair]["proof"].update(patch=run.sha(b"incomplete")),
            lambda seq: seq[repair].update(candidate="a"*64),
            lambda seq: seq[-1].update(summary={}),
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"trial.jsonl"
            for change in cases:
                altered = deepcopy(records)
                change(altered)
                raw = b"".join(map(run.encode, altered[:-1]))
                altered[-1]["digest"] = run.sha(raw)
                path.write_bytes(raw + run.encode(altered[-1]))
                with self.subTest(line=change.__code__.co_firstlineno), self.assertRaises(ValueError):
                    run.audit(path)

    def test_truncation_and_extra_trials(self):
        data = ARCHIVE.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"corrupt.jsonl"
            for value in (data[:-1], data+b"\n", b"\n"+data):
                path.write_bytes(value)
                with self.assertRaises(ValueError):
                    run.audit(path)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--quote":
        literal_capture(*map(Path, sys.argv[2:]))
        literal_audit(Path(sys.argv[4]))
    else:
        unittest.main()
