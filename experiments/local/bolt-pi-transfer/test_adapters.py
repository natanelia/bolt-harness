"""Offline adapter tests. No CLI, PTY, model, package stage or network."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bolt
import pi as adapter
import transfer_pins as pins
import local_pi_transfer as historical_pi
import local_transfer as historical

pi = adapter.pi
ARCHIVE = pins.SCRIPTS.parent / "evidence/development/local-transfer"


def mock_receipt(driver, number, step):
    """Tiny synthetic positive control, built from the public project bytes."""
    name, task, arm = step
    p = driver.project
    case = p.CASES[name]
    fix, guided = task == "fix", arm == "guided"
    original = case["files"]
    target = original[case["path"]].encode()
    line = target.splitlines(True)[case["line"]-1]
    start, end = p.revision(original, fix), p.revision(p.corrected(case), True)
    ref = dict(path=case["path"], line=case["line"], revision=start,
               content=p.digest(b"bolt.span/1", line), to=target.index(line)+len(line))
    ref["from"] = target.index(line)
    ops = ([] if guided else ["query-symbol"]) + (["change"] if fix else []) + ["finish"]
    actions = [dict(initial="e"*64 if not i else None, op=op, extra=0) for i, op in enumerate(ops)]
    limits = dict(p.LIMITS)
    if guided:
        limits["help_level"] = "guided"
        actions[0]["read"] = p.sha(line)
        for item in actions:
            item["bytes"] = 100
    row = dict(case=name, task=task, fixture=True, model=p.lab.FIXTURE, checker=p.CHECKER,
               status="partial" if fix else "answered", exit=5 if fix else 0, intent="chat" if fix else "ask",
               limits=limits, unresolved=0, id=f"{number:032x}", setup_us=1, elapsed_us=4, wall_us=6,
               base=start, project=end if fix else start, candidate=end if fix else None, scope=p.scope(case, fix),
               answer=p.sha(case["old"].encode()), refs=[] if fix else [ref], host_changes=fix, saved=fix,
               patch=p.sha(p.diff(case).encode() if fix else b""), backups=[p.sha(target)] if fix else [],
               local=[dict(complete=True, first_byte_us=1, us=1, tokens=dict(input=0, output=0)) for _ in ops],
               actions=actions, usage=dict(guest_attempts=0, checks=0, codex_invocations=0, bedrock_requests=None,
                   chatgpt_requests=0, api_key_calls=0, edits=int(fix), local_requests=len(ops),
                   reported_turns=len(ops), input_tokens=0, output_tokens=0))
    row["grade"] = p.grade(row)
    return dict(arm=arm, observation=row, peer_launch_us=1, total_us=10)


def mock_pi(name, task, form):
    case, fix = historical.CASES[name], task == "fix"
    calls, turns, seen = [], [], set()
    for index in range(4):
        action = pi.scripted(case, task, index)
        op, path = pi.worker.approved(action, case["files"], seen, fix, 0)
        call = dict(op=op, request_bytes=100, ack=op != "finish")
        calls.append(call)
        if path:
            call["path"] = path
            (seen.add if op == "read" else seen.remove)(path)
        turn = dict(operation=op, elapsed_us=1, prompt_bytes=100)
        if form == "tokenize":
            turn["prompt_tokens"] = 10
        turns.append(turn)
        if op == "finish":
            break
    row = dict(case=name, task=task, calls=calls, turns=turns, seen=sorted(seen), status="delivered",
               project=pi.worker.project(historical.corrected(case) if fix else case["files"]),
               exit=0, auxiliary=0, elapsed_us=15, wall_us=10, stderr_bytes=0, stdout_bytes=10, child_rss_kib=1,
               answer=pi.worker.proof(action["answer"]), refs=historical.sha(pi.pilot.encode(action["refs"])))
    row["grade"] = pi.grade(row)
    return row


class Adapters(unittest.TestCase):
    def setUp(self):
        for name in ("subprocess.Popen", "pty.openpty", "local.backend"):
            self.enterContext(patch(name, side_effect=AssertionError("Offline tests only")))

    def test_frozen_inputs_and_independent_schemas(self):
        for arm in bolt.ARMS:
            driver = bolt.protocol(arm)
            cfg = driver.config(False)
            self.assertEqual((cfg["binary"], cfg["checker"]), (bolt.EXE, bolt.CHECKER))
            self.assertEqual(cfg["limits"], historical.LIMITS)
            self.assertEqual(cfg["help_level"], "guided" if arm == "guided" else "auto")
            self.assertEqual((cfg["guide"], cfg["operation_first"]), (arm == "guided",)*2)
            self.assertFalse(driver.config(True)["guide"])
            self.assertEqual(driver.ORDER, tuple((*step, arm) for step in historical.TRIALS))
            self.assertEqual(driver.project.describe(dict(op="change", finish="done"), {}), "finish-change")
            for entry in (cfg, pi.identity("inference")):
                self.assertEqual((entry["model"], entry["peer"], entry["fixture"]), (pins.MODEL, pins.PEER, pins.FIXTURE))
                self.assertEqual((entry["cpu"], entry["threads"], entry["max_tokens"]), ([2, 3], 2, 4096))
                self.assertFalse(entry["reuse_prefix"])
            with self.assertRaises(ValueError):
                driver.audit(ARCHIVE/"scripted.jsonl")
        with self.assertRaises(ValueError):
            pi.audit(ARCHIVE/"pi-scripted.jsonl")
        self.assertIsNot(pi.bolt, historical)
        self.assertNotEqual(historical.PEER, pins.PEER)
        self.assertNotEqual(historical.EXE, bolt.EXE)
        self.assertEqual(len(historical.audit(ARCHIVE/"scripted.jsonl")), 8)

    def test_bolt_replay_rechecks_each_row_after_digest_rewrite(self):
        for arm in bolt.ARMS:
            driver = bolt.protocol(arm)
            rows = [mock_receipt(driver, i, step) for i, step in enumerate(driver.ORDER)]
            original = [dict(config=driver.config(True), started_ns=1), *rows,
                        dict(finished_ns=100_000, summary=driver.summary(rows))]
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp)/"unit.jsonl"

                def write(records):
                    data = b"".join(map(historical.wire, records[:-1]))
                    path.write_bytes(data + historical.wire(dict(records[-1], digest=historical.sha(data))))

                write(original)
                self.assertEqual(driver.audit(path, True), rows)
                self.assertEqual(driver.summary(rows)["exact_saves"], 4)
                with self.assertRaises(ValueError):
                    driver.audit(path, False)
                with self.assertRaises(ValueError):
                    bolt.protocol("guided" if arm == "default" else "default").audit(path)
                for alter in (
                    lambda data: data[0]["config"].update(guide=True),
                    lambda data: data[0]["config"].update(cpu=[0, 1]),
                    lambda data: data[1]["observation"].update(checker="0"*64),
                    lambda data: data[1]["observation"]["usage"].update(api_key_calls=1),
                    lambda data: data[1]["observation"]["actions"][0].update(extra=1),
                    lambda data: data[2]["observation"].update(backups=[]),
                    lambda data: data[2]["observation"].update(id=data[1]["observation"]["id"]),
                    lambda data: data[2].update(total_us=1),
                    lambda data: data[-1]["summary"].update(exact_answers=3),
                    lambda data: data.pop(2),
                ):
                    records = deepcopy(original)
                    alter(records)
                    write(records)
                    with self.subTest(arm=arm, line=alter.__code__.co_firstlineno), self.assertRaises(ValueError):
                        driver.audit(path)

    def test_bolt_peer_and_controller_flags_without_launching_either(self):
        for arm in bolt.ARMS:
            driver = bolt.protocol(arm)
            for scripted in (True, False):
                cfg = driver.config(scripted)
                args = SimpleNamespace(python=Path(sys.executable), fixture=scripted, gguf=Path("/unit.gguf"),
                                       **{k: cfg[k] for k in ("threads", "memory_mib", "batch_tokens", "operation_first")})
                with patch("subprocess.Popen", side_effect=OSError("stop")) as start, self.assertRaises(OSError):
                    driver.observe(None, args, *driver.ORDER[0])
                cmd = list(map(str, start.call_args.args[0]))
                self.assertEqual(cmd[1:6], ["-I", "-B", str(bolt.HERE), arm, "--serve"])
                env = start.call_args.kwargs["env"]
                self.assertEqual(set(env), {"PATH", "TMPDIR", "HOME", "BOLT_LOCAL_SECRET",
                                           "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"})
                self.assertEqual(env["PATH"], "")
                controller = driver.project.task_command("state", "profile")
                self.assertEqual("--help-level" in controller, arm == "guided")
                self.assertEqual(controller[controller.index("--provider")+1], "local")
                observed = []
                peer = SimpleNamespace(llama_backend=None, main=lambda: observed.extend(sys.argv))
                digest = driver.lab.sha
                def fake_model(path):
                    return pins.MODEL if path == args.gguf else digest(path)

                with patch.object(driver.lab, "sha", fake_model), patch.object(pins, "capture_host"), \
                     patch("os.sched_getaffinity", return_value={2, 3}), \
                     patch.dict(sys.modules, peer=peer), patch.object(sys, "argv", cmd[3:]):
                    bolt.main()
                self.assertEqual("--fixture" in observed, scripted)
                self.assertEqual("--gguf" in observed, not scripted)
                for flag in ("--operation-first", "--guide-actions"):
                    self.assertEqual(flag in observed, arm == "guided" and not scripted)
                self.assertFalse(set(observed) & {"--action-layout", "--reuse-prefix"})

    def test_pi_checks_all_forms_and_rejects_fabricated_usage_or_edits(self):
        for form in pi.FORMS:
            rows = historical_pi.audit(ARCHIVE/f"pi-{form}.jsonl", form)
            for row in rows:
                pi.validate_row(row, form)
        ask, fix, *_ = historical_pi.audit(ARCHIVE/"pi-tokenize.jsonl", "tokenize")
        for original, alter in (
            (ask, lambda row: row["turns"][0].update(output_tokens=1)),
            (ask, lambda row: row["calls"][0].update(op="bash")),
            (ask, lambda row: row.update(seen=[])),
            (fix, lambda row: row["calls"][2].update(path="archive.py")),
            (fix, lambda row: row["calls"][1].update(ack=False)),
            (fix, lambda row: row.update(project=ask["project"])),
        ):
            row = deepcopy(original)
            alter(row)
            with self.assertRaises(ValueError):
                pi.validate_row(row, "tokenize")
        with self.assertRaises(ValueError):
            pi.validate_row(ask, "inference")

    def test_pi_preflights_require_distinct_transcripts_in_the_original_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            for form in ("scripted", "tokenize"):
                path = Path(tmp)/form
                rows = [mock_pi(name, task, form) for name, task in historical.TRIALS]
                head = dict(config=pi.identity(form), setup_us=1)
                for sequence in (rows, rows[::-1]):
                    data = b"".join(map(historical.wire, [head, *sequence]))
                    path.write_bytes(data + historical.wire(dict(digest=historical.sha(data), exact=8)))
                    if sequence is rows:
                        self.assertEqual(adapter.audit(path, form), rows)
                        with self.assertRaises(ValueError):
                            adapter.audit(path, "inference")
                    else:
                        with self.assertRaises(ValueError):
                            adapter.audit(path, form)

    def test_pi_keeps_native_entry_point_and_bounded_namespace(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            entry = root/"pi"/pi.cli.PI
            entry.parent.mkdir(parents=True)
            entry.touch()
            node = root/"node"
            node.touch()
            with patch.object(pi, "NODE", node):
                for task in ("ask", "fix"):
                    cmd = list(map(str, pi.command(entry, root, task)))
                    self.assertEqual(cmd[-2:], ["/app/node", "/pi/" + pi.cli.PI.as_posix()])
                    self.assertTrue({"--unshare-all", "--cap-drop", "ALL", "--clearenv", "--new-session",
                                     "--die-with-parent", "PI_OFFLINE", "PI_SKIP_VERSION_CHECK"} <= set(cmd))
                    self.assertFalse({"--share-net", "--bind", "--dev-bind", "/bin/sh", "/usr/bin/cat"} & set(cmd))
                    i = cmd.index("/work")
                    if task == "ask":
                        self.assertEqual(cmd[i-2:i], ["--ro-bind", str(root/"project")])
                    else:
                        self.assertEqual(cmd[i-3:i], ["--size", "1048576", "--tmpfs"])


if __name__ == "__main__":
    unittest.main()
