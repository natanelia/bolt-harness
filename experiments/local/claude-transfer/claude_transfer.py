#!/usr/bin/env python3
"""Offline Claude Code + local CPU compatibility experiment. No account or product ranking."""
import argparse
from collections import Counter
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import re
import resource
import sys
import tempfile

HERE = Path(__file__).resolve()
SCRIPTS = HERE.parents[3] / "scripts"
sys.path.insert(0, str(HERE.parent))

# Private module instance, so the Pi experiment remains independently usable.
# Reuse its trial loop, bounded CPU backend, timing, grade and capture format.
parent = SCRIPTS / "local_pi_transfer.py"
if sha256(parent.read_bytes()).hexdigest() != "f75397e0f04460feac0cdb9a367ea150d6b52b1a8b823040c583f3a49eaa4c32":
    raise SystemExit("Unexpected transfer driver")
module = spec_from_file_location("_claude_transfer_base", parent)
base = module_from_spec(module)
module.loader.exec_module(base)
import claude_worker as worker

bolt, pilot, release, cli = base.bolt, base.pilot, base.release, base.cli
require, grade, FORMS = base.require, base.grade, base.FORMS
pi_identity, pi_scripted, pi_check = base.identity, base.scripted, base.validate_row
WORKER = Path(worker.__file__)
PINNED_INPUTS = "86a1639d85efad1c65ba85a9bbc270d508f560761380d08ab0380c3ea0e8fbf4"
PEER = "8de03fc7cefc941ef758c63cf29e81221b050399ec6dece1e884ddfb63428d3a"
FIXTURE = "e94008f303aec2832f9578dab2c5715f2912695f80179295d02745e0300a2f82"
RUNTIME = tuple(p for p in release.read.runtime() if p.name != "cat")


def identity(form):
    cfg = pi_identity(form)
    require(form in FORMS and bolt.sha(bolt.wire(cfg["inputs"])) == PINNED_INPUTS
            and cfg["fixture"] == FIXTURE and len(bolt.TRIALS) == 8
            and pilot.PIN == bolt.MODEL and Path(pilot.peer.__file__) == bolt.lab.PEER
            and cli.digest(bolt.lab.PEER) == PEER, "Different transfer helpers or CPU peer")
    pinned = release.header("read-task")
    drivers = pinned["drivers"]
    require(pinned["binaries"]["claude"] == release.header("terminal")["binaries"]["claude"]
            and cfg["bwrap"] == drivers["bwrap"], "Different archived executable identities")
    del cfg["lock"]
    return dict(cfg, schema="bolt.claude-transfer10/1", eligibility="offline adapter experiment",
                adapter=cli.digest(HERE), worker=cli.digest(WORKER), peer=PEER,
                package=pinned["binaries"]["claude"], version=pinned["versions"]["claude"],
                libraries=drivers["libraries"], worker_runtime={str(p): drivers["runtime"][str(p)] for p in RUNTIME},
                runtime="scripted" if form == "scripted" else cfg["runtime"],
                tokenizer_threads=1 if form == "tokenize" else None,
                edits=2, paid_api_limit_microusd=0, interrupt_eval=form == "inference", batch_tokens=512,
                tools=list(worker.TOOLS), order=bolt.TRIALS)


def validate(stage, cfg):
    binary = release.regular((stage / "claude").resolve(strict=True))
    require(cli.pinned(binary) == cfg["package"] and cli.digest(cli.BWRAP) == cfg["bwrap"]
            and {k: cli.digest(Path(k)) for k in cli.LIBRARIES} == cfg["libraries"]
            and {str(p): cli.pinned(p) for p in RUNTIME} == cfg["worker_runtime"],
            "Different staged client, bubblewrap or Linux runtime")
    return binary


def command(binary, root, task):
    argv = cli.sandbox("claude", binary, launcher=WORKER)
    split = argv.index("--")
    prefix = argv[:split]
    require(task in ("ask", "fix") and argv[split+1:] == ["/measure", "/app/claude"]
            and {"--unshare-all", "--clearenv", "--new-session", "--die-with-parent"} <= set(prefix)
            and prefix[prefix.index("--cap-drop")+1] == "ALL"
            and not {"--share-net", "--bind", "--bind-try", "--dev-bind"} & set(prefix),
            "Missing isolation")
    for path, mib in (("/home", 48), ("/tmp", 32), ("/work", 1)):
        i = prefix.index(path) - 1
        require(prefix[i] == "--tmpfs", "Unexpected namespace")
        if path == "/work" and task == "ask":
            prefix[i:i+2] = ["--ro-bind", root / "project", path]
        else:
            prefix[i:i] = ["--size", str(mib * 1048576)]
    for path in (release.read.STDLIB, *RUNTIME):
        prefix.extend(["--ro-bind", path, path])
    for name in ("passwd", "group"):
        prefix.extend(["--ro-bind", root / name, "/etc/" + name])
    for path in (pilot.WORKER, release.read.PEER, release.edit.WORKER, base.WORKER):
        prefix.extend(["--ro-bind", path, "/fixture/" + path.name])
    return [*prefix, "--ro-bind", root / "spec.json", "/test.json",
            "--", release.read.PYTHON, "-ISB", "/measure", "/app/claude"]


