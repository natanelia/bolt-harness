#!/usr/bin/env python3
"""Evaluate two explicit local presentations on twelve guided alpha.10 tasks, or replay the evidence."""
import argparse
from contextlib import contextmanager
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import re
import secrets
import sys
import tempfile
from unittest.mock import patch

HERE = Path(__file__).resolve()
LAB = HERE.parent
SCRIPTS = HERE.parents[3] / "scripts"
sys.path.insert(0, str(LAB))
from questions import CASES, ORDINARY_FIRST, responses
from worker import TRACE

PROTOCOL = SCRIPTS / "bench_release_decodes.py"
if hashlib.sha256(PROTOCOL.read_bytes()).hexdigest() != "741b3b793faf8c6b51b14cc74cf876252b2696fb959bb27bf0f6e877df97c20a":
    raise SystemExit("Unexpected reference driver")
spec = spec_from_file_location("_held_out_reference", PROTOCOL)
release = module_from_spec(spec)
spec.loader.exec_module(release)
driver = release.driver
p, lab, require, wire, config = driver.project, driver.lab, driver.require, driver.wire, driver.config
p.CASES = CASES
p.OPS += ("read", "search")
ARMS = ("guided", "candidate")
SCRIPT = tuple((name, case["kind"], "control") for name, case in CASES.items())
PAIRS = tuple((name, task, arm) for name, task, _ in SCRIPT
              for arm in (ARMS if name in ORDINARY_FIRST else ARMS[::-1]))
HEX = re.compile(r"[0-9a-f]{64}")


def cited(case, refs, revision):
    """Every citation must cover at least one required line, and the set must cover all of them."""
    lines = {case["line"]}
    if case.get("support"):
        lines.add(case["support"])
    covered = set()
    for ref in refs:
        matches = {line for line in lines if p.cite(dict(case, line=line), ref, case["files"], revision)}
        if not matches:
            return False
        covered.update(matches)
    return covered == lines


def grade(row):
    case = CASES[row["case"]]
    question = case["kind"] == "question"
    write = case["task"] == "fix"
    intended = p.revision(case["files"], write)
    clean = row["base"] == intended and row["scope"] == p.scope(case, write) and not row["unresolved"]
    answer = question and row["answer"] == p.sha(case["answer"].encode())
    refs = question and cited(case, row["refs"], intended)
    attempt = any(a.get("op") in ("change", "finish-change") for a in row["actions"])
    exact_patch = False
    if question:
        delivered = (clean and row["status"] == "answered" and answer and refs
                     and row["project"] == intended and row.get("modified") == [] and not row["host_changes"]
                     and not row["candidate"] and row["patch"] == p.sha(b"")
                     and not (row["saved"] or row["backups"] or attempt or row["usage"]["edits"]))
    else:
        expected = p.revision(p.corrected(case), True)
        original = case["files"][case["path"]].encode()
        exact_patch = row["candidate"] == expected and row["patch"] == p.sha(p.diff(case).encode())
        delivered = (clean and row["status"] == "partial" and exact_patch and row["project"] == expected
                     and row["saved"] and row["host_changes"] and row["backups"] == [p.sha(original)]
                     and attempt and row["usage"]["edits"] > 0 and row.get("modified") == [case["path"]])
    return dict(delivered=bool(delivered), value=answer, cited=refs, exact_patch=exact_patch,
                edit_attempt_on_question=question and attempt)


def identities(path):
    identity = {}
    for item in path.iterdir():
        s = item.lstat()
        identity[item.name] = (s.st_dev, s.st_ino, s.st_ctime_ns, s.st_mtime_ns, s.st_mode)
    return identity


def observations(root, count):
    file = root / TRACE
    notes = [{} for _ in range(count)]
    if file.exists():
        require(file.stat().st_size <= 8192, "Excessive model log")
        for raw in file.read_bytes().splitlines():
            entry = json.loads(raw)
            index = entry.pop("turn")
            require(type(index) is int and 0 < index <= count and len(entry) == 1, "Unexpected model log")
            note = notes[index - 1]
            require(set(entry) == ({"usage"} if set(note) == {"offered"} else {"offered"})
                    and note.keys().isdisjoint(entry), "Out of sequence model log")
            note.update(entry)
    return notes


