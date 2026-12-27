#!/usr/bin/env python3
"""Isolated two-harness compatibility check with one pinned local CPU model.

Usage: python3 -IB scripts/pilot/local.py --binary /trusted/bh --codex /trusted/bin/codex --scripted
Neither scripted nor tokenizer-only runs measure model performance.
"""
import argparse
import os
from pathlib import Path
import resource
import signal
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(SCRIPTS.parent / "integrations" / "local"))

import bench_read_task as setup
import edit_task_audit as oracle
import edit_task_peer as edit
import peer
import read_task_peer as read
from read_task_peer import decode, encode, require

PIN = "cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046"
WORKER = HERE / "local_worker.py"
ARMS = ("bolt", "codex")
PER_REQUEST = 150
CAP = 2 * 1024 * 1024


def command(root, binary, arm, task, cycle, model, seconds, help_level, focus=False):
    native = setup.tty.terminal_command(arm, binary, None, root / "worker")
    index = native.index("--")
    prefix = native[:index]
    require(native[index + 1] == "/measure" and (not focus or arm == "bolt")
            and {"--unshare-all", "--clearenv", "--die-with-parent"} <= set(prefix)
            and not {"--share-net", "--bind", "--bind-try", "--dev-bind"} & set(prefix)
            and prefix[prefix.index("--cap-drop") + 1] == "ALL")
    for path, mib in (("/home", 48), ("/tmp", 32), ("/work", 1)):
        at = prefix.index(path) - 1
        require(prefix[at] == "--tmpfs")
        if path == "/work" and task == "read":
            prefix[at:at + 2] = ["--ro-bind", str(root / "project"), "/work"]
        else:
            prefix[at:at] = ["--size", str(mib * 1024 * 1024)]
    prefix += ["--new-session", "--setenv", "TERM", "dumb", "--setenv", "NO_COLOR", "1",
               "--ro-bind", setup.STDLIB, setup.STDLIB, "--ro-bind", setup.LOCAL, "/fixture/peer.py",
               "--ro-bind", root / "contract", edit.CHECKS]
    for module in ("read_task_peer.py", "edit_task_peer.py"):
        prefix += ["--ro-bind", SCRIPTS / module, "/fixture/" + module]
    for path in setup.runtime():
        prefix += ["--ro-bind", path, path]
    return prefix + ["--", setup.PYTHON, "-ISB", "/measure", arm, task, str(cycle), model,
                     str(seconds), help_level, "focus" if focus else "fresh", *native[index+2:]]


def grade(arm, task, cycle, row, focus=False):
    if row["status"] != "complete":
        return False
    expected = 1 if focus else (3 if (task, arm) == ("edit", "codex") else 2)
    require((not focus or arm == "bolt") and row["exit"] == row["auxiliary"] == 0
            and type(row["fallback"]) is bool and len(row["request_bytes"]) == expected)
    if task == "edit":
        before, after = oracle.texts(cycle)
        if arm == "bolt":
            artifact = row["export"]
            require(row["checkout"] == before and artifact["patch"] == oracle.exact_diff(before, after)
                    and artifact["inverse"] == oracle.exact_diff(after, before)
                    and artifact["proof"] == oracle.proof(before, after, artifact["proof"]["checker"]))
        else:
            require(row["checkout"] == after)
    return True


def scripted(arm, task, cycle, turn):
    """Only available to the explicit transport and tokenizer controls."""
    if turn == 0:
        action = (dict(op="inspect", path="label.py", start=1, end=0, query="") if arm == "bolt" else
                  dict(name="exec_command", arguments=dict(cmd="cat /work/label.py")))
    elif task == "read":
        _, answer = read.fixture(cycle)
        action = dict(op="finish", answer=answer, refs=["s1"]) if arm == "bolt" else dict(answer=answer)
    elif turn == 1:
        action = (dict(op="change", base="r0", edits=[dict(span="s1", old=edit.BEFORE, new=edit.AFTER)])
                  if arm == "bolt" else dict(name="exec_command", arguments=edit.edit_arguments(arm)))
    else:
        require((task, arm, turn) == ("edit", "codex", 2))
        action = dict(answer=edit.ANSWER)
    return dict(input_tokens=0, output_tokens=0, action=action)


