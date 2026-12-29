#!/usr/bin/env python3
"""Exercise a trusted local nymcode executable without a model, network, guest or user project."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import tempfile


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def inspect(path):
    return {"op": "inspect", "path": path}


def edit(base, handle, old, new):
    return {"op": "change", "base": base, "edits": [{"span": handle, "old": old, "new": new}]}


def digest(domain, data):
    """Recompute the receipt's length-delimited identity from the original bytes."""
    h = hashlib.sha256()
    for part in (domain.encode(), data):
        h.update(len(part).to_bytes(8, "little"))
        h.update(part)
    return h.hexdigest()


def check_addons(root, original, run):
    # Keep both selections external. Use explicit bytes even on Windows.
    folder = root/"approved inputs"
    folder.mkdir()
    skill, pack = folder/"SKILL.md", folder/"source.json"
    advice = "Check the approved spelling and preserve the following line.\n"
    doc = ("---\nname: review-colours\ndescription: Review colour names.\n---\n" + advice).encode()
    tool = {"name": "definition", "description": "Read the one line matching the supplied query.",
            "program": 'const r = await tools.search({query:input.query}); '
                       'if (r.truncated || r.matches !== 1) { return r.matches; } '
                       'const h = r.hits[0]; return await tools.read({path:h.path,start:h.line,end:h.line});'}
    raw = json.dumps({"schema": "bolt.extension/1", "name": "source", "tools": [tool]}).encode()
    skill.write_bytes(doc)
    pack.write_bytes(raw)
    selection = ["--skill", skill, "--extension", pack]
    pins = dict(code_mode=True,
                skills=[dict(name="review-colours", bytes=len(doc), id=digest("bolt.skill/1", doc))],
                extensions=[dict(name="source", bytes=len(raw), id=digest("bolt.extension/1", raw))])
    preview = run("addon_preview", "answered", 0, ["skills", "--code-mode", *selection])["result"]
    public_tool = {"name": "source.definition", "description": tool["description"]}
    require(preview == {"addons": pins, "tools": [public_tool]}, "Unexpected add-on preview")

    # Send programs on stdin so native shells never need to quote nested JSON.
    ask = ["ask", "Locate both lines", "--provider", "session", "--read", "names.ts", *selection]
    code = dict(op="run", name="code",
                input='return await tools.extension({name:"source.definition",input:{query:"Grey"}});')
    direct = dict(op="run", name="extension",
                  input=json.dumps({"name": "source.definition", "input": {"query": "keep"}}))
    finish = dict(op="finish", answer="Both lines are in names.ts.", refs=["s1", "s2"])
    events = run("addon_session", "answered", 0, [*ask, "--code-mode"], [code, direct, finish], stream=True)
    decisions = [e for e in events if e["event"] == "decision_required"]
    results = [e["result"] for e in events if e["event"] == "observation"]
    receipt = events[-1]["receipt"]
    require(len(decisions) == 3 and decisions[0]["skills"]["documents"][0]["body"] == advice
            and all("skills" not in e for e in decisions[1:]) and receipt["addons"] == pins
            and advice.strip() not in json.dumps(receipt), "Skill advice or binding changed")
    lines = original.splitlines(keepends=True)
    require(receipt["host_changes"] is False and receipt["usage"]["decisions"] == 3
            and len(lines) == len(results) == len(receipt["references"]) == 2, "Unexpected add-on session")
    start = 0
    for i, (line, result, ref) in enumerate(zip(lines, results, receipt["references"])):
        value = result["value"]
        # The wrapper adds one call to extension -> search -> read.
        expected = (("code", 3), ("extension", 2))[i]
        require(result["advisory"] is True and (result["tool"], result["calls"]) == expected
                and value["editable"] is False and value["path"] == "names.ts"
                and value["span"] == f"s{i+1}" and value["text"].encode() == line
                and ref["path"] == "names.ts" and ref["line"] == i+1 and ref["from"] == start
                and ref["to"] == start + len(line) and ref["content"] == digest("bolt.span/1", line)
                and ref["revision"] == receipt["base"], "Incorrect extension call or CRLF citation")
        start += len(line)
    denied = run("deny_unselected_code", "blocked", 2, ask, [code], stream=True)
    require(sum(e["event"] == "decision_required" for e in denied) == 1
            and not any(e["event"] == "observation" for e in denied)
            and denied[-1]["receipt"]["references"] == [], "Extension enabled unselected Code Mode")


TARGETS = {
    "linux-x86_64": ("linux-x86_64",),
    "linux-arm64": ("linux-aarch64",),
    "windows-x86_64": ("windows-x86_64",),
    "windows-arm64": ("windows-aarch64",),
    "macos-universal": ("macos-x86_64", "macos-aarch64"),
}