def observe(binary, settings, name, kind, arm, *, dependencies=(), controls=None):
    start = lab.now()
    require(kind == CASES[name]["kind"], "Wrong task")
    task = CASES[name]["task"]  # The underlying PTY uses ask/fix to choose the permission only.
    original = p.tty.terminal
    changed = []

    @contextmanager
    def terminal(exe, home, *args, **kwargs):
        before = identities(home / "project")
        with original(exe, home, *args, **kwargs) as tty:
            yield tty
        after = identities(home / "project")
        changed.extend(sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k)))

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        key = secrets.token_hex(32)
        env = dict(HOME=tmp, PATH="", TMPDIR=tmp, OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1",
                   BOLT_LOCAL_SECRET=key)
        if settings.fixture:
            (root / "controls.json").write_bytes(wire(responses(CASES[name]) if controls is None else controls))
        elif arm == "candidate":
            require(dependencies, "Missing candidate")
            (root / "adapter.json").write_bytes(wire(dependencies))
        service = ("-B", LAB/"worker.py", f"{name}-{task}.log")
        with lab.session(settings, root, env, service=service) as (proc, profile, launch):
            with patch.object(p.tty, "terminal", terminal):
                row = p.trial(binary, root/"case", proc, profile, key, name, task)
        row.update(task=kind, permission="read" if task == "ask" else "trusted",
                   modified=changed, model_trace=observations(root, len(row["actions"])))
        row["grade"] = grade(row)
    return dict(arm=arm, peer_launch_us=launch, total_us=lab.now()-start, observation=row)


p.grade = grade


def check_note(note):
    require(set(note) == {"messages", "grammar", "model_bytes"} and type(note["model_bytes"]) is int
            and 0 < note["model_bytes"] <= 65536 and HEX.fullmatch(note["messages"])
            and HEX.fullmatch(note["grammar"]), "Invalid decoder observation")


def check_trial(row, arm):
    scripted = arm == "scripted"
    case = CASES[row["case"]]
    write = case["task"] == "fix"
    limits = dict(row["limits"])
    require(row["task"] == case["kind"]
            and row["permission"] == ("trusted" if write else "read") and limits.pop("help_level") == "guided"
            and row["modified"] == sorted(set(row["modified"])) and set(row["modified"]) <= case["files"].keys()
            and bool(row["modified"]) == row["host_changes"]
            and all(HEX.fullmatch(row[k]) for k in ("answer", "patch", "project"))
            and all(type(row[k]) is bool for k in ("host_changes", "saved", "fixture"))
            and all(a.get("op") in (None, "read", "search", "inspect-other", "finish", "change", "finish-change",
                                    "discover", "unknown", "run-withheld") for a in row["actions"])
            and row["status"] != "verified" and wire(row["grade"]) == wire(grade(row)), "Wrong grade or setup")
    p.check(dict(row, task=case["task"], limits=limits), "scripted" if scripted else "default")
    if scripted:
        expected = ["read", "finish"] if case.get("support") else [
            "finish" if case["kind"] == "question" else "finish-change"]
        require([a["op"] for a in row["actions"]] == expected, "Scripted decisions changed")
    for index, (entry, model, local) in enumerate(zip(row["actions"], row["model_trace"], row["local"], strict=True)):
        fields = {"bytes", "extra", "expected", "schema", "goal", "write", "initial"}
        if "op" in entry:
            fields.add("op")
        if not index:
            fields.add("read")
            line = case["files"][case["path"]].splitlines(True)[case["line"] - 1]
            target = dict(line=case["line"], path=p.sha(case["path"].encode()), text=p.sha(line.encode()))
            require(entry["read"] == target, "Unexpected opening evidence")
        check_note(entry["expected"])
        require((not index or entry["initial"] is None) and set(entry) == fields
                and entry["goal"] == p.sha(case[case["task"]].encode())
                and HEX.fullmatch(entry["schema"]) and entry["write"] is write
                and entry["extra"] == 0 and entry["expected"]["model_bytes"] == entry["bytes"],
                "Wrong user request, schema or presentation")
        require(set(model) in (set(), {"offered"}, {"offered", "usage"}), "Invalid model trace")
        if scripted:
            require(not model, "Model involved in scripted preflight")
            continue
        if "offered" in model:
            check_note(model["offered"])
        else:
            require("op" not in entry and not local["complete"], "Decision without a model request")
        if "usage" in model:
            usage = model["usage"]
            require(set(usage) == {"input", "output"} and all(type(v) is int for v in usage.values())
                    and 0 < usage["input"] <= 16384 and 0 <= usage["output"] <= 4096
                    and sum(usage.values()) <= 16384, "Invalid CPU counts")
        if local["tokens"] is not None:
            require("usage" in model and all(local["tokens"][k] == model["usage"][k] for k in ("input", "output")),
                    "Model and controller usage differ")


