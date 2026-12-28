"""Pi compatibility boundary for the frozen project chat tasks. Never use an account or external endpoint."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import signal
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent/"pilot"))

import archived10
import local_transfer as bolt
import local_pi_transfer_worker as worker
import revision3_cli as release
import local as pilot
from compare import require

cli = release.cli
WORKER = Path(worker.__file__)
NODE = release.CODEX/"runtimes/codex-primary-runtime/dependencies/node/bin/node"
FORMS = ("scripted", "tokenize", "inference")


def identity(form, *, archived=False):
    checksum = archived10.recorder if archived else cli.digest
    historical = release.header("terminal")
    binaries = dict(historical["binaries"]["pi"], modules=release.PI_TREE)
    files = [HERE, WORKER, pilot.WORKER, bolt.HERE, release.HERE, release.read.PEER, release.edit.WORKER,
             *(Path(m.__file__) for m in (pilot, cli, release.read, release.tty))]
    return dict(schema="bolt.local-pi-transfer/1", form=form, fixture=bolt.sha(bolt.wire(bolt.CASES)),
                package=binaries, version=historical["versions"]["pi"], lock=release.PI_LOCK,
                bwrap=historical["drivers"]["bwrap"], inputs={f.name: checksum(f) for f in files},
                model=None if form == "scripted" else bolt.MODEL, cpu=[2, 3], runtime="llama-cpp-python 0.3.19 CPU",
                threads=2, context=16384, max_tokens=4096, temperature=0, reuse_prefix=False,
                seconds=240, decisions=4, request_seconds=150, process_address_mib=4096)


def validate(stage, cfg):
    pi = (stage/"pi"/cli.PI).resolve(strict=True)
    info = dict(cli.pinned(pi), modules=cli.modules(pi), node=cli.pinned(NODE))
    require(info == cfg["package"] and cli.digest(stage/"pi/package-lock.json") == cfg["lock"]
            and cli.digest(cli.BWRAP) == cfg["bwrap"]
            and {k: cli.digest(Path(k)) for k in cli.LIBRARIES} == release.header("terminal")["drivers"]["libraries"]
            and cli.digest(bolt.lab.PEER) == bolt.PEER, "Different Pi, Node, Linux sandbox or CPU peer")
    return pi


def command(pi, root, task):
    argv = cli.sandbox("pi", pi, node=NODE, launcher=WORKER)
    k = argv.index("--")
    prefix = argv[:k]
    require(argv[k+1] == "/measure" and {"--unshare-all", "--clearenv", "--new-session",
            "--die-with-parent"} <= set(prefix) and prefix[prefix.index("--cap-drop")+1] == "ALL"
            and not {"--share-net", "--bind", "--bind-try", "--dev-bind"} & set(prefix), "Missing isolation")
    for path, mib in (("/home", 48), ("/tmp", 32), ("/work", 1)):
        pos = prefix.index(path)-1
        require(prefix[pos] == "--tmpfs", "Unexpected namespace")
        if path == "/work" and task == "ask":
            prefix[pos:pos+2] = ["--ro-bind", root/"project", path]
        else:
            prefix[pos:pos] = ["--size", str(mib*1048576)]
    for path in (release.read.STDLIB, *(p for p in release.read.runtime() if p.name != "cat")):
        prefix.extend(["--ro-bind", path, path])
    for name in ("passwd", "group"):
        prefix.extend(["--ro-bind", root/name, "/etc/"+name])
    for path in (pilot.WORKER, release.read.PEER, release.edit.WORKER):
        prefix.extend(["--ro-bind", path, "/fixture/"+path.name])
    return [*prefix, "--ro-bind", root/"spec.json", "/test.json",
            "--", release.read.PYTHON, "-ISB", "/measure", *argv[k+2:]]


def scripted(case, task, index):
    if index == 0:
        return dict(name="ls", arguments=dict(path="."))
    if index == 1:
        return dict(name="read", arguments=dict(path=case["path"]))
    if task == "ask":
        return dict(answer=case["old"], refs=[case["path"]+":"+str(case["line"])])
    if index == 2:
        path, line = case["path"], case["line"]-1
        edit = dict(oldText=case["files"][path].splitlines()[line], newText=bolt.corrected(case)[path].splitlines()[line])
        return dict(name="edit", arguments=dict(path=path, edits=[edit]))
    return dict(answer="Updated the requested assignment.", refs=[])


def classify(action):
    if not isinstance(action, dict):
        return "unknown"
    if "answer" in action:
        return "finish"
    return action.get("name") if action.get("name") in ("read", "ls", "edit") else "unknown"


def grade(row):
    case = bolt.CASES[row["case"]]
    ask = row["task"] == "ask"
    original = worker.project(case["files"])
    changed = worker.project(bolt.corrected(case))
    read = any(c["op"] == "read" and c["ack"] and c["path"] == case["path"] for c in row.get("calls", []))
    edit = any(c["op"] == "edit" and c["ack"] and c["path"] == case["path"] for c in row.get("calls", []))
    delivered = row["status"] == "delivered" and row["exit"] == row["auxiliary"] == 0
    if ask:
        expected = case["path"]+":"+str(case["line"])
        answer = row.get("answer") == worker.proof(case["old"])
        cited = row.get("refs") in [bolt.sha(pilot.encode([p+expected])) for p in ("", "/work/", "./")]
        return dict(read=read, answered=answer, cited=cited, exact=delivered and read and answer and cited
                    and row["project"] == original)
    return dict(read=read, edited=edit, exact=delivered and read and edit and row["project"] == changed)


def trial(pi, root, case_id, task, form, invoke):
    case = bolt.CASES[case_id]
    release.tty.profile(root)
    spec = dict(files=case["files"], goal=case[task], edit=task == "fix",
                model=bolt.MODEL if form != "scripted" else "offline-fixture")
    (root/"spec.json").write_bytes(pilot.encode(spec))
    project = root/"project"
    project.mkdir()
    if task == "ask":
        for name, body in spec["files"].items():
            (project/name).write_bytes(body.encode())
    argv = command(pi, root, task)
    turns = []
    result = dict(status="worker_failed")
    start = time.monotonic()
    failure = None
    old = signal.signal(signal.SIGALRM, pilot.timeout)
    signal.alarm(250)
    try:
        with subprocess.Popen(argv, cwd="/", env=cli.HOST_ENV, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as proc:
            try:
                for index in range(5):
                    line = proc.stdout.readline(pilot.CAP+2)
                    require(line.endswith(b"\n") and len(line) <= pilot.CAP+1, "Worker protocol")
                    frame = pilot.decode(line)
                    if set(frame) == {"result"}:
                        result = frame["result"]
                        require(proc.wait(timeout=5) == 0 and not proc.stdout.read(1), "Incomplete delivery")
                        break
                    request = frame["request"]
                    require(index < 4 and request["response_schema"] == worker.schema(spec["edit"])
                            and request["max_tokens"] == 4096 and request["prompt"].startswith(worker.ADAPTER),
                            "Unapproved request")
                    stats = dict(prompt_bytes=len(request["prompt"].encode()))
                    turns.append(stats)
                    began = time.monotonic()
                    deadline = min(start+240, began+150)

                    def checkpoint():
                        if time.monotonic() >= deadline or proc.poll() is not None:
                            raise TimeoutError

                    try:
                        if form == "inference":
                            response = invoke(request, checkpoint)
                            stats.update(input_tokens=response["input_tokens"], output_tokens=response["output_tokens"])
                        else:
                            if form == "tokenize":
                                stats["prompt_tokens"] = invoke(request, checkpoint)
                            response = dict(input_tokens=0, output_tokens=0, action=scripted(case, task, index))
                        stats["operation"] = classify(response["action"])
                        checkpoint()
                    except Exception:
                        failure = "deadline" if time.monotonic() >= deadline else "backend_error"
                        response = {}
                    stats.update(elapsed_us=round((time.monotonic()-began)*1e6))
                    proc.stdin.write(pilot.encode(response)+b"\n")
                    proc.stdin.flush()
            finally:
                if proc.poll() is None:
                    proc.kill()
    except TimeoutError:
        failure = "deadline"
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        failure = failure or "worker_failed"
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)
        cli.reap()
    if failure:
        result["status"] = failure
    result.update(case=case_id, task=task, turns=turns, elapsed_us=round((time.monotonic()-start)*1e6))
    result["grade"] = grade(result)
    return result


def validate_row(row, form):
    require(row["grade"] == grade(row) and len(row["turns"]) <= 4 and 0 < row["elapsed_us"] <= 255_000_000,
            "Changed result or limits")
    if row["status"] == "delivered":
        require(0 < len(row["calls"]) == len(row["turns"]) and row["calls"][-1]["op"] == "finish"
                and all(c["ack"] and c["op"] in ("ls", "read", "edit") for c in row["calls"][:-1])
                and row["exit"] == row["auxiliary"] == 0, "Failed delivery")
        require(all(turn["operation"] == c["op"] for turn, c in zip(row["turns"], row["calls"], strict=True)),
                "Wrong tool")
    for turn in row["turns"]:
        require(0 < turn["prompt_bytes"] <= pilot.CAP and 0 <= turn["elapsed_us"]
                and (turn.get("operation") in ("finish", "ls", "read", "edit", "unknown")
                     or row["status"] in ("worker_failed", "deadline", "backend_error")), "Unknown turn")
        if form == "inference" and "operation" in turn:
            require(0 < turn["input_tokens"] <= 16384 and 0 < turn["output_tokens"] <= 4096, "Missing token usage")
        if form == "tokenize" and "operation" in turn:
            require(0 < turn["prompt_tokens"] <= 16384, "Invalid token count")
    if form != "inference":
        require(row["grade"]["exact"], "Scripted Pi control failed")


def audit(path, expected=None):
    chain = hashlib.sha256()
    with path.open("rb") as stream:
        def read(last=False):
            body = stream.readline(65537)
            obj = json.loads(body)
            require(len(body) <= 65536 and bolt.wire(obj) == body, "Malformed row")
            if not last:
                chain.update(body)
            return obj
        head = read()
        form = head["config"]["form"]
        pins = head["config"].get("inputs", {})
        recorded = isinstance(pins, dict) and pins.get(HERE.name) == archived10.pinned(HERE)
        candidate = identity(form, archived=True) if recorded else identity(form)
        require(form in FORMS and (expected is None or form == expected)
                and bolt.wire(head["config"]) == bolt.wire(candidate), "Changed inputs")
        rows = []
        for case, task in bolt.TRIALS:
            row = read()
            require((row["case"], row["task"]) == (case, task), "Trial order")
            validate_row(row, form)
            rows.append(row)
        require(read(True) == dict(digest=chain.hexdigest(), exact=sum(r["grade"]["exact"] for r in rows))
                and not stream.read(1), "Changed Pi results")
    return rows


def capture(stage, model, form, out):
    require(os.sched_getaffinity(0) == {2, 3} and sys.flags.isolated, "Use taskset -c 2,3 and Python -IB")
    cfg = identity(form)
    pi = validate(stage, cfg)
    cap = 4096*1048576
    require(all(v == resource.RLIM_INFINITY or v >= cap for v in resource.getrlimit(resource.RLIMIT_AS)),
            "Insufficient address space")
    resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    cli.subreaper()
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as tmp, out.open("xb") as stream:
        os.environ.clear()
        os.environ.update(HOME=tmp, TMPDIR=tmp, XDG_CACHE_HOME=tmp, OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1")
        start = time.monotonic()
        invoke = pilot.backend(model, 2, form == "tokenize") if form != "scripted" else None
        chain = hashlib.sha256()

        def emit(obj):
            body = bolt.wire(obj)
            require(stream.write(body) == len(body), "Short write")
            stream.flush()
            os.fsync(stream.fileno())
            chain.update(body)

        emit(dict(config=cfg, setup_us=round((time.monotonic()-start)*1e6)))
        for case, task in bolt.TRIALS:
            with tempfile.TemporaryDirectory(dir=tmp) as home:
                row = trial(pi, Path(home), case, task, form, invoke)
            emit(row)
            print(form, case, task, row["status"], row["grade"]["exact"],
                  [(s.get("operation"), s.get("input_tokens", s.get("prompt_tokens"))) for s in row["turns"]],
                  flush=True)
            validate_row(row, form)
        require(pi == validate(stage, cfg) and identity(form) == cfg, "Registry changed")
        emit(dict(digest=chain.hexdigest(), exact=sum(r["grade"]["exact"] for r in audit_rows(out))))


def audit_rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()[1:]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    opts = parser.add_mutually_exclusive_group(required=True)
    opts.add_argument("--capture", choices=FORMS)
    opts.add_argument("--audit", type=Path)
    parser.add_argument("--stage", type=Path)
    parser.add_argument("--gguf", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--scripted", type=Path)
    parser.add_argument("--tokens", type=Path)
    args = parser.parse_args()
    if args.capture:
        if not args.out or not args.stage or (args.capture != "scripted" and (not args.scripted or not args.gguf)):
            parser.error("Supply the pinned stage and a new output. Add scripted control and GGUF for native trials.")
        if args.capture != "scripted":
            audit(args.scripted, "scripted")
        if args.capture == "inference":
            if not args.tokens:
                parser.error("Supply the tokenizer-only transcript with --tokens.")
            audit(args.tokens, "tokenize")
        capture(args.stage, args.gguf, args.capture, args.out)
    rows = audit(args.audit or args.out)
    print("exact", sum(row["grade"]["exact"] for row in rows), "attempts", len(rows))


if __name__ == "__main__":
    main()