def binary_id(binary):
    with binary.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def package(binary, path):
    """Check the selected executable before running it. Trust comes from the archive's provenance."""
    def unique(items):
        fields = dict(items)
        require(len(fields) == len(items), "Duplicate BUILD.json field")
        return fields

    with path.open("rb") as stream:
        data = stream.read(65537)
    require(len(data) <= 65536, "Oversized BUILD.json")
    build = json.loads(data, object_pairs_hook=unique)
    require(isinstance(build, dict) and build.get("schema") == "bolt.distribution/1"
            and type(build.get("checkpoint")) is bool and isinstance(build.get("version"), str)
            and build["version"] and isinstance(build.get("executables"), dict)
            and build["executables"].keys() == TARGETS.keys()
            and isinstance(build.get("checker"), str) and re.fullmatch("[a-f0-9]{64}", build["checker"]),
            "Expected a NymCode distribution BUILD.json")
    sha = binary_id(binary)
    size = binary.stat().st_size
    labels = [label for label, item in build["executables"].items()
              if isinstance(item, dict) and type(item.get("bytes")) is int
              and item["bytes"] == size > 0 and item.get("sha256") == sha]
    require(len(labels) == 1, "Executable does not match exactly one BUILD.json entry")
    return build, labels[0], sha


def check_profile(doctor, build, label):
    # Target metadata cannot tell whether the process is running under translation.
    require(doctor["host"] in TARGETS[label] and doctor["version"] == build["version"],
            "Doctor target or version differs from BUILD.json")
    profile = "linux-amd64/qemu-checkpoint/1" if build["checkpoint"] else "linux-amd64/qemu-project/1"
    require(doctor["guest_profile"] == profile and
            ("guest_image" not in build or doctor["image"] == build["guest_image"]),
            "Guest profile differs from BUILD.json")


def check_delivery(continued, focused, replayed, checker):
    fields = ("checker", "base", "contract", "candidate", "patch_digest", "before", "after")
    for phase, revision in (("before", "base"), ("after", "candidate")):
        grade = continued[phase]
        require(isinstance(grade, dict) and grade["revision"] == continued[revision]
                and grade["baseline"] is (phase == "before") and grade["contract"] == continued["contract"]
                and grade["passed"] == grade["total"] == 3 and grade["skips"] == 0
                and grade["failures"] == [] and not grade.get("not_run"),
                f"Missing required text checks {phase} the edit")
    require(continued["checker"] == checker
            and all(continued[k] == focused[k] == replayed[k] for k in fields)
            and replayed["usage"]["decisions"] == 0, "Private repair and independent replay differ")


