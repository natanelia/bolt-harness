"""Run from a source checkout or unpacked package. No provider, history or project execution."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def check(bh, root):
    if "BOLT_MANAGED_POLICY" in os.environ:
        raise SystemExit("Run in an isolated fixture environment without a managed policy.")
    if not __debug__:
        raise SystemExit("Run with assertions enabled.")
    with tempfile.TemporaryDirectory() as directory:
        home = Path(directory).resolve()
        project = home / "shop checkout"
        state = home / "state"
        shutil.copytree(root / "examples/checkout", project)
        pack = home / "source pack.json"
        shutil.copyfile(root / "examples/addons/source.json", pack)
        policy = home / "policy.json"
        policy_record = dict(schema="bolt.policy/1", version=1, expires_ms=4_000_000_000_000,
                             projects=[str(project)], require_contract=False,
                             seconds=40, memory_mib=800, max_edits=2, max_decisions=4)
        impl = "shop/pricing.py"
        test = "tests/test_checkout.py"
        source = project.joinpath(impl).read_text(encoding="utf-8").splitlines(keepends=True)

        def snapshot():
            return {p: (p.stat().st_mode, p.stat().st_mtime_ns, p.read_bytes())
                    for p in project.rglob("*") if p.is_file()}

        before = snapshot()
        read = ["--read", impl]
        base = [*read, "--extension", pack]
        call = ["--call", "source.definition"]
        invoke = [*base, *call]
        query = '{"query":"def invoice_total"}'
        wrap = 'return await tools.extension({name:"source.definition",input:input});'
        cases = 0

        def run(args, expected=0, rights=None):
            nonlocal cases
            env = os.environ.copy()
            if rights is not None:
                policy.write_text(json.dumps(dict(policy_record, allow=rights)), encoding="utf-8")
                env["BOLT_MANAGED_POLICY"] = str(policy)
            cmd = [bh, "--bare", "--no-history", "--json", "--state", state,
                   "code", "--base", project, *args]
            proc = subprocess.run(cmd, input=b"", cwd=home, capture_output=True, timeout=5, env=env)
            assert not proc.stderr and proc.returncode == expected, (cases + 1, proc)
            event = json.loads(proc.stdout)
            assert event["schema"] == "bolt.event/1" and event["seq"] == 1
            assert event["event"] == "terminal" and event["exit"] == expected
            assert not state.exists() and before == snapshot()
            cases += 1
            if expected == 0:
                assert event["status"] == "answered"
                assert event["result"]["advisory"] is True
                return event["result"]
            assert "result" not in event and b"def invoice_total(items," not in proc.stdout
            if expected == 2:
                assert event["status"] == "blocked"

        direct = run([*invoke, "--input", query])
        assert direct["tool"] == "extension" and direct["name"] == "source.definition"
        assert direct["calls"] == 2 and "code_mode" not in direct["addons"]
        line = direct["value"]
        assert line["start"] == 4 and line["end"] == 4 and line["text"] == source[3]
        assert line["path"] == impl and line["span"] == "s1" and not line["editable"]
        wrapped = run([*base, "--program", wrap, "--input", query])
        for field in ["revision", "value"]:
            assert wrapped[field] == direct[field]
        assert wrapped["calls"] == 3 and wrapped["addons"]["code_mode"] is True
        assert wrapped["addons"]["extensions"] == direct["addons"]["extensions"]
        assert run([*invoke, "--input", query.ljust(8192)]) == direct
        run([*invoke, "--input", query.ljust(8193)], 3)
        run([*invoke, "--input", '{"query":"bad","query":"def invoice_total"}'], 5)
        run([*invoke, "--input", '{"query":'], 5)
        run([*invoke, "--input", query, "--program", wrap], 2)
        run(base, 2)
        run([*read, *call], 2)
        run([*invoke, *call], 2)
        run([*invoke, "--extension", pack], 2)
        for name in ["", "definition", "source.", "source.unknown", "source.definition.extra",
                     "Source.definition", "other.definition", "source.definition()"]:
            run([*base, "--call", name, "--input", query], 2)
        for kind, path in [("--file", impl), ("--delete", impl), ("--scope", "shop"),
                           ("--create", "src/new.py")]:
            run([kind, path, "--extension", pack, *call, "--input", query], 2)
        read_ext = ["read", "extensions"]
        assert run([*invoke, "--input", query], rights=read_ext) == direct
        run([*base, "--program", wrap, "--input", query], 2, read_ext)
        assert run([*base, "--program", wrap, "--input", query],
                   rights=read_ext + ["code_mode"]) == wrapped
        for rights in [["read"], ["extensions"], ["read", "code_mode"], ["extensions", "code_mode"]]:
            run([*invoke, "--input", query], 2, rights)
        kit = root / "integrations/addons/review-tools/review.json"
        if kit.exists():
            pair = run([*base, "--read", test, "--extension", kit, "--call", "review.pair",
                        "--input", '{"first":"return max(","second":"invoice_total(cart, 3000), 550"}'],
                       rights=read_ext)
            assert pair["calls"] == 4
            assert [(v["path"], v["start"]) for v in pair["value"]["spans"]] == [(impl, 7), (test, 9)]
        custom = json.loads(pack.read_bytes())
        for program in ['return await tools.read({path:"tests/test_checkout.py"});',
                        "return await tools.mcp({});", "return await tools.extension({});"]:
            custom["tools"][0]["program"] = program
            pack.write_text(json.dumps(custom), encoding="utf-8")
            run(invoke, 2)
        print(f"Passed {cases} local-extension cases. Same source line, no changes or state.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    check(parser.parse_args().binary.resolve(strict=True), Path.cwd())
