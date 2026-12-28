"""Offline Codex Responses adapter for the eight generated project tasks. No account or network fallback."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import signal
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parent), str(HERE.parents[3] / "scripts")]
import local_pi_transfer as pi
from local_pi_transfer import FORMS, bolt, cli, pilot, release
from compare import require
import codex_worker as worker

WORKER = Path(worker.__file__)
MODULES = (pilot.WORKER, pi.WORKER, release.read.PEER, release.edit.WORKER)
PEER = "8de03fc7cefc941ef758c63cf29e81221b050399ec6dece1e884ddfb63428d3a"
FIXTURE = "e94008f303aec2832f9578dab2c5715f2912695f80179295d02745e0300a2f82"
HELPERS = "3ab14771a3dd54d7ed23e365efb2e5b7e478af09f238bf1c43e51c09d75cfdbe"
TRIALS = bolt.TRIALS
LIMIT = 65536


def identity(form):
    reference = release.header("read-task")
    files = (*MODULES, pi.HERE, bolt.HERE, release.HERE,
             *(Path(m.__file__) for m in (pilot, cli, release.tty, release.read, release.edit)))
    inputs = {p.name: cli.digest(p) for p in files}
    require(form in FORMS and bolt.sha(bolt.wire(bolt.CASES)) == FIXTURE and pilot.PIN == bolt.MODEL
            and bolt.sha(bolt.wire(inputs)) == HELPERS
            and reference["binaries"]["codex"] == release.header("terminal")["binaries"]["codex"],
            "Changed project, adapter dependency, client or model")
    inputs.update({p.name: cli.digest(p) for p in (HERE, WORKER)})
    return dict(schema="bolt.local-codex-transfer/1", form=form, fixture=FIXTURE, order=TRIALS,
                package=reference["binaries"]["codex"], version=reference["versions"]["codex"],
                reference=release.HEADERS["read-task"], bwrap=reference["drivers"]["bwrap"],
                inputs=inputs, peer=PEER,
                model=None if form == "scripted" else bolt.MODEL, cpu=[2, 3],
                runtime="scripted" if form == "scripted" else "llama-cpp-python 0.3.19 CPU",
                threads=2, batch_tokens=512, context=16384, max_tokens=4096, temperature=0, reuse_prefix=False,
                seconds=240, decisions=4, edits=2, request_seconds=150, process_address_mib=4096)


def validate(cfg):
    binary = (release.CODEX / "bin/codex").resolve(strict=True)
    package = {k: cli.pinned(p) for k, p in release.tty.codex_files(binary).items()}
    drivers = release.header("read-task")["drivers"]
    runtime = release.tty.runtime_files(Path("."))
    runtime.update({str(p): p for p in release.read.runtime()})
    require(dict(cli.pinned(binary), package=package) == cfg["package"] and cli.digest(cli.BWRAP) == cfg["bwrap"]
            and {k: cli.digest(Path(k)) for k in cli.LIBRARIES} == drivers["libraries"]
            and set(runtime) == set(drivers["runtime"])
            and all(cli.pinned(p) == drivers["runtime"][k] for k, p in runtime.items() if not k.startswith("/etc/"))
            and Path(pilot.peer.__file__).resolve() == bolt.lab.PEER and cli.digest(bolt.lab.PEER) == PEER,
            "Different Codex package, sandbox, runtime or CPU peer")
    return binary


def command(binary, root, task):
    argv = release.tty.terminal_command("codex", binary, None, root / "worker")
    k = argv.index("--")
    prefix = argv[:k]
    require(argv[k+1:] == ["/measure", "/app/bin/codex"] and task in ("ask", "fix")
            and {"--unshare-all", "--clearenv", "--die-with-parent"} <= set(prefix)
            and prefix[prefix.index("--cap-drop")+1] == "ALL"
            and not {"--share-net", "--bind", "--bind-try", "--dev-bind", "--dev-bind-try"} & set(prefix),
            "Missing isolation")
    for path, mib in (("/home", 48), ("/tmp", 32), ("/work", 1)):
        pos = prefix.index(path)-1
        require(prefix[pos] == "--tmpfs", "Unexpected namespace")
        if path == "/work" and task == "ask":
            prefix[pos:pos+2] = ["--ro-bind", root / "project", path]
        else:
            prefix[pos:pos] = ["--size", str(mib * 1048576)]
    for path in (release.read.STDLIB, *release.read.runtime()):
        prefix.extend(["--ro-bind", path, path])
    for path in MODULES:
        prefix.extend(["--ro-bind", path, "/fixture/" + path.name])
    return [*prefix, "--new-session", "--setenv", "TERM", "dumb", "--setenv", "NO_COLOR", "1",
            "--ro-bind", root / "spec.json", "/test.json", "--", release.read.PYTHON, "-ISB", *argv[k+1:]]


def trial(binary, root, name, task, form, invoke, stderr=subprocess.DEVNULL):
    case = bolt.CASES[name]
    release.tty.profile(root)
    spec = dict(files=case["files"], goal=case[task], edit=task == "fix",
                model="offline-fixture" if form == "scripted" else bolt.MODEL)
    (root / "spec.json").write_bytes(pilot.encode(spec))
    (root / "worker").write_bytes(WORKER.read_bytes())
    if task == "ask":
        (root / "project").mkdir()
        for path, text in case["files"].items():
            (root / "project" / path).write_bytes(text.encode())
    argv = command(binary, root, task)
    turns, result, failure = [], dict(status="worker_failed"), None
    start = time.monotonic()
    old = signal.signal(signal.SIGALRM, pilot.timeout)
    signal.alarm(250)
    try:
        with subprocess.Popen(argv, cwd="/", env=cli.HOST_ENV, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=stderr) as proc:
            try:
                for index in range(5):
                    line = proc.stdout.readline(pilot.CAP+2)
                    require(line.endswith(b"\n") and len(line) <= pilot.CAP+1, "Worker protocol")
                    frame = pilot.decode(line)
                    if set(frame) == {"result"}:
                        require(proc.wait(timeout=5) == 0 and not proc.stdout.read(1), "Incomplete delivery")
                        result = frame["result"]
                        break
                    require(set(frame) == {"request"} and index < 4 and not failure, "Unexpected decision")
                    request = frame["request"]
                    require(set(request) == {"prompt", "max_tokens", "response_schema"}
                            and request["response_schema"] == pi.worker.schema(spec["edit"])
                            and request["max_tokens"] == 4096 and request["prompt"].startswith(worker.ADAPTER),
                            "Unapproved request")
                    prompt = request["prompt"].encode()
                    stat = dict(prompt_bytes=len(prompt), prompt_sha256=bolt.sha(prompt))
                    turns.append(stat)
                    began = time.monotonic()
                    deadline = min(start+240, began+150)

                    def checkpoint():
                        if time.monotonic() >= deadline or proc.poll() is not None:
                            raise TimeoutError

                    try:
                        checkpoint()
                        if form == "inference":
                            reply = invoke(request, checkpoint)
                            stat.update(input_tokens=reply["input_tokens"], output_tokens=reply["output_tokens"])
                        else:
                            if form == "tokenize":
                                stat["prompt_tokens"] = invoke(request, checkpoint)
                            reply = dict(input_tokens=0, output_tokens=0, action=pi.scripted(case, task, index))
                        stat["operation"] = pi.classify(reply["action"])
                        encoded = pilot.encode(reply)
                        require(len(encoded) <= LIMIT, "Reply too large")
                        checkpoint()
                    except Exception as exc:
                        expired = isinstance(exc, TimeoutError) or time.monotonic() >= deadline
                        failure = "deadline" if expired else "backend_error"
                        encoded = b"{}"
                    stat["elapsed_us"] = round((time.monotonic()-began)*1e6)
                    proc.stdin.write(encoded+b"\n")
                    proc.stdin.flush()
            finally:
                if proc.poll() is None:
                    proc.kill()
    except TimeoutError:
        failure = "deadline"
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError):
        failure = failure or "worker_failed"
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)
        cli.reap()
    if failure:
        result["status"] = failure
    result.update(case=name, task=task, turns=turns, elapsed_us=round((time.monotonic()-start)*1e6))
    result["grade"] = pi.grade(result)
    return result


def digest(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value)


def integer(value, low, high):
    return type(value) is int and low <= value <= high


def check_turns(row, form):
    turns, status = row["turns"], row["status"]
    require(isinstance(turns, list) and integer(row["elapsed_us"], 1, 255_000_000)
            and sum(t["elapsed_us"] for t in turns) <= row["elapsed_us"] + 4, "Bad task timing")
    for i, turn in enumerate(turns):
        fields = {"prompt_bytes", "prompt_sha256", "elapsed_us"}
        limit = 255_000_000 if i == len(turns)-1 and status == "deadline" else 150_000_000
        require(digest(turn["prompt_sha256"]) and integer(turn["prompt_bytes"], 1, pilot.CAP)
                and integer(turn["elapsed_us"], 0, limit), "Unknown input or exceeded request time")
        if "operation" in turn:
            fields.add("operation")
            if form == "inference":
                fields.update(("input_tokens", "output_tokens"))
                require(integer(turn["input_tokens"], 1, 16384) and integer(turn["output_tokens"], 1, 4096)
                        and turn["input_tokens"] + turn["output_tokens"] <= 16384, "Invalid CPU usage")
            elif form == "tokenize":
                fields.add("prompt_tokens")
                require(integer(turn["prompt_tokens"], 1, 16384), "Invalid token count")
        else:
            require(i == len(turns)-1 and status in ("deadline", "backend_error", "worker_failed"),
                    "Unreported decision")
        require(set(turn) == fields, "Unexpected turn data")


def check_calls(row, form):
    case, task, status = bolt.CASES[row["case"]], row["task"], row["status"]
    calls, turns = row["calls"], row["turns"]
    require(isinstance(calls, list) and len(calls) == len(turns), "Missing decision")
    seen, edits = set(), 0
    versions = {k: pi.worker.proof(v) for k, v in case["files"].items()}
    require(digest(row["project"]) and set(row["files"]) == set(versions)
            and all(digest(v) for v in row["files"].values()), "Invalid project")
    listing = pi.worker.proof("".join(name + "\n" for name in sorted(versions)))
    for i, (call, turn) in enumerate(zip(calls, turns, strict=True)):
        op, ack, last = call["op"], call["ack"], i == len(calls)-1
        fields = {"op", "request_bytes", "ack", "prompt_sha256", "tools_sha256", "system_sha256"}
        require(integer(call["request_bytes"], 1, worker.read.MAX_BODY) and type(ack) is bool and (ack or last)
                and call["prompt_sha256"] == turn["prompt_sha256"]
                and digest(call["tools_sha256"]) and digest(call["system_sha256"])
                and (op in ("withheld", "unreported") or op == turn["operation"]), "Inconsistent operation")
        if op in ("read", "edit"):
            fields.add("path")
            path = call["path"]
            require(path in versions, "Invalid path")
            if op == "edit":
                require(task == "fix" and path in seen and edits < 2, "Unobserved or unauthorized change")
                seen.remove(path)
                edits += 1
            elif ack:
                seen.add(path)
        if op in ("ls", "read", "edit"):
            if ack:
                fields.add("evidence")
                if op == "edit":
                    require(digest(call["evidence"]) and call["evidence"] != versions[path], "Unchanged edit")
                    versions[path] = call["evidence"]
                require(call["evidence"] == (listing if op == "ls" else versions[path]), "Wrong tool result")
        elif op == "finish":
            require(last and ack == (status == "delivered"), "Unconfirmed response")
        elif op == "withheld":
            require(last and not ack and status == "outside_scope" and "operation" in turn, "Missing refusal")
        else:
            require(op == "unreported" and last and not ack and status in ("deadline", "backend_error", "inference"),
                    "Unknown action")
        require(set(call) == fields, "Unexpected tool evidence")
    finished = bool(calls) and calls[-1]["op"] == "finish"
    require(all(digest(row[k]) if finished else row[k] is None for k in ("answer", "refs"))
            and (status != "outside_scope" or calls and calls[-1]["op"] == "withheld")
            and (status != "no_request" or not calls)
            and (status != "decisions" or len(calls) == 4 and all(c["ack"] for c in calls))
            and (status != "delivered" or row["stdout_bytes"] and row["wall_us"] <= 240_000_000)
            and (type(row["metadata_fallback"]) is bool if status == "delivered"
                 else row["metadata_fallback"] is None),
            "Inconsistent outcome")
    if calls and calls[-1]["op"] == "edit" and not calls[-1]["ack"]:
        # A tool can reach the filesystem before its acknowledgement arrives.
        path = calls[-1]["path"]
        versions[path] = row["files"][path]
    require(row["files"] == versions, "Unexpected project change")
    for expected in (case["files"], bolt.corrected(case)):
        matches = row["files"] == {k: pi.worker.proof(v) for k, v in expected.items()}
        require(matches == (row["project"] == pi.worker.project(expected)), "Wrong project digest")
    if form != "inference":
        sequence = ["ls", "read", "finish"] if task == "ask" else ["ls", "read", "edit", "finish"]
        require([c["op"] for c in calls] == sequence, "Wrong scripted control")


def validate_row(row, form):
    """Replay the allowed history and compare observed file and response hashes with the independent oracle."""
    status = row["status"]
    base = {"case", "task", "turns", "elapsed_us", "grade", "status"}
    require(form in FORMS and (row["case"], row["task"]) in TRIALS
            and bolt.wire(row["grade"]) == bolt.wire(pi.grade(row)), "Changed task or grade")
    check_turns(row, form)
    require(form == "inference" or row["grade"]["exact"], "Codex control did not deliver the exact result")
    pi.validate_row(row, form)
    if set(row) == base:
        require(status in ("worker_failed", "deadline", "backend_error"), "Missing observation")
        return
    require(set(row) == base | {"exit", "auxiliary", "metadata_fallback", "answer", "refs", "calls", "files",
                               "project", "stdout_bytes", "stderr_bytes", "wall_us", "child_rss_kib"}
            and status in ("delivered", "outside_scope", "decisions", "deadline", "backend_error", "no_request",
                           "tool_not_confirmed", "invalid_request", "inference", "delivery", "wrong_delivery")
            and (integer(row["exit"], -255, 255) or row["exit"] is None and status == "deadline")
            and integer(row["auxiliary"], 0, 0) and integer(row["wall_us"], 1, row["elapsed_us"])
            and integer(row["child_rss_kib"], 1, 4194304)
            and all(integer(row[k], 0, worker.read.MAX_PIPE) for k in ("stdout_bytes", "stderr_bytes")),
            "Incomplete observation")
    check_calls(row, form)


def summary(rows):
    turns = [t for r in rows for t in r["turns"]]
    reports = [t for t in turns if "input_tokens" in t]
    counts = [t["prompt_tokens"] for t in turns if "prompt_tokens" in t]
    return dict(attempts=len(rows), status=dict(Counter(r["status"] for r in rows)),
                exact_answers=sum(r["task"] == "ask" and r["grade"]["exact"] for r in rows),
                exact_edits=sum(r["task"] == "fix" and r["grade"]["exact"] for r in rows),
                tokenizer_prompts=len(counts), tokenizer_input=sum(counts) if counts else None,
                observed_requests=len(turns), reported_turns=len(reports),
                reported_input=sum(t["input_tokens"] for t in reports) if reports else None,
                reported_output=sum(t["output_tokens"] for t in reports) if reports else None,
                wall_us=sum(r["elapsed_us"] for r in rows))


def _audit(path, expected, controls):
    chain = hashlib.sha256()
    with release.regular(path).open("rb") as stream:
        def read(last=False):
            raw = stream.readline(LIMIT+1)
            value = json.loads(raw)
            require(len(raw) <= LIMIT and isinstance(value, dict) and bolt.wire(value) == raw, "Malformed record")
            if not last:
                chain.update(raw)
            return value

        head = read()
        form = head["config"]["form"]
        require(set(head) == {"config", "setup_us", "controls"} and form in FORMS and expected in (None, form)
                and integer(head["setup_us"], 0, 10**12) and bolt.wire(head["config"]) == bolt.wire(identity(form))
                and set(head["controls"]) == set(FORMS[:FORMS.index(form)])
                and all(digest(v) for v in head["controls"].values())
                and (controls is None or head["controls"] == controls), "Changed protocol or controls")
        rows = []
        for name, task in TRIALS:
            row = read()
            require((row["case"], row["task"]) == (name, task), "Unexpected trial order")
            validate_row(row, form)
            rows.append(row)
        end = dict(summary=summary(rows), digest=chain.hexdigest())
        require(bolt.wire(read(True)) == bolt.wire(end) and not stream.read(1), "Changed summary or digest")
    return rows


def audit(path, expected=None, controls=None):
    try:
        return _audit(path, expected, controls)
    except (AttributeError, TypeError, KeyError, IndexError, RecursionError, OverflowError) as exc:
        raise ValueError("Incomplete Codex evidence") from exc


def capture(model, form, out, controls, smoke=False):
    require(os.sched_getaffinity(0) == ({4} if smoke else {2, 3}) and sys.flags.isolated
            and sys.platform == "linux" and os.uname().machine == "x86_64", "Check CPU affinity and Python -IB")
    cfg = identity(form)
    binary = validate(cfg)
    cap = 4096 * 1048576
    require(all(v == resource.RLIM_INFINITY or v >= cap for v in resource.getrlimit(resource.RLIMIT_AS)),
            "Insufficient address space")
    resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    cli.subreaper()
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.clear()
        os.environ.update(HOME=tmp, TMPDIR=tmp, XDG_CACHE_HOME=tmp, OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1")
        if smoke:
            require(form == "scripted" and not model and not out and not controls, "Invalid smoke test")
            with tempfile.TemporaryFile(dir=tmp) as errors:
                row = trial(binary, Path(tmp), "witness", "fix", form, None, errors)
                errors.seek(0)
                data = errors.read(LIMIT)
            # No CLI logs, adapter prompts, model text or external paths in diagnostics.
            if data:
                print("namespace diagnostic", b"namespace" in data, "worker lines",
                      [int(n) for n in re.findall(rb'File "/measure", line (\d+)', data)])
            print("smoke only", row["status"], "exit", row.get("exit"), "turns", len(row["turns"]),
                  "observed", [(c["op"], c["ack"]) for c in row.get("calls", [])], flush=True)
            validate_row(row, form)
            return
        with out.open("xb") as stream:
            chain, rows = hashlib.sha256(), []

            def emit(obj):
                body = bolt.wire(obj)
                require(len(body) <= LIMIT and stream.write(body) == len(body), "Short write")
                stream.flush()
                os.fsync(stream.fileno())
                chain.update(body)

            start = time.monotonic()
            invoke = pilot.backend(model, 2, form == "tokenize") if form != "scripted" else None
            emit(dict(config=cfg, setup_us=round((time.monotonic()-start)*1e6), controls=controls))
            for name, task in TRIALS:
                with tempfile.TemporaryDirectory(dir=tmp) as home:
                    row = trial(binary, Path(home), name, task, form, invoke)
                emit(row)
                print(form, name, task, row["status"], row["grade"]["exact"],
                      [(t.get("operation"), t.get("input_tokens", t.get("prompt_tokens"))) for t in row["turns"]],
                      flush=True)
                validate_row(row, form)
                rows.append(row)
            require(validate(cfg) == binary and identity(form) == cfg, "Inputs changed")
            emit(dict(summary=summary(rows), digest=chain.hexdigest()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--capture", choices=FORMS)
    mode.add_argument("--audit", type=Path)
    mode.add_argument("--smoke", action="store_true", help="One scripted repair on CPU 4. No reusable evidence.")
    for flag in ("gguf", "out", "scripted", "tokens"):
        parser.add_argument("--" + flag, type=Path)
    args = parser.parse_args()
    if args.smoke:
        if args.out or args.gguf or args.scripted or args.tokens:
            parser.error("--smoke accepts no other options")
        return capture(None, "scripted", None, {}, True)
    if args.capture:
        native = args.capture != "scripted"
        if (not args.out or bool(args.gguf) != native or bool(args.scripted) != native
                or bool(args.tokens) != (args.capture == "inference")):
            parser.error("Use a new --out. Add --gguf and --scripted for model stages and --tokens for inference.")
    elif args.out or args.gguf or (args.tokens and not args.scripted):
        parser.error("Use --audit with optional --scripted and --tokens prerequisites.")
    controls = {}
    for form, path in (("scripted", args.scripted), ("tokenize", args.tokens)):
        if path:
            audit(path, form, controls)
            controls[form] = cli.digest(path)
    if args.capture:
        capture(args.gguf, args.capture, args.out, controls)
    print(json.dumps(summary(audit(args.audit or args.out, args.capture, controls or None)), sort_keys=True))


if __name__ == "__main__":
    main()