def verify(binary, root, build_path=None):
    build = None
    initial = None
    if build_path is not None:
        build, label, initial = package(binary, build_path)
    state = root/"state"
    project = root/"working tree"
    project.mkdir()
    source = project/"names.ts"
    original = b'export const colour = "Grey";\r\n// keep working changes\r\n'
    source.write_bytes(original)
    cases = root/"cases.json"
    cases.write_text(json.dumps({"kind": "text", "cases": [
        {"name": "old spelling", "path": "names.ts", "literal": "Grey", "before": 1, "after": 0},
        {"name": "new spelling", "path": "names.ts", "literal": "Gray", "before": 0, "after": 1},
        {"name": "preserve", "path": "names.ts", "literal": "working changes", "before": 1, "after": 1},
    ]}), encoding="utf-8")
    passed = []

    def run(label, status, code, args, actions=(), *, stream=False):
        body = "".join(json.dumps(a)+"\n" for a in actions).encode()
        result = subprocess.run([binary, "--json", "--state", state, *args], input=body, cwd=project,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=40)
        events = [json.loads(line) for line in result.stdout.splitlines()]
        require(events and result.returncode == code and events[-1].get("exit") == code and
                events[-1].get("status") == status, f"{label} failed with exit {result.returncode}")
        require(all(e.get("schema") == "bolt.event/1" and e.get("seq") == i+1 and
                    (e["event"] == "terminal") == (i+1 == len(events)) for i, e in enumerate(events)),
                f"{label} returned an invalid stream")
        passed.append(label)
        return events if stream else events[-1]

    doctor = run("doctor", "answered", 0, ["doctor"])["result"]
    require(doctor["inference"] is False and doctor["host_apply"] is False, "Unexpected profile")
    require(doctor["chatgpt_direct"] and not doctor["codex_required"],"Unexpected CLI dependency")
    if build is not None:
        check_profile(doctor, build, label)
    # Redirected sign-in must fail before unlocking credentials or opening a browser.
    for kind,flags in (("browser", []), ("manual", ["--no-browser"])):
        denial = run("deny_redirected_"+kind, "blocked", 2, ["login", *flags])
        require(any(t in denial.get("reason","") for t in
                    ("interactive terminal", "disabled in CI")), "Unexpected sign-in denial")
    question = ["ask", "Locate the spelling", "--provider", "session", "--context", "."]
    answer = run("ask", "answered", 0, question, [inspect("names.ts"),
                 {"op": "finish", "answer": "In the colour constant.", "refs": ["s1"]}])
    require(answer["receipt"]["references"][0]["line"] == 1, "Missing citation")
    lookup = run("grouped_search", "answered", 0, [*question, "--max-decisions", "2"],
                 [{"op":"inspect", "queries":["Grey","absent","working changes","colour"], "include_line":True},
                  {"op":"finish", "answer":"The spelling is on line one. Existing changes are on line two.",
                   "refs":["s1","s2"]}])["receipt"]
    require([ref["line"] for ref in lookup["references"]] == [1,2] and
            lookup["usage"]["decisions"] == 2, "Grouped citations differ")
    check_addons(root, original, run)
    scope = ["--file", "names.ts", "--contract", cases]
    fix = ["fix", "Use Gray", "--provider", "session", *scope]
    failed = run("reject_wrong_edit", "failed", 1, [*fix, "--max-edits", "1"],
                 [inspect("names.ts"), edit("r0", "s1", "Grey", "Red")])
    fixed = run("continue", "verified", 0, [*fix, "--from", failed["task"]],
                [inspect("names.ts"), edit("r1", "s1", "Red", "Gray")])
    receipt = fixed["receipt"]
    require(receipt["parent"]["task"] == failed["task"] and receipt["usage"]["checks"] == 3
            and receipt["usage"]["codex_invocations"] == 0, "Unexpected task lineage")
    focused = run("focused_repair", "verified", 0, [*fix, "--focus", "names.ts", "--max-decisions", "1"],
                  [edit("r0", "s1", "Grey", "Gray")])["receipt"]
    require(focused["usage"]["checks"] == 2 and focused["usage"]["decisions"] == 1,
            "Unexpected focused repair work")
    run("review", "verified", 0, ["review", fixed["task"]])
    out = root/"export"
    run("export", "answered", 0, ["export", fixed["task"], "--out", out])
    require((out/"COMPLETE").is_file(), "Incomplete export")
    independent = run("independent_check", "verified", 0,
                      ["check", *scope, "--patch", out/"change.patch", "--expected-revision", receipt["candidate"]])
    check_delivery(receipt, focused, independent["receipt"], build["checker"] if build else receipt["checker"])
    run("deny_traversal", "blocked", 2, ["ask", "read", "--file", "../cases.json", "--provider", "session"])
    require(list(project.iterdir()) == [source] and source.read_bytes() == original, "Checkout changed")
    passed.append("checkout_unchanged")
    source.write_bytes(original+b"// subsequent work\r\n")
    run("stale_review", "stale", 5, ["review", fixed["task"]])
    run("stale_export", "stale", 5, ["export", fixed["task"], "--out", root/"stale"])
    require(not (root/"stale").exists(), "Unexpected stale artifact")
    final = binary_id(binary)
    require(build is None or initial == final, "Executable changed during host check")
    return {"schema": "bolt.host-check/1", "host": platform.system(), "machine": platform.machine(),
            "os_release": platform.release(), "binary_sha256": final,
            "bh_version": doctor["version"], "bh_target": doctor["host"], "passed": passed,
            "scope": "local CLI and text contracts only", "inference": False, "guest": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="Path to the trusted nymcode or nymcode.exe")
    parser.add_argument("--build", type=Path,
                        help="Check the executable and receipts against a trusted package BUILD.json")
    parser.add_argument("--out", type=Path, help="Optional fresh report path")
    args = parser.parse_args()
    try:
        binary = args.binary.resolve(strict=True)
        require(binary.is_file() and os.access(binary, os.X_OK), "Expected a runnable file")
        with tempfile.TemporaryDirectory(prefix="nymcode-host-") as tmp:
            report = verify(binary, Path(tmp), args.build)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        parser.error(f"Host check failed. {exc}")
    data = json.dumps(report, indent=2, sort_keys=True)
    print(data)
    if args.out:
        with args.out.open("x", encoding="utf-8", newline="\n") as f:
            f.write(data+"\n")


if __name__ == "__main__":
    main()
