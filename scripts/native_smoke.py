#!/usr/bin/env python3
"""Run offline CLI checks on the current host without a Docker requirement."""
import argparse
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
        for lang, name in cases.items():
            run("fixture", "--language", lang, "--out", lang)
            view = work/lang/name
            initial = view.read_bytes()
            answer = run("ask", "--base", lang, "--path", name, "--query", "return",
                         "--query", "gone", "--limit", "1")["result"]
            if [q["matches"] for q in answer["results"]] != [1, 2]:
                raise RuntimeError("Literal search mismatch")
            task = run("fix", "--base", lang, "--timeout", "0", expected=3)
            stored = run("review", task["task"], expected=3)
            if stored["receipt"] != task["receipt"] or initial != view.read_bytes():
                raise RuntimeError("Receipt replay or source mismatch")
        if args.bundle:
            inspected = run("review", "--bundle", args.bundle.resolve(strict=True))
            if inspected["status"] != "answered" or inspected["result"]["authenticated"]:
                raise RuntimeError("Imported evidence was upgraded to local verification")
        print(json.dumps(dict(version=profile["version"], host=profile["host"],
                              os=platform.system(), release=platform.release(), arch=platform.machine(),
                              fixture_languages=list(cases), portable_review=bool(args.bundle),
                              guest_exercised=False, passed=True), indent=2))


if __name__ == "__main__":
    main()