def backend(path, threads, tokenize):
    import llama_cpp
    require(llama_cpp.__version__ == "0.3.19" and setup.cli.digest(path) == PIN)
    with llama_cpp._utils.suppress_stdout_stderr(disable=False):
        if tokenize:
            class Counted(Exception):
                pass

            class Counter(llama_cpp.Llama):
                def generate(self, tokens, *args, **kwargs):
                    raise Counted(len(tokens))

                def eval(self, tokens):
                    raise RuntimeError("Token counting cannot evaluate.")

            model = Counter(model_path=str(path), vocab_only=True, n_ctx=16384, n_gpu_layers=0,
                            n_threads=1, n_threads_batch=1, verbose=False)
        else:
            identity, decide = peer.llama_backend(path, threads, interrupt_eval=True)
            require(identity == PIN)
        require(not llama_cpp.llama_supports_gpu_offload())

    def invoke(request, checkpoint):
        with llama_cpp._utils.suppress_stdout_stderr(disable=False):
            if not tokenize:
                return decide(request, checkpoint)
            try:
                model.create_chat_completion(messages=[dict(role="user", content=request["prompt"])],
                        response_format=dict(type="json_object", schema=request["response_schema"]),
                        max_tokens=request["max_tokens"], temperature=0)
            except Counted as count:
                return count.args[0]
            raise RuntimeError

    return invoke


def timeout(*_):
    raise TimeoutError


def trial(root, binary, arm, task, args, mode, invoke=None):
    cycle, seconds = args.cycle, args.seconds
    model = PIN if mode != "scripted" else peer.FIXTURE
    focus = bool(args.focus and arm == "bolt")
    argv = command(root, binary, arm, task, cycle, model, seconds, args.help_level, focus)
    turns = []
    row = dict(status="worker_error")
    failed = None
    old = signal.signal(signal.SIGALRM, timeout)
    signal.alarm(seconds + 10)
    start = time.monotonic()
    try:
        with subprocess.Popen(argv, cwd="/", env=setup.cli.HOST_ENV, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
            try:
                for turn in range(4):
                    line = proc.stdout.readline(CAP + 2)
                    require(line.endswith(b"\n") and len(line) <= CAP + 1)
                    frame = decode(line)
                    if set(frame) == {"result"}:
                        row = frame["result"]
                        require(not proc.stdout.read(1) and proc.wait(timeout=5) == 0)
                        break
                    index = turn + int(focus)
                    require(set(frame) == {"request"} and index < (3 if (arm, task) == ("codex", "edit") else 2))
                    request = frame["request"]
                    require(set(request) == {"prompt", "response_schema", "max_tokens"}
                            and request["max_tokens"] == 4096)
                    began = time.monotonic()
                    deadline = min(start + seconds, began + PER_REQUEST)

                    def checkpoint():
                        if time.monotonic() >= deadline or proc.poll() is not None:
                            raise TimeoutError

                    stat = dict(prompt_bytes=len(request["prompt"].encode()),
                                schema_bytes=len(encode(request["response_schema"])))
                    turns.append(stat)
                    try:
                        if mode == "inference":
                            # Same grammar-only opt-in as the local Bolt peer.
                            # Codex uses a separate schema and adapter.
                            if arm == "bolt" and args.operation_first:
                                request["response_schema"] = peer.operation_first(request["response_schema"])
                            reply = invoke(request, checkpoint)
                            stat.update(input_tokens=reply["input_tokens"], output_tokens=reply["output_tokens"])
                        else:
                            if mode == "tokenize":
                                stat["prompt_tokens"] = invoke(request, checkpoint)
                            reply = scripted(arm, task, cycle, index)
                        checkpoint()
                    except Exception:
                        failed = "deadline" if time.monotonic() >= deadline else "backend_error"
                        reply = {}
                    stat.update(elapsed_us=round((time.monotonic() - began) * 1e6))
                    proc.stdin.write(encode(reply) + b"\n")
                    proc.stdin.flush()
                else:
                    raise ValueError
            finally:
                if proc.poll() is None:
                    proc.kill()
        try:
            passed = grade(arm, task, cycle, row, focus)
        except (ValueError, KeyError, TypeError):
            passed = False
            row["status"] = "wrong_artifact"
        if failed:
            row["status"] = failed
        elif passed and len(turns) == len(row["request_bytes"]):
            row["status"] = "pass"
    except TimeoutError:
        row = dict(status="deadline")
    except (ValueError, OSError, subprocess.TimeoutExpired):
        row = dict(status=failed or "worker_error")
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)
        setup.cli.reap()
    # Never persist requests, answers, actual project data or CLI logs.
    keep = {"status", "rejected_action", "exit", "fallback", "wall_us", "child_maxrss_kib", "auxiliary", "request_bytes",
            "stdout_bytes", "stderr_bytes"}
    return dict(arm=arm, task=task, mode=mode, turns=turns, focus=focus,
                **{k: v for k, v in row.items() if k in keep})


