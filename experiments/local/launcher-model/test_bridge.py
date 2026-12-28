"""Check representative projection and cache transitions with synthetic frames and a fake CPU."""
from copy import deepcopy
import hashlib
from itertools import product
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT/"scripts"))
import test_peer_prefix as simulated
from test_local_chat import app
peer = simulated.peer

LIVE = json.loads((HERE.parent/"sandbox-actions/frames.json").read_bytes())
SCHEMAS = [LIVE["schema"], json.loads((HERE.parent/"action-bounds/controller.json").read_bytes())]
RIGHTS = ("r", "ask", "s", "y", "f")
VIEWS = ("empty", "read", "editable", "spent")
SCOPE = "e"*32
BODY = b"synthetic file, never evaluated"
MODEL = hashlib.sha256(BODY).hexdigest()
OPS = {"inspect", "edit", "required", "guest", "host"}


def request(r, view, schema, shape="known"):
    permissions = dict(live=r in ("ask", "s", "f"), host_commands=r == "f", project_edits=r == "y")
    if r in ("s", "ask"):
        permissions.update(sandboxed=True, private_edits=r == "s")
    # The read-only row intentionally has an editable but unopened second path.
    # An opened non-editable file and a different editable file cannot authorize a draft.
    files = [dict(path="open.py", opened=view != "empty", editable=view in ("editable", "spent")),
             dict(path="closed.py", opened=False, editable=True)]
    state = dict(mode="ask" if r in ("r", "ask") else "chat", permissions=permissions,
                 remaining_edits=int(view != "spent"), files=files, recent=[])
    offer = deepcopy(schema)
    if shape == "addons":
        state["addons"] = []
    if shape == "unknown":
        offer["future"] = "test"
    return dict(prompt="Approved example\n" + json.dumps(state) + "\n", response_schema=offer,
                cache_scope=SCOPE, model=MODEL, max_tokens=4096)


def classes(schema):
    operations = set()
    for b in schema["properties"]["action"]["anyOf"]:
        props = b["properties"]
        op, = props["op"]["enum"]
        if op in ("finish", "discover"):
            continue
        if op == "run":
            name, = props["name"]["enum"]
            operations.add("guest" if name == "sandbox" else name)
        else:
            operations.add("edit" if op == "change" else op)
    return operations


def expected(r, view, shape):
    if r in ("y", "f") or shape != "known":
        return OPS
    if r != "s":
        return {"inspect"}
    return {"empty": {"inspect"}, "editable": {"inspect", "edit", "guest"},
            "spent": {"inspect", "guest"}, "read": {"inspect", "guest"}}[view]


@unittest.skipUnless(sys.platform == "linux", "Linux CPU bridge")
class LocalProjection(unittest.TestCase):
    def test_menu(self):
        count = 0
        for raw, guided, r, view, shape in product(SCHEMAS, (False, True), RIGHTS, VIEWS,
                                                   ("known", "unknown", "addons")):
            with self.subTest(right=r, view=view, shape=shape, guided=guided):
                req = request(r, view, raw, shape)
                original = deepcopy(req)
                actual = app.permitted(peer, req, guided)
                wanted = expected(r, view, shape)
                self.assertEqual(classes(actual["response_schema"]), wanted)
                self.assertEqual(actual is req, wanted == OPS)
                self.assertEqual(original, req)
                self.assertEqual(dict(actual, response_schema=raw), dict(req, response_schema=raw))
                count += 1
        self.assertEqual(count, 240)

    def test_activated_connection(self):
        for guided in (False, True):
            with self.subTest(guided=guided):
                self.exercise(guided)

    def exercise(self, guided):
        binding = simulated.fake_cpu()
        binding.ggml_abort_callback = lambda cb: cb
        binding.llama_set_abort_callback = lambda *_: None
        env = simulated.PrefixPeer()
        env.identity, env.key = MODEL, bytes(range(32))
        env.profile = dict(model_sha256=MODEL, memory_mib=4096, reuse_prefix=True, socket="/example/local")
        cfg = SimpleNamespace(threads=2, reuse_prefix=True, guided=guided)
        with tempfile.TemporaryDirectory() as scratch, patch.dict(sys.modules, llama_cpp=binding):
            path = Path(scratch)/"model"
            path.write_bytes(BODY)
            with path.open("rb") as saved:
                holder = app.LazyModel(peer, saved.fileno(), MODEL, cfg)
                env.cache = holder.cached()
                ask = request("r", "read", SCHEMAS[0])
                self.assertIsNone(env.send(request=ask, corrupt=True))
                self.assertIsNone(holder.backend)
                self.assertIsNone(env.cache.expiry)
                path.rename(path.with_name("original"))
                path.write_bytes(b"changed name binding")
                self.assertEqual(env.send(request=ask), 0)
                cache = holder.backend
                tag = cache.current
                self.assertIsNotNone(tag)
                # The fake cursor retains four of eight tokens. It cannot predict real hits.
                for right, view in product(RIGHTS, VIEWS):
                    req = request(right, view, SCHEMAS[0])
                    self.assertEqual(env.send(request=req), 4)
                    self.assertEqual(cache.current, tag)
                    self.assertIs(holder.backend, cache)
                    actual = cache.model.calls[-1]
                    self.assertEqual(actual["messages"], [dict(role="user", content=req["prompt"])])
                    self.assertEqual(classes(actual["response_format"]["schema"]), expected(right, view, "known"))

                changed = request("r", "read", SCHEMAS[1])
                self.assertEqual(env.send(request=changed), 0)
                self.assertNotEqual(cache.current, tag)
                changed["cache_scope"] = "c"*32
                prior = cache.current
                self.assertEqual(env.send(request=changed), 0)
                self.assertNotEqual(cache.current, prior)
                self.assertEqual(env.send(request=changed), 4)
                cache.expiry = 0
                self.assertEqual(env.send(request=changed), 0)
                self.assertIsNone(env.send(request=changed, corrupt=True))
                self.assertIsNone(cache.current)
                self.assertIsNone(env.cache.expiry)
                self.assertEqual(env.send(request=changed), 0)

    def test_sticky_load_failure(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(peer, "llama_backend") as loader:
            file = Path(tmp)/"model"
            file.write_bytes(b"incorrect")
            with file.open("rb") as fd:
                holder = app.LazyModel(peer, fd.fileno(), MODEL, None)
                with self.assertRaises(ValueError):
                    holder.load(lambda: None)
                file.write_bytes(BODY)
                self.assertEqual(app.identity(fd.fileno()), MODEL)
                with self.assertRaises(ValueError):
                    holder.load(lambda: None)
                loader.assert_not_called()


if __name__ == "__main__":
    unittest.main()
