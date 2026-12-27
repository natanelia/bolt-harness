"""Check the opt-in CPU peer against the independently recorded local renderer."""
import contextlib
import io
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import test_local_layout_trial as run
from test_peer_prefix import fake_cpu, load_backend

peer = run.presentation.peer


class NativeLayout(unittest.TestCase):
    def setUp(self):
        setup = run.presentation.PresentationTests()
        setup.setUp()
        self.schema = setup.schema
        change = self.schema["properties"]["action"]["anyOf"][-1]
        change["properties"]["edits"] = {"items": {"properties": {"new": {}, "old": {}, "span": {}}}}
        self.seen, self.state = setup.seen, setup.state

    def prompt(self, **update):
        return "First instruction.\n" + json.dumps(dict(self.state, **update)) + "\n"

    def test_flag_is_gguf_only_and_requires_the_tested_binding(self):
        with patch.object(sys, "argv", ["peer.py", "unused", "--fixture", "--memory-mib", "128",
                                        "--action-layout"]), contextlib.redirect_stderr(io.StringIO()) as errors:
            with self.assertRaises(SystemExit):
                peer.main()
        self.assertIn("--action-layout requires --gguf", errors.getvalue())
        for flag in ("version", "gpu"):
            binding = fake_cpu()
            if flag == "version":
                binding.__version__ = "0.3.20"
            else:
                binding.llama_supports_gpu_offload = lambda: True
            with self.assertRaisesRegex(SystemExit, "CPU"):
                load_backend(binding, action_layout=True)

    def test_same_prompts_field_order_and_full_schema_as_pilot(self):
        original = json.dumps(self.schema)
        variants = [dict(), dict(recent=[self.seen]), dict(mode="fix", recent=[self.seen]),
                    dict(mode="ask", continued=True), dict(mode="chat"), dict(advice={"action": "stop"}),
                    dict(permissions={"project_edits": True}), dict(files=[]), dict(recent=[self.seen], base="r7")]
        for i, update in enumerate(variants):
            with self.subTest(update=update):
                prompt = self.prompt(**update)
                schema = peer.operation_first(self.schema)
                expected = run.presentation.layout(prompt, schema)
                rendered, shape = peer.render_action_layout(prompt, schema)
                self.assertEqual(rendered, expected[0])
                self.assertEqual(rendered.startswith(prompt) and len(rendered) > len(prompt), i < 3)
                self.assertEqual(shape, self.schema)
                self.assertEqual(json.dumps(shape), json.dumps(expected[1]))
                self.assertEqual(original, json.dumps(self.schema))

    def test_no_reuse_native_reports_and_sampled_answer_are_exact(self):
        binding = fake_cpu()
        model_type = binding.Llama
        loaded = []

        class Model(model_type):
            def __init__(self, **kwargs):
                super().__init__(**kwargs)
                loaded.append(self)

        binding.Llama = Model
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, llama_cpp=binding):
            source = Path(tmp)/"synthetic.gguf"
            source.write_bytes(b"synthetic")
            _, decide = peer.llama_backend(source, 1, action_layout=True)
        prompt = self.prompt(recent=[self.seen])
        action = dict(op="finish", refs=["s9"], answer="'literal'\n")
        model, = loaded
        model.body = json.dumps(dict(action=action))
        result = decide(dict(prompt=prompt, response_schema=self.schema, max_tokens=64))
        self.assertEqual(result, dict(input_tokens=8, output_tokens=2, action=action))
        expected, shape = run.presentation.layout(prompt, peer.operation_first(self.schema))
        self.assertEqual(model.calls[0]["messages"], [dict(role="user", content=expected)])
        self.assertEqual(json.dumps(model.calls[0]["response_format"]["schema"]), json.dumps(shape))
        model.body = '{"action":{"op":"finish","answer":"first","answer":"second"}}'
        with self.assertRaises(ValueError):
            decide(dict(prompt=prompt, response_schema=self.schema, max_tokens=64))

    @unittest.skipUnless(sys.platform.startswith("linux"), "requires Linux peer identity")
    def test_prefix_slots_separate_renderings_and_processes(self):
        identity, cache = load_backend(fake_cpu(), action_layout=True)
        key, scope = secrets.token_bytes(32), secrets.token_hex(16)

        def cached(session, **state):
            request = dict(model=identity, prompt=self.prompt(**state), response_schema=self.schema,
                           cache_scope=scope, max_tokens=64)
            profile = dict(socket="/synthetic/profile", memory_mib=1024)
            return session.infer(request, lambda: None, os.getpid(), profile, key)["cached_input_tokens"]

        self.assertEqual(cached(cache), 0)
        self.assertEqual(cached(cache, recent=[self.seen]), 4)
        self.assertEqual(cached(cache, continued=True), 0)
        self.assertEqual(cached(cache), 0)
        self.assertEqual(cached(cache), 4)
        for flags in ({"op_first": True}, {"action_layout": True}, {}):
            _, other = load_backend(fake_cpu(), **flags)
            self.assertEqual(cached(other), 0)
            self.assertNotIn(scope, json.dumps(other.model.calls))