def scripted(case, task, index):
    action = pi_scripted(case, task, index)
    if "answer" in action:
        return action
    if action["name"] == "ls":
        return dict(name="Glob", arguments=dict(pattern="*", path="/work"))
    args = action["arguments"]
    path = "/work/" + args["path"]
    if action["name"] == "read":
        return dict(name="Read", arguments=dict(file_path=path))
    require(action["name"] == "edit", "Unexpected control action")
    change, = args["edits"]
    return dict(name="Edit", arguments=dict(file_path=path, old_string=change["oldText"],
                                            new_string=change["newText"], replace_all=False))


def classify(action):
    if not isinstance(action, dict):
        return "unknown"
    if "answer" in action:
        return "finish"
    name = action.get("name")
    return worker.TOOLS.get(name, "unknown") if isinstance(name, str) else "unknown"


def digest(value):
    return type(value) is str and re.fullmatch("[0-9a-f]{64}", value)


def number(value, low, high):
    return type(value) is int and low <= value <= high


def check_turns(row, form):
    turns = row["turns"]
    require(isinstance(turns, list) and len(turns) <= 4
            and sum(t["elapsed_us"] for t in turns) <= row["elapsed_us"], "Wrong turn count or time")
    for i, t in enumerate(turns):
        keys = {"prompt_bytes", "elapsed_us"}
        maximum = row["elapsed_us"] if row["status"] in ("deadline", "backend_error", "worker_failed") else 150_000_000
        require(number(t["prompt_bytes"], 1, pilot.CAP) and number(t["elapsed_us"], 0, maximum),
                "Invalid turn measurements")
        if "operation" in t:
            keys.add("operation")
            require(t["operation"] in ("finish", "ls", "read", "edit", "unknown"), "Unknown action class")
            if form == "inference":
                keys.update(("input_tokens", "output_tokens"))
                require(number(t["input_tokens"], 1, 16384) and number(t["output_tokens"], 1, 4096)
                        and t["input_tokens"] + t["output_tokens"] <= 16384, "Invalid inference usage")
            elif form == "tokenize":
                keys.add("prompt_tokens")
                require(number(t["prompt_tokens"], 1, 16384), "Invalid tokenizer count")
        else:
            require(i == len(turns)-1 and row["status"] in ("deadline", "backend_error", "worker_failed"),
                    "Missing action")
        require(set(t) == keys, "Unexpected turn data")


def check_calls(row):
    """Rebuild the read set and project evidence across acknowledged native calls."""
    case = bolt.CASES[row["case"]]
    original, changed = case["files"], bolt.corrected(case)
    current = worker.project(original)
    files = {path: worker.proof(text) for path, text in original.items()}
    seen, edits = set(), 0
    calls, turns, status = row["calls"], row["turns"], row["status"]
    require(isinstance(calls, list) and len(calls) == len(turns), "Missing native calls")
    for i, (call, turn) in enumerate(zip(calls, turns, strict=True)):
        op, ack = call["op"], call["ack"]
        last = i == len(calls)-1
        keys = {"ack", "op", "request_bytes", "prompt_bytes", "prompt_sha256", "system_sha256", "tools_sha256"}
        require(type(ack) is bool and (last or ack) and number(call["request_bytes"], 1, worker.messages.MAX_BODY)
                and number(call["prompt_bytes"], 1, pilot.CAP) and call["prompt_bytes"] == turn["prompt_bytes"]
                and all(digest(call[key]) for key in ("prompt_sha256", "system_sha256", "tools_sha256")),
                "Lost native prompt or tool evidence")
        if op in ("withheld", "unreported"):
            require(last and not ack and ((op == "withheld" and status == "outside_scope")
                    or (op == "unreported" and status in ("backend_error", "deadline", "inference"))),
                    "Unaccounted request")
        else:
            require(op in ("ls", "read", "edit", "finish") and op == turn["operation"]
                    and (op != "finish" or (last and not ack)), "Wrong tool or terminal action")
        if op in ("read", "edit"):
            keys.add("path")
            path = call["path"]
            require(path in files, "Unknown project path")
            if op == "edit":
                edits += 1
                require(row["task"] == "fix" and path in seen and edits <= 2, "Unauthorized edit")
        if ack:
            keys.update(("observed", "project"))
            require(digest(call["observed"]) and digest(call["project"]), "Missing tool evidence")
            if op == "edit":
                seen.remove(path)
                require(call["observed"] != files[path] and call["project"] != current, "Unchanged edit")
                files[path], current = call["observed"], call["project"]
            elif op == "read":
                seen.add(path)
                require(call["observed"] == files[path], "Read differs from current file")
            else:
                require(call["observed"] == bolt.sha(pilot.encode(sorted(files))), "Different list result")
            require(call["project"] == current, "Unexpected project change")
        require(set(call) == keys, "Unexpected native call data")
    last = calls[-1]["op"] if calls else None
    require(row["seen"] == sorted(seen) and digest(row["project"])
            and (row["project"] == current or (last == "edit" and not calls[-1]["ack"])),
            "Unaccounted final project")
    for state in (original, changed):
        require((current == worker.project(state)) == (files == {p: worker.proof(t) for p, t in state.items()}),
                "File and project digests disagree")
    require((last == "finish" and digest(row["answer"]) and digest(row["refs"]))
            or (last != "finish" and row["answer"] is None and row["refs"] is None),
            "Missing or unexpected answer")
    require((status == "outside_scope") == (last == "withheld")
            and (status != "no_request" or not calls)
            and (status != "inference" or last == "unreported")
            and (status != "decisions" or (len(calls) == 4 and last != "finish"))
            and (status != "delivered" or (last == "finish" and row["stdout_bytes"] > 0
                 and row["wall_us"] <= 240_000_000)), "Incorrect completion status")


