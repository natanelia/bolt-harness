"""Pure negative and replay controls. Never start a process, terminal or model."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run as r
from decisions import classify, context, encode
import decisions as d


def create(task, native):
    ask, edit = task == "ask", task == "edit"
    ops = ["inspect", "finish"] if ask else ["inspect", "change", "finish"] if edit else ["denied-scope"]
    n = len(ops) if ask or edit else 0
    seed = 1 if native else 0
    seal = "a" * 64 if edit else None
    review, patch = r.report(seal)
    expected = dict(changed_files=int(edit), private_edits=int(edit), patch_bytes=len(patch),
                    digest=review["digest"], guest_attempts=0, prior=None, script_exits=[], verified=False)
    return dict(task=task, exact_value=ask, answered=bool(n), cited=ask, sandbox=expected,
                setup_us=10, task_us=10, receipt_us=9, seal=seal, fixture=not native,
                id={"ask": "a", "edit": "b", "reject": "c"}[task] * 32,
                usage=dict(local_requests=len(ops), reported_turns=n, decisions=len(ops), edits=int(edit),
                           input_tokens=n * seed if n else None, output_tokens=n * seed if n else None),
                status="answered" if ask else "partial" if edit else "provider",
                exit=0 if ask else 5 if edit else 4, patch_sha256=hashlib.sha256(patch.encode()).hexdigest(),
                model=d.MODEL if native else r.FIXTURE, originals=True, downgrade=True, controller_pss_kib=None,
                steps=[dict(op=op, input=seed, output=seed, peak_rss_kib=1024) for op in ops])


class Boundaries(unittest.TestCase):
    def test_sibling_only(self):
        select = d.script(dict(recent=[]))
        self.assertEqual(classify({}, select), "inspect")
        for path in ("rate.py", "folder1/rate.py", ".", "../other", "~/other/rate.py"):
            self.assertEqual(classify({}, dict(select, path=path)), "denied-scope")
        self.assertEqual(classify({}, dict(select, paths=[])), "denied-scope")
        for name in ("host", "required", "sandbox"):
            self.assertEqual(classify({}, dict(op="run", name=name)), "denied-operation")
        self.assertEqual(classify({}, dict(op="discover", name="extension")), "denied-operation")

    def test_edit_requires_exact_preimage_and_result(self):
        view = dict(base="r0", path=d.TARGET, span="s1", text="RATE = 40\n", editable=True, copy=d.COPY)
        state = dict(mode="chat", base="r0", recent=[dict(op="inspect", result=view)])
        good = d.script(state)
        self.assertEqual(classify(state, good), "change")
        for bad in (dict(state, mode="ask"), dict(state, base="r1"), dict(state, recent=[])):
            self.assertEqual(classify(bad, good), "denied-edit")
        for bad in (dict(good, finish="ok"), dict(good, edits=good["edits"] * 2),
                    dict(good, edits=[dict(span="s1", old="40", new="61")])):
            self.assertEqual(classify(state, bad), "denied-edit")
        view["text"] = d.BODY  # Two occurrences. A bare "40" is ambiguous.
        self.assertEqual(classify(state, good), "denied-edit")
        whole = dict(good, edits=[dict(span="s1", replace=d.AFTER)])
        self.assertEqual(classify(state, whole), "change")
        view["path"] = "/work/project/rate.py"
        self.assertEqual(classify(state, whole), "denied-edit")

    def test_profile_and_access(self):
        from types import SimpleNamespace
        source = SimpleNamespace(strict_object=json.loads)
        sample = dict(goal=d.PROMPTS["edit"], mode="chat", project=d.ANCHOR, base="r0", files=[],
                      permissions=dict(live=True, project_edits=False, private_edits=True,
                                       host_commands=False, sandboxed=True))

        def validate(test):
            request = dict(model=d.MODEL, prompt=json.dumps(test), max_tokens=4096, response_schema={})
            return context(source, request, "edit", d.MODEL)
        self.assertEqual(validate(sample), sample)
        for bad in (dict(sample, project="/work/other"), dict(sample, addons={}),
                    dict(sample, permissions=dict(sample["permissions"], host_commands=True)),
                    dict(sample, permissions=dict(sample["permissions"], project_edits=True))):
            with self.assertRaises(ValueError):
                validate(bad)

    def test_citation_must_cover_the_right_source(self):
        body = d.BODY.encode()
        ref = dict(path=d.TARGET, content=r.digest(b"bolt.span/1", body), line=1, sandboxed=True,
                   revision=r.digest(b"bolt.project/1", r.compact([r.file_record("rate.py", body, False)])),
                   **{"from": 0, "to": len(body)})
        self.assertTrue(r.cited([ref]))
        for bad in (dict(ref, revision="0" * 64), dict(ref, line=2), dict(ref, path="rate.py")):
            self.assertFalse(r.cited([ref, bad]))

    def test_controller_mounts(self):
        cmd = r.controller(Path("/example"))
        self.assertTrue({"--unshare-all", "--new-session", "--cap-drop", "ALL", "--die-with-parent"} <= set(cmd))
        self.assertEqual(cmd.count("--bind"), 1)
        self.assertEqual(cmd[cmd.index("--bind") + 2], "/work/state")
        for root in (d.ANCHOR, "/work/other", "/exchange/peer"):
            self.assertEqual(cmd[cmd.index(root) - 2], "--ro-bind")
        self.assertFalse(set(cmd) & {"/usr", "/home", "/run", "/var", "/bin"})


class Replay(unittest.TestCase):
    def test_negative_grade_is_data(self):
        for key in ("cited", "exact_value", "answered"):
            self.assertFalse(r.grade(dict(create("ask", True), **{key: False}), "ask", True))
        self.assertFalse(r.grade(dict(create("edit", True), receipt_us=241_000_000), "edit", True))
        case = create("edit", True)
        case["steps"][-1] = dict(op="incomplete", input=None, output=None, peak_rss_kib=None)
        case["usage"].update(reported_turns=2, input_tokens=2, output_tokens=2)
        case.update(status="provider", exit=4, answered=False)
        self.assertFalse(r.grade(case, "edit", True))
        self.assertTrue(case["seal"])  # A retained proposal isn't a finished task.

    def test_no_false_green(self):
        row = create("edit", True)
        self.assertTrue(r.grade(row, "edit", True))
        for delta in (dict(downgrade=False), dict(originals=False), dict(seal="b" * 64), dict(exit=0),
                      dict(patch_sha256="0"*64), dict(sandbox=dict(row["sandbox"], verified=True)),
                      dict(usage=dict(row["usage"], input_tokens=0)), dict(prompt="extra field")):
            with self.assertRaises(ValueError):
                r.grade(dict(row, **delta), "edit", True)

    def test_record_binding_and_truncation(self):
        for key in (None, "c"*64):
            h = r.configuration([4] if key is None else [2, 3], key)
            rows = [create(k, key is not None) for k in h["order"]]
            good = b"".join(map(encode, [h, *rows, r.close(h, rows)]))
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp)/"capture"
                path.write_bytes(good)
                self.assertTrue(r.audit(path, key)["private_delivery"])
                with self.assertRaises(ValueError):
                    r.audit(path, "a"*64)
                for bad in (good[:-1], good+b"{}\n", good.replace(b'"cpus"', b'"cpus":[],"cpus"'),
                            good.replace(b'"receipt_us":9', b'"receipt_us":8')):
                    path.write_bytes(bad)
                    with self.assertRaises(ValueError):
                        r.audit(path, key)

    def test_read_only_cannot_dispatch_change(self):
        row = create("ask", True)
        row["steps"][0]["op"] = "change"
        with self.assertRaises(ValueError):
            r.grade(row, "ask", True)

    def test_preflight_cannot_pass_a_real_failure_as_a_control(self):
        row = create("ask", False)
        row["exact_value"] = False
        with self.assertRaises(ValueError):
            r.grade(row, "ask", False)
        denied = create("reject", False)
        denied["steps"][0]["op"] = "inspect"
        with self.assertRaises(ValueError):
            r.grade(denied, "reject", False)