# New source and questions frozen before running the installed peer.
MATERIAL = dict(path="sensor.py", line=3, answer="Quartz",
                before="CHANNEL = 'Silver'\n\nSENSOR = 'Quartz'\nFALLBACK = 'Cedar'\n",
                after="CHANNEL = 'Silver'\n\nSENSOR = 'Ruby'\nFALLBACK = 'Cedar'\n",
                goals=dict(ask="Which material does SENSOR select?\n"
                               "Give the unquoted name only. Cite the line where SENSOR is set.",
                           fix="Switch the SENSOR from Quartz to Ruby. Preserve everything else."),
                checks={"kind": "text", "cases": [
                    dict(name="new", path="sensor.py", literal="Ruby", before=0, after=1),
                    dict(name="old", path="sensor.py", literal="Quartz", before=1, after=0),
                    dict(name="fallback", path="sensor.py", literal="FALLBACK = 'Cedar'", before=1, after=1)]})
FLAGS = ("--operation-first", "--action-layout")
PORT = HERE.parents[1]/"evidence/development/local-layout/port.jsonl"
PEER = "96046dc50f8ea22c65786933a64c50e5b9a010b8d4542b9ce05be8ffb97f07da"


def config():
    return dict(run.identity(), peer=PEER, fixtures=run.sha(run.encode(MATERIAL)), harness=run.lab.sha(HERE),
                blocks=FLAGS, order=("ask", "fix"))


def smoke(binary, model, out):
    import llama_cpp
    os.umask(0o077)
    binary, model = binary.resolve(strict=True), model.resolve(strict=True)
    settings = SimpleNamespace(python=Path(sys.executable), gguf=model, memory_mib=run.MEMORY, fixture=False,
                               threads=2, batch_tokens=512, sha256=run.MODEL, reuse_prefix=True)
    run.require(llama_cpp.__version__ == run.VERSION and run.lab.sha(binary) == run.BINARY
                and run.lab.sha(model) == run.MODEL and run.lab.sha(run.lab.PEER) == PEER, "Changed inputs")
    with out.open("xb") as stream:
        for flag in FLAGS:
            with tempfile.TemporaryDirectory() as tmp:
                env = dict(PATH="", HOME=tmp, TMPDIR=tmp, BOLT_LOCAL_SECRET=secrets.token_hex(32),
                           NO_COLOR="1", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="2")
                with run.lab.session(settings, Path(tmp), env, service=("-B", run.lab.PEER, flag)) as ready:
                    proc, profile, launch = ready
                    for task in ("ask", "fix"):
                        row = run.trial(binary, Path(tmp)/task, env, proc, profile, MATERIAL, task, "fresh")
                        record = dict(config=config(), row=row, flag=flag, startup_us=launch)
                        stream.write(run.encode(dict(record, checksum=run.sha(run.encode(record)))))
                        stream.flush()
                        os.fsync(stream.fileno())
                        run.lab.display(row)
    run.require(run.lab.sha(run.lab.PEER) == PEER, "Peer changed")


def audit(path):
    ids = set()
    with path.open("rb") as stream:
        for flag in FLAGS:
            for task in ("ask", "fix"):
                line = stream.readline(65537)
                record = json.loads(line)
                run.require(run.encode(record) == line and len(line) <= 65536, "Invalid record")
                checksum = record.pop("checksum")
                row = record["row"]
                run.require(run.sha(run.encode(record)) == checksum and record["flag"] == flag
                            and run.encode(record["config"]) == run.encode(config())
                            and row["id"] not in ids and row["task"] == task and row["mode"] == "fresh"
                            and record["startup_us"] > 0 and row["checker"] == run.CHECKER
                            and row["operations"] == [], "Different or missing trial")
                ids.add(row["id"])
                run.lab.audit_result(dict(config(), schema=run.lab.CURRENT), row)
                run.require(run.verdict(MATERIAL, row).items() <= row.items(), "Wrong independent grade")
        run.require(not stream.read(1), "Extra trial")


class Recorded(unittest.TestCase):
    def test_raw_peer_results(self):
        with patch("subprocess.Popen", side_effect=AssertionError("Unexpected process")):
            audit(PORT)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--smoke":
        smoke(*map(Path, sys.argv[2:]))
        audit(Path(sys.argv[4]))
    else:
        unittest.main()