def validate_row(row, form):
    common = {"case", "task", "status", "grade", "elapsed_us", "turns"}
    worker_keys = {"exit", "auxiliary", "calls", "seen", "project", "answer", "refs", "wall_us",
                   "child_rss_kib", "stdout_bytes", "stderr_bytes"}
    require(form in FORMS and (row["case"], row["task"]) in bolt.TRIALS
            and number(row["elapsed_us"], 1, 255_000_000)
            and bolt.wire(row["grade"]) == bolt.wire(grade(row)), "Different trial or grade")
    check_turns(row, form)
    require(form == "inference" or row["grade"]["exact"], "Claude Code control failed")
    pi_check(row, form)
    if set(row) == common:
        require(row["status"] in ("worker_failed", "deadline", "backend_error"), "Lost worker result")
        return
    if "fault_line" in row:
        require(row["status"] != "delivered" and number(row["fault_line"], 1, len(WORKER.read_bytes().splitlines())),
                "Unexpected worker fault")
        worker_keys.add("fault_line")
    require(set(row) == common | worker_keys and row["status"] in (
        "no_request", "invalid_request", "tool_not_confirmed", "decisions", "inference", "outside_scope",
        "delivery", "delivered", "backend_error", "deadline"), "Unexpected worker result")
    require((number(row["exit"], -127, 255) or (row["exit"] is None and row["status"] == "deadline"))
            and number(row["auxiliary"], 0, 0) and number(row["wall_us"], 1, row["elapsed_us"])
            and number(row["child_rss_kib"], 1, 4096*1024)
            and all(number(row[k], 0, worker.messages.MAX_PIPE) for k in ("stdout_bytes", "stderr_bytes")),
            "Invalid client measurements")
    check_calls(row)
    if form != "inference":
        order = ["ls", "read"] + (["edit"] if row["task"] == "fix" else []) + ["finish"]
        require([c["op"] for c in row["calls"]] == order, "Different scripted sequence")


def audit(path, expected=None, *, report=False):
    """Check all records without starting a client, a server or a model."""
    chain = sha256()
    try:
        with release.regular(path).open("rb") as stream:
            def read(last=False):
                data = stream.readline(65537)
                obj = pilot.decode(data)
                require(len(data) <= 65536 and isinstance(obj, dict) and bolt.wire(obj) == data, "Malformed record")
                if not last:
                    chain.update(data)
                return obj

            head = read()
            form = head["config"]["form"]
            require(set(head) == {"config", "setup_us"} and number(head["setup_us"], 0, 2**63-1)
                    and (expected is None or form == expected)
                    and bolt.wire(head["config"]) == bolt.wire(identity(form)), "Changed experiment inputs")
            rows = []
            for case, task in bolt.TRIALS:
                row = read()
                require((row["case"], row["task"]) == (case, task), "Missing or repeated attempt")
                validate_row(row, form)
                rows.append(row)
            end = dict(digest=chain.hexdigest(), exact=sum(r["grade"]["exact"] for r in rows))
            require(bolt.wire(read(True)) == bolt.wire(end) and not stream.read(1), "Changed results")
    except (TypeError, KeyError, AttributeError, IndexError, OverflowError, RecursionError) as error:
        raise ValueError("Incomplete offline transcript") from error
    return summary(rows, form, head["setup_us"]) if report else rows


