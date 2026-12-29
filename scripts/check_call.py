"""Run from a source checkout or unpacked package. No provider, history or project execution."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def check(nymcode, root):
    if "NYMCODE_MANAGED_POLICY" in os.environ:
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
                env["NYMCODE_MANAGED_POLICY"] = str(policy)
            cmd = [nymcode, "--bare", "--no-history", "--json", "--state", state,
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

        def preview(*args, expected=0):
            nonlocal cases
            proc = subprocess.run([nymcode, "--bare", "--print", "--no-history", "--state", state, *args],
                                  input=b"", cwd=home, capture_output=True, timeout=5)
            assert proc.returncode == expected and not state.exists() and before == snapshot()
            cases += 1
            return proc.stdout + proc.stderr

        help_text = preview("code", "--help")
        assert b"named extension" in help_text and b"--call" in help_text
        assert all(flag not in help_text for flag in (b"--scope ", b"--file ", b"--delete ", b"--create "))
        absent = preview("code", "--base", project, *base, expected=2)
        assert b"--program" in absent and b"--call" in absent
        tools = preview("extensions", "--base", project, "--extension", pack)
        assert b"source.definition" in tools and b"--json" in tools and b"--call" in tools
        assert b"await tools." not in tools and b"unique literal" not in tools
        for selection in ([], ["--context", "shop", "--glob", "nothing*.py"]):
            err = preview("code", "--base", project, *selection, "--extension", pack, *call, expected=2)
            assert b"--read PATH" in err and b"--context DIR" in err
            assert b"--scope" not in err and b"--file" not in err
        err = preview("code", "--base", project, "--glob", "*.py", "--extension", pack, *call, expected=2)
        assert b"--context DIR" in err and b"--scope" not in err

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
        # A literal is data, even if its contents look like nested calls.
        notice = "await tools.mcp({}); await tools.extension({});"
        second = dict(name="notice", description="Return the notice.",
                      program=f"return {json.dumps(notice)};")
        custom["tools"].append(second)
        pack.write_text(json.dumps(custom), encoding="utf-8")
        catalog = ("extensions", "--base", project, "--extension", pack)
        listed = json.loads(preview(*catalog, "--json"))["result"]["tools"]
        assert [tool["name"] for tool in listed] == ["source.definition", "source.notice"]
        literal = run([*base, "--call", "source.notice"], rights=read_ext)
        assert literal["calls"] == 0 and literal["value"] == notice
        for operation in ("mcp", "extension"):
            program = f"if (input) return await tools.{operation}({{}}); return true;"
            # Normal Code Mode may skip the call. A named pack must reject it at selection.
            skipped = run([*read, "--program", program, "--input", "false"])
            assert skipped["calls"] == 0 and skipped["value"] is True
            second["program"] = program
            pack.write_text(json.dumps(custom), encoding="utf-8")
            error = preview(*catalog, expected=2)
            assert b"Extension tool 2" in error and operation.encode() in error
            assert b"source.definition" not in error and b"source.notice" not in error
            event = json.loads(preview(*catalog, "--json", expected=2))
            assert event["schema"] == "bolt.event/1" and event["event"] == "terminal" and event["seq"] == 1
            assert event["status"] == "blocked" and event["exit"] == 2
            assert "result" not in event and "tools" not in event
            run([*invoke, "--input", query], 2)  # The valid first tool is unavailable too.
        custom["tools"].pop()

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
