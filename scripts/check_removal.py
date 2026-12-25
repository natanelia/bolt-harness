#!/usr/bin/env python3
"""Can an offline guest distinguish an explicitly removed file from an empty one?"""
import argparse
import json
from pathlib import Path
import tempfile

from check_regrade import invoke
from compare import require, sha, tree
from compare_task_launchers import check_trace


def fixture(root, language):
    repo = root / "project"
    repo.mkdir(mode=0o700)
    if language == "python":
        suffix = ".py"
        body = "import os\n\ndef installed(path):\n    return os.path.isfile(path)\n"
        old = "version = 1\n"
    else:
        suffix = ".js"
        body = ("import {existsSync} from 'node:fs';\n"
                "export function installed(path) { return existsSync(path); }\n")
        old = "export const version = 1;\n"
    entry, legacy, empty = [stem + suffix for stem in ("registry", "legacy", "empty")]
    for name, source in [(entry, body), (legacy, old), (empty, "")]:
        (repo / name).write_bytes(source.encode())
    contract = root / "checks.json"
    contract.write_text(json.dumps(dict(
        kind="function", entry=entry, function="installed",
        cases=[dict(name="retire legacy", args=[legacy], before=True, after=False),
               dict(name="keep empty", args=[empty], before=True, after=True)],
        structure=[dict(name="retired path", path=legacy, measure="presence", before=1, after=0),
                   dict(name="empty path", path=empty, measure="presence", before=1, after=1)]
    )))
    patch = root / "remove.patch"
    patch.write_bytes(f"--- a/{legacy}\n+++ /dev/null\n@@ -1 +0,0 @@\n-{old}".encode())
    choices = [dict(op="inspect", path=legacy),
               dict(op="change", base="r0", edits=[dict(span="s1", delete=True)])]
    base = ["--base", repo, "--read", entry, "--read", empty, "--delete", legacy,
            "--contract", contract, "--task-launcher", "--timeout", "240"]
    return repo, base, [("fix", ["fix", "Retire " + legacy, "--provider", "session"],
                         b"".join(json.dumps(c).encode()+b"\n" for c in choices)),
                        ("check", ["check", "--patch", patch], b"")]


def exercise(binary, folder, language):
    repo, base, routes = fixture(folder, language)
    original = tree(repo)
    first = None
    records = []
    for label, args, data in routes:
        events = invoke(binary, folder, label, args + base, data)
        end = events[-1]
        require(end["exit"] == 0 and end["status"] == "verified",
                f"{language} {label} did not verify: {end}")
        receipt = end["receipt"]
        usage = receipt["usage"]
        require(usage["checks"] == usage["guest_attempts"] == 2
                and usage["decisions"] == (2 if label == "fix" else 0)
                and usage["chatgpt_requests"] == usage["api_key_calls"] == usage["codex_invocations"] == 0
                and not receipt["host_changes"] and not receipt["unresolved_effects"], "Wrong effects")
        grades = [e["data"] for e in events if e.get("operation") == "evidence"]
        require([g["passed"] for g in grades] == [4, 4] and all(
            g["total"] == 4 and g["contract"] == receipt["contract"] and not g["skips"]
            and g["baseline"] == (i == 0) for i, g in enumerate(grades))
            and grades == [receipt["before"], receipt["after"]], "Wrong behavior or inventory")
        require(receipt["base"] != receipt["candidate"], "Patch had no effect")
        identity = {k: receipt[k] for k in ("base", "candidate", "patch_digest", "contract",
                                           "before", "after", "checker", "guest_profile", "runner")}
        if first is not None:
            require(first == identity, "Tool operation and external patch differ")
        first = identity

        def observe(op, *more):
            return invoke(binary, folder, label+"-"+op, [op, receipt["task"], *more])

        check_trace(receipt, observe("explain"), observe("recover"), "per_task", grades)
        require(observe("review")[-1]["receipt"] == receipt, "Review changed receipt")
        preview = observe("apply", "--preview")
        impact, = [e["data"] for e in preview if e.get("operation") == "impact"]
        require(preview[-1]["exit"] == 0 and impact["deleted"] == 1
                and len(impact["changed"]) == 1 and impact["changed"][0]["after"] is None
                and tree(repo) == original, "Unexpected project change or impact")
        print(language, label, "4/4 before and after", receipt["elapsed_us"], "us", flush=True)
        records.append(dict(route=label, elapsed_us=receipt["elapsed_us"], usage=usage,
                            first_eligible_us=receipt["first_eligible_us"],
                            guest=receipt["critical_path"]["guest_host_intervals"]))
    return dict(language=language, project=original, checked=first, outcomes=records)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("binary", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    binary = args.binary.resolve(strict=True)
    data = dict(schema="bolt.guest-removal/1", driver=sha(Path(__file__)), binary=sha(binary),
                cases=[])
    for language in ("python", "javascript"):
        with tempfile.TemporaryDirectory(prefix="bolt-removal-") as temp:
            data["cases"].append(exercise(binary, Path(temp), language))
    args.out.write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