def summary(rows, form, setup_us):
    turns = [t for r in rows for t in r["turns"]]
    reports = [t for t in turns if "input_tokens" in t]
    prompts = [t["prompt_tokens"] for t in turns if "prompt_tokens" in t]
    withheld = Counter(r["turns"][-1]["operation"] for r in rows if r["status"] == "outside_scope")
    return dict(scope="offline adapter experiment", form=form, setup_us=setup_us, attempts=len(rows),
                status=dict(Counter(r["status"] for r in rows)), withheld=dict(withheld),
                exact_answers=sum(r["task"] == "ask" and r["grade"]["exact"] for r in rows),
                exact_edits=sum(r["task"] == "fix" and r["grade"]["exact"] for r in rows),
                requests=len(turns), reported_turns=len(reports), tokenizer_only=sum(prompts) if prompts else None,
                input_tokens=sum(t["input_tokens"] for t in reports) if reports else None,
                output_tokens=sum(t["output_tokens"] for t in reports) if reports else None,
                elapsed_us=sum(r["elapsed_us"] for r in rows))


# Keep the parent protocol and its non-inference controls intact. Only these
# hooks in our private module instance select Claude's native representation.
base.worker, base.command, base.scripted, base.classify = worker, command, scripted, classify
base.identity, base.validate, base.validate_row = identity, validate, validate_row


def prepare():
    require(__debug__ and sys.platform == "linux" and os.uname().machine == "x86_64" and sys.flags.isolated
            and sys.dont_write_bytecode, "Use isolated Python -IB on Linux x86-64")
    require(any(line.split()[4] == "/dev/shm" and " - tmpfs " in line
                for line in Path("/proc/self/mountinfo").read_text().splitlines()), "Missing temporary memory filesystem")
    tempfile.tempdir = "/dev/shm"
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.umask(0o077)


def smoke(stage):
    """One setup-only, scripted question/repair pair. No evidence file or CPU model."""
    require(os.sched_getaffinity(0) == {4}, "Use taskset -c 4 for the setup check")
    cfg = identity("scripted")
    binary = validate(stage, cfg)
    cap = cfg["process_address_mib"] * 1048576
    require(all(n == resource.RLIM_INFINITY or n >= cap for n in resource.getrlimit(resource.RLIMIT_AS)),
            "Insufficient address space")
    resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    cli.subreaper()
    for task in ("ask", "fix"):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ.clear()
            os.environ.update(HOME=tmp, TMPDIR=tmp, XDG_CACHE_HOME=tmp)
            row = base.trial(binary, Path(tmp), "witness", task, "scripted", None)
        print("Scripted setup only", task, row["status"], "exit", row.get("exit"),
              "stderr bytes", row.get("stderr_bytes"), "worker line", row.get("fault_line"),
              [(c["op"], c["ack"], c["prompt_bytes"]) for c in row.get("calls", [])], flush=True)
        validate_row(row, "scripted")
    require(binary == validate(stage, cfg) and identity("scripted") == cfg, "Setup inputs changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--capture", choices=FORMS)
    mode.add_argument("--audit", type=Path)
    mode.add_argument("--smoke", action="store_true", help="Scripted question and repair on CPU 4, no capture.")
    for flag in ("stage", "out", "gguf", "scripted", "tokens"):
        parser.add_argument("--" + flag, type=Path)
    args = parser.parse_args()
    if args.audit:
        if args.stage or args.out or args.gguf or args.scripted or args.tokens:
            parser.error("Use --audit FILE alone.")
    elif args.smoke:
        if not args.stage or args.out or args.gguf or args.scripted or args.tokens:
            parser.error("Use --smoke with --stage only.")
        prepare()
        return smoke(args.stage)
    else:
        model = args.capture != "scripted"
        if (not args.stage or not args.out or bool(args.gguf) != model or bool(args.scripted) != model
                or bool(args.tokens) != (args.capture == "inference")):
            parser.error("Use --stage and --out. Add --gguf and --scripted for native trials, plus --tokens for inference.")
        if model:
            audit(args.scripted, "scripted")
        if args.tokens:
            audit(args.tokens, "tokenize")
        prepare()
        base.capture(args.stage, args.gguf, args.capture, args.out)
    print(json.dumps(audit(args.audit or args.out, report=True), sort_keys=True))


if __name__ == "__main__":
    main()