def compare(args, root):
    # Paths, home and profile all point at synthetic, disposable state.
    paths = dict(bolt=args.binary.resolve(strict=True), codex=args.codex.resolve(strict=True))
    setup.cli.subreaper()
    setup.tty.profile(root)
    (root / "worker").write_bytes(WORKER.read_bytes())
    (root / "contract").write_bytes(edit.contract())
    (root / "project").mkdir()
    source, _ = read.fixture(args.cycle)
    (root / "project" / "label.py").write_text(source)
    tasks = ("read", "edit") if args.task == "both" else (args.task,)
    arms = ARMS if args.first == "bolt" else ARMS[::-1]
    report = dict(schema="bolt.offline-local-pair/2", eligibility="experimental",
                  starting_evidence="bolt_prefetched_only" if args.focus else "fresh",
                  cycle=args.cycle, help_level=args.help_level, focus=args.focus,
                  bolt_operation_first=args.operation_first,
                  per_request_seconds=PER_REQUEST, process_address_limit_mib=4096,
                  per_arm_seconds=args.seconds, binaries={k: setup.cli.digest(p) for k, p in paths.items()},
                  drivers={p.name: setup.cli.digest(p) for p in (Path(__file__), WORKER, setup.LOCAL,
                           Path(read.__file__), Path(edit.__file__), Path(oracle.__file__),
                           Path(setup.__file__), Path(setup.tty.__file__), Path(setup.cli.__file__))})
    checks = [trial(root, paths[arm], arm, task, args, "scripted") for task in tasks for arm in arms]
    report["scripted"] = checks
    if args.scripted or any(row["status"] != "pass" for row in checks):
        return report
    started = time.monotonic()
    invoke = backend(args.gguf, args.threads, args.tokenize)
    mode = "tokenize" if args.tokenize else "inference"
    report.update(backend="llama-cpp-python/0.3.19", gguf=PIN, threads=args.threads,
                  context=16384, max_tokens=4096, temperature=0, reuse_prefix=False,
                  setup_us=round((time.monotonic() - started) * 1e6))
    report[mode] = [trial(root, paths[arm], arm, task, args, mode, invoke) for task in tasks for arm in arms]
    report["driver_maxrss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--codex", type=Path, required=True)
    parser.add_argument("--task", choices=("read", "edit", "both"), default="read")
    parser.add_argument("--cycle", type=int, choices=range(501), metavar="0..500", default=17)
    parser.add_argument("--first", choices=ARMS, default="bolt")
    parser.add_argument("--help-level", choices=("minimal", "auto", "guided"), default="minimal")
    parser.add_argument("--focus", nargs="?", const="label.py", choices=("label.py",),
                        help="Preload the fixture for Bolt only. A separate treatment.")
    parser.add_argument("--threads", type=int, choices=range(1, 17), metavar="1..16", default=2)
    parser.add_argument("--seconds", type=int, choices=range(10, 601), metavar="10..600", default=300)
    parser.add_argument("--gguf", type=Path)
    parser.add_argument("--operation-first", action="store_true",
                        help="Order the existing Bolt grammar with op first during inference only.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--scripted", action="store_true")
    mode.add_argument("--tokenize", action="store_true")
    mode.add_argument("--inference", action="store_true")
    args = parser.parse_args()
    if args.operation_first and not args.inference:
        parser.error("--operation-first requires CPU inference.")
    if args.scripted == bool(args.gguf):
        parser.error("Supply a local --gguf only for --tokenize or --inference.")
    if sys.platform != "linux" or not sys.flags.isolated:
        parser.error("Use an isolated interpreter with -IB on Linux.")
    # Bound each operator-managed process separately. Never raise an
    # inherited ceiling or represent this as aggregate memory enforcement.
    cap = 4096 * 1024 * 1024
    limits = resource.getrlimit(resource.RLIMIT_AS)
    if any(limit != resource.RLIM_INFINITY and limit < cap for limit in limits):
        parser.error("The local pair requires a 4 GiB per-process address space.")
    resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="local-pair-") as temp:
        os.environ.clear()
        os.environ.update(HOME=temp, XDG_CACHE_HOME=temp, TMPDIR=temp,
                          OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS=str(args.threads))
        report = compare(args, Path(temp))
    print(encode(report).decode())
    if any(row["status"] != "pass" for key in ("scripted", "tokenize", "inference")
           for row in report.get(key, ())):
        raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("Local pair setup failed. Check the Linux sandbox and pinned runtime.") from None