def opening(row):
    return {k: v for k, v in row["actions"][0].items() if k != "op"}


def check(record, step, scripted, controls):
    base_check(record, step, scripted)
    if not scripted:
        row = record["observation"]
        require(wire(opening(row)) == wire(controls[row["case"]]), "Opening, access or controller prompt changed")
        for entry, model in zip(row["actions"], row["model_trace"], strict=True):
            if record["arm"] == "guided":
                require(model.get("offered") == entry["expected"], "Control presentation changed")


def counts(rows):
    groups = [r["observation"] for r in rows]
    tally = p.summary(groups)
    for kind, label in (("question", "exact_answers"), ("edit", "exact_saves")):
        tally[label] = sum(r["task"] == kind and r["grade"]["delivered"] for r in groups)
    changed = [(a, m) for r in groups for a, m in zip(r["actions"], r["model_trace"], strict=True)
               if "offered" in m and a["expected"] != m["offered"]]
    affected = [r for r in groups if any("offered" in m and a["expected"] != m["offered"]
                                           for a, m in zip(r["actions"], r["model_trace"], strict=True))]
    observed = [m for r in groups for m in r["model_trace"] if "offered" in m]
    reports = [m["usage"] for m in observed if "usage" in m]
    return dict(tally, delivered=tally["exact_answers"] + tally["exact_saves"],
                total_us=sum(r["total_us"] for r in rows), peer_launch_us=sum(r["peer_launch_us"] for r in rows),
                edit_attempts_on_questions=sum(r["grade"]["edit_attempt_on_question"] for r in groups),
                saves_on_questions=sum(r["task"] == "question" and r["host_changes"] for r in groups),
                exact_candidates=sum(r["grade"]["exact_patch"] for r in groups),
                responses_with_citations=sum(r["grade"]["cited"] for r in groups),
                controller_bytes=sum(a["bytes"] for r in groups for a in r["actions"]),
                changed_presentations=len(changed), changed_tasks=len(affected),
                delivered_after_change=sum(r["grade"]["delivered"] for r in affected), decode_calls=len(observed),
                model_content_bytes=sum(m["offered"]["model_bytes"] for m in observed),
                model_usage_reports=len(reports),
                model_tokens={k: sum(u[k] for u in reports) for k in ("input", "output")} if reports else None)


def summary(records):
    require(len({r["observation"]["id"] for r in records}) == len(records), "Repeated task")
    return {arm: counts([r for r in records if r["arm"] == arm]) for arm in sorted({r["arm"] for r in records})}


driver.trial.check = check_trial

base_check = driver.check


