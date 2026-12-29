#!/usr/bin/env python3
"""Run offline CLI checks on the current host without a Docker requirement."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--bundle", type=Path, help="Optional export made by the matching build")
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    identity = hashlib.sha256(binary.read_bytes()).hexdigest()
    with tempfile.TemporaryDirectory(prefix="bolt-native-") as folder:
        work = Path(folder)

        def run(*command, expected=0):
            result = subprocess.run([binary, "--state", "state", "--json", *command],
                                    cwd=work, stdout=subprocess.PIPE, check=False, timeout=15)
            frames = [json.loads(line) for line in result.stdout.splitlines()]
            if (result.returncode != expected or not frames
                    or sum(m["event"] == "terminal" for m in frames) != 1
                    or frames[-1]["event"] != "terminal" or frames[-1]["exit"] != expected):
                raise RuntimeError(f"Unexpected result for {command}")
            return frames[-1]

        profile = run("doctor")["result"]
        if profile["network_probe"] or (work/"state").exists():
            raise RuntimeError("The local readiness check had a side effect.")
        cases = {"python": "graph.py", "javascript": "graph.js", "typescript": "graph.ts"}
        if not profile["static_preview"]:
            raise RuntimeError("Static preview is unavailable")
        for lang in cases:
            for key, expected in [("correct", 0), ("clear-all", 1), ("both-removed", 1)]:
                event = run("preview", "--language", lang, "--example", key)
                preview = event["result"]
                if (event["status"] != "answered" or "receipt" in event or preview["disagreements"] != expected
                    or preview["verification"] != "not_run" or preview["checks_run"] != 0
                    or preview["host_changes"] or (work/"state").exists()):
                    raise RuntimeError("Incorrect or stateful static preview")
        for lang, name in cases.items():
            run("fixture", "--language", lang, "--out", lang)
            view = work/lang/name
            initial = view.read_bytes()
            answer = run("ask", "--base", lang, "--path", name, "--query", "return",
                         "--query", "gone", "--limit", "1")["result"]
            if [q["matches"] for q in answer["results"]] != [1, 2]:
                raise RuntimeError("Literal search mismatch")
            view_id = run("preview", "--base", lang, "--patch", work/lang/"correct.patch")["result"]["candidate"]["revision"]
            blocked = run("check", "--base", lang, "--patch", work/lang/"both-removed.patch",
                          "--expected-revision", view_id, "--memory-mib", "128", expected=5)
            if blocked["receipt"]["usage"]["guest_attempts"]:
                raise RuntimeError("Changed candidate triggered execution")
            task = run("fix", "--base", lang, "--timeout", "0", expected=3)
            stored = run("review", task["task"], expected=3)
            if stored["receipt"] != task["receipt"] or initial != view.read_bytes():
                raise RuntimeError("Receipt replay or source mismatch")
        if args.bundle:
            inspected = run("review", "--bundle", args.bundle.resolve(strict=True))
            if inspected["status"] != "answered" or inspected["result"]["authenticated"]:
                raise RuntimeError("Imported evidence was upgraded to local verification")
        if hashlib.sha256(binary.read_bytes()).hexdigest() != identity:
            raise RuntimeError("The selected executable changed during testing")
        print(json.dumps(dict(schema="bolt.native/1", binary_sha256=identity, version=profile["version"], host=profile["host"],
                              os=platform.system(), release=platform.release(), arch=platform.machine(),
                              fixture_languages=list(cases), portable_review=bool(args.bundle), preview_cases=9,
                              changed_revision_cases=3,
                              guest_exercised=False, passed=True), indent=2))


if __name__ == "__main__":
    main()