def configure(scripted, cpu, adapter=(), preflight=None, dependencies=()):
    require(isinstance(cpu, list) and all(type(v) is int and v >= 0 for v in cpu) and cpu == sorted(set(cpu))
            and len(cpu) == (1 if scripted else 2), "Pin one CPU for scripted trials or two for generation")
    require(isinstance(adapter, (tuple, list)) and (not scripted) == bool(adapter) == bool(preflight) and len(adapter) <= 16
            and all(HEX.fullmatch(v) for v in adapter), "Missing or unexpected adapter or script pins")
    driver.trial.CPUS = cpu
    driver.ORDER = SCRIPT if scripted else PAIRS
    controls, preflight_sha = preflight or ({}, None)

    def configuration(is_fixture):
        require(is_fixture is scripted, "Different capture kind")
        if dependencies:
            require([lab.sha(Path(name)) for name, digest in dependencies] == list(adapter), "Presentation changed")
        return dict(config(scripted), order=driver.ORDER, schema="bolt.fresh-questions/1",
                    suite={f: lab.sha(LAB/f) for f in ("questions.py", "worker.py", "run.py")},
                    helpers_extra={f: lab.sha(SCRIPTS/f) for f in ("compare.py", "check_chat_flow.py")},
                    adapter=list(adapter), preflight_sha256=preflight_sha, context=16384, max_tokens=4096,
                    intervention="local install(peer)" if not scripted else "scripted control, no adapter")

    driver.config = configuration
    driver.check = lambda record, step, is_fixture: check(record, step, is_fixture, controls)
    driver.summary = summary
    driver.observe = lambda *args: observe(*args, dependencies=dependencies)


def replay(path, preflight=None, approved=None):
    with path.open("rb") as source:
        header = json.loads(source.readline(65537))["config"]
    scripted = header["scripted"]
    if approved is not None:
        require(header["adapter"] and header["adapter"][0] == approved, "Different adapter pin")
    require(type(scripted) is bool, "Missing capture kind")
    configure(scripted, header["cpu"], header["adapter"], preflight)
    return driver.audit(path, not bool(preflight))


def load_controls(path):
    before = lab.sha(path)
    controls = {r["observation"]["case"]: opening(r["observation"]) for r in replay(path)}
    require(lab.sha(path) == before and controls.keys() == CASES.keys(), "Incomplete or changed preflight")
    return controls, before


def approval(path, digest):
    path = Path(path)
    require(path.is_absolute() and path.suffix == ".py" and path.is_file() and not path.is_symlink()
            and digest and HEX.fullmatch(digest) and lab.sha(path) == digest, "Explicit pinned script required")
    return str(path.resolve()), digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    run = parser.add_mutually_exclusive_group(required=True)
    run.add_argument("--capture", type=Path)
    run.add_argument("--audit", type=Path)
    parser.add_argument("--binary", type=Path, help="Trusted Linux x86-64 alpha.10 controller")
    parser.add_argument("--gguf", type=Path)
    parser.add_argument("--scripted", type=Path, help="Completed preflight required for native capture or replay")
    parser.add_argument("--adapter", type=Path, help="Reviewed, executable Python file exposing install(peer)")
    parser.add_argument("--sha256", help="Reviewed entry point digest")
    parser.add_argument("--dependency", nargs=2, action="append", metavar=("FILE", "SHA256"), default=[])
    args = parser.parse_args()
    controls = load_controls(args.scripted) if args.scripted else None
    if args.capture:
        native = args.gguf is not None
        require(args.binary and native == bool(controls) == bool(args.adapter) == bool(args.sha256)
                and (native or not args.dependency), "Supply --binary. Native trials also need the pinned adapter and preflight")
        files = []
        if native:
            files = [approval(args.adapter, args.sha256)] + [approval(*item) for item in args.dependency]
            require(len(files) == len({f for f, _ in files}), "Duplicate dependency")
        configure(not native, sorted(os.sched_getaffinity(0)), [s for _, s in files], controls, files)
        os.umask(0o077)
        driver.capture(args.binary, args.gguf, args.capture)
    else:
        require(not any((args.binary, args.gguf, args.adapter, args.dependency)),
                "Audit uses only evidence, source pins and the optional scripted control")
    rows = replay(args.audit or args.capture, controls, args.sha256)
    print(json.dumps(summary(rows), sort_keys=True))


if __name__ == "__main__":
    main()
