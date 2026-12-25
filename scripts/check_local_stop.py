#!/usr/bin/env python3
"""Measure interrupt to controller exit and to local backend abandonment separately.

Only the generated source from bench_peer is disclosed. The instrumented child
observes eval checkpoints in the reference peer. The parent records no prompt,
connection details, generated tokens, or key. All clocks use one Linux host.
"""
import argparse
import json
import os
from pathlib import Path
import secrets
import select
import signal
import subprocess
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))


def worker():
    # The worker uses the operator-selected interpreter in isolated mode.
    # Decorate only the decision callable. The ordinary CLI applies its own
    # resource limits and owns the handshake, request and model.
    sys.path.insert(0, str(HERE.parents[1]/"integrations/local"))
    import peer

    serve = peer.serve
    release = peer.NativeCancel.release
    cleared = 0

    def watch_reset(instance, model):
        nonlocal cleared
        pending = instance.cancelled
        try:
            release(instance, model)
        except EOFError:
            if pending and not instance.cancelled:
                cleared += 1
            raise

    peer.NativeCancel.release = watch_reset

    def instrumented(directory, memory, model, decide, key):
        def observe(request, check):
            count = 0
            prior = cleared

            def watched():
                nonlocal count
                check()
                count += 1
                if count == 1:
                    print(time.monotonic_ns(), flush=True)

            try:
                if model == peer.FIXTURE:
                    # Exercise the observer on a finite stand-in for a native
                    # call. No model runs. Exclude these samples from timing.
                    watched()
                    threading.Event().wait(0.15)
                    watched()
                return decide(request, watched)
            except EOFError:
                print(json.dumps([time.monotonic_ns(), count, cleared-prior]), flush=True)
                raise

        serve(directory, memory, model, observe, key)

    peer.serve = instrumented
    del sys.argv[1]
    peer.main()


def read_event(proc, timeout):
    if not select.select([proc.stdout], [], [], timeout)[0]:
        raise TimeoutError("No peer checkpoint")
    return json.loads(proc.stdout.readline())


def observe(args, lab):
    exe = args.binary.resolve(strict=True)
    identity = lab.sha(exe)
    sample = lab.FIXTURE if args.fixture else lab.sha(args.gguf)
    if not args.fixture:
        lab.require(args.sha256 == sample, "Different GGUF")
    args.sha256 = sample
    memory = 128 if args.fixture else args.memory_mib
    with tempfile.TemporaryDirectory(prefix="bh-stop-") as temp:
        root = Path(temp).resolve()
        work = root/"work"
        work.mkdir(mode=0o700)
        (work/lab.PATH).write_text(lab.SOURCE)
        env = dict(PATH=os.defpath, HOME=str(root), TMPDIR=str(root), NO_COLOR="1",
                   BOLT_LOCAL_SECRET=secrets.token_hex(32), OPENBLAS_NUM_THREADS="1",
                   OMP_NUM_THREADS=str(args.threads))
        with lab.session(args, root, env, service=(HERE, "--worker")) as (peer, profile, launch):
            argv = [exe, "--state", root/"state", "--json", "ask", lab.GOALS["ask"], "--read", lab.PATH,
                    "--focus", lab.PATH, "--timeout", "300", "--memory-mib", str(memory+1024),
                    "--provider", "local", "--local-profile", profile]
            samples = []
            for _ in range(args.count):
                with tempfile.TemporaryFile() as output:
                    controller = subprocess.Popen(argv, cwd=work, env=env, stdin=subprocess.DEVNULL,
                                                  stdout=output, stderr=subprocess.PIPE)
                    try:
                        started = read_event(peer, 30)
                        # Give native work time to begin. The peer must still
                        # be inside the same request at the signal.
                        lab.require(not select.select([peer.stdout], [], [], .05)[0]
                                    and controller.poll() is None, "No in-flight evaluation")
                        interrupt = time.monotonic_ns()
                        controller.send_signal(signal.SIGINT)
                        errors = controller.communicate(timeout=5)[1]
                        returned = time.monotonic_ns()
                        lab.require(controller.returncode == 130 and not errors, "Controller did not cancel")
                        output.seek(0)
                        events = list(map(json.loads, output))
                        end = events[-1]
                        r = end["receipt"]
                        lab.require(end["event"] == "terminal" and end["status"] == "cancelled"
                                    and end["exit"] == 130 and not r["host_changes"] and not r["candidate"]
                                    and r["local"]["model"] == sample and r["provider"] == "local"
                                    and r["usage"]["local_requests"] == 1 and r["usage"]["edits"] == 0
                                    and not r["unresolved_effects"] and not r["answer"]
                                    and not any(e["event"] == "patch" for e in events), "Unsafe interruption")
                        stopped, calls, resets = read_event(peer, 150)
                        lab.require(started < interrupt <= stopped and calls >= 1, "Missing peer cancellation")
                        probe = lab.invoke(exe, work, env, ["doctor", "--live", "--probe-local", profile])[-1]
                        lab.require(probe["result"]["authenticated"] and not probe["result"]["inference"],
                                    "Peer did not return to service")
                        row = dict(controller_ns=returned-interrupt, peer_ns=stopped-interrupt,
                                   signal_after_ns=interrupt-started, completed_checkpoints=calls,
                                   native_resets=resets, exit=controller.returncode, reconnected=True, edits=0)
                        samples.append(row)
                        print("controller", round(row["controller_ns"]/1e6, 2), "ms",
                              "peer", round(row["peer_ns"]/1e6, 2), "ms", flush=True)
                    finally:
                        if controller.poll() is None:
                            controller.kill()
                            controller.wait(timeout=5)
                        controller.stderr.close()
            model_rss = lab.peer_memory(peer.pid)
            follow = None
            if args.after:
                if args.after == "fix":
                    (root/"check.json").write_text(json.dumps(lab.CONTRACT))
                follow = lab.trial(exe, work, env, peer, profile, memory, args.after, "focus")
                lab.display(follow)
        lab.require(list(work.iterdir()) == [work/lab.PATH] and (work/lab.PATH).read_text() == lab.SOURCE
                    and lab.sha(exe) == identity and (args.fixture or lab.sha(args.gguf) == args.sha256),
                    "Controller, input or model changed")
    return dict(schema="bolt.peer-stop/3", after=follow, binary=identity, model=sample, fixture=args.fixture,
                count=args.count, batch_tokens=None if args.fixture else args.batch_tokens,
                operation_first=args.operation_first, interrupt_eval=args.interrupt_eval,
                source=lab.fixture_id(), peer=lab.sha(lab.PEER), driver=lab.sha(HERE),
                harness=lab.sha(Path(lab.__file__)), memory_mib=memory, threads=args.threads,
                startup_us=launch, peer_kib=model_rss, samples=samples)


def audit(result):
    import bench_peer as lab
    import re
    lab.batch_size(result, "bolt.peer-stop")
    lab.require(result["source"] == lab.fixture_id()
                and 1 <= result["threads"] <= 16 and 128 <= result["memory_mib"] <= 32768
                and 1 <= len(result["samples"]) == result["count"] <= 20
                and result["fixture"] is (result["model"] == lab.FIXTURE) and result["startup_us"] > 0
                and all(re.fullmatch("[0-9a-f]{64}", result[k]) for k in
                        ("model", "binary", "peer", "driver", "harness")), "Different controller or exercise")
    current = result["schema"] == "bolt.peer-stop/3"
    if current:
        lab.require(type(result["operation_first"]) is bool and
                    not (result["fixture"] and result["operation_first"]), "Invalid grammar mode")
        after = result["after"]
        if after is not None:
            lab.audit_result(result, after)
            lab.require(after["task"] in lab.TASKS and after["mode"] == "focus"
                        and after["usage"]["reported_turns"] >= 1, "Missing fresh model reply")
    else:
        lab.require("after" not in result and "operation_first" not in result,
                    "Legacy run cannot prove a fresh model reply")
    for r in result["samples"]:
        if current:
            lab.require(type(r["native_resets"]) is int and r["native_resets"] in (0, 1) and
                        (result["interrupt_eval"] or not r["native_resets"]), "Unknown native reset")
        else:
            lab.require("native_resets" not in r, "Legacy interruption with a native result")
        lab.require(r["exit"] == 130 and r["reconnected"] is True and r["edits"] == 0
                    and r["completed_checkpoints"] >= 1 and r["signal_after_ns"] >= 50_000_000
                    and 0 < r["controller_ns"] and 0 < r["peer_ns"],
                    "Incomplete interruption or unconfirmed recovery")


def main():
    import bench_peer as lab
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    parser.add_argument("--count", type=int, default=3)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--batch-tokens", type=int, default=512)
    parser.add_argument("--interrupt-eval", action="store_true")
    parser.add_argument("--after", choices=lab.TASKS,
                        help="Submit a fresh task to the same model process after all cancellations")
    parser.add_argument("--operation-first", action="store_true")
    parser.add_argument("--memory-mib", type=int, default=4096)
    model = parser.add_mutually_exclusive_group(required=True)
    model.add_argument("--audit", type=Path)
    model.add_argument("--gguf", type=Path)
    model.add_argument("--fixture", action="store_true")
    parser.add_argument("--sha256")
    args = parser.parse_args()
    if args.audit:
        result = json.loads(args.audit.read_bytes())
        audit(result)
        print(len(result["samples"]), "cancellations and fresh handshakes", "fixture" if result["fixture"] else "GGUF")
        return
    if not args.out or not args.binary:
        parser.error("Capture requires --binary and --out")
    if args.fixture and (args.operation_first or args.interrupt_eval):
        parser.error("Grammar and evaluation experiments require a GGUF")
    if not 1 <= args.batch_tokens <= 512 or (args.fixture and args.batch_tokens != 512):
        parser.error("Use 1–512 batch tokens for a GGUF and the default for fixtures")
    if (not 1 <= args.count <= 20 or not 1 <= args.threads <= 16 or not 128 <= args.memory_mib <= 32768
            or (args.gguf and not args.sha256)):
        parser.error("Check the count, thread limit, memory or expected model digest")
    with args.out.open("x") as out:
        result = observe(args, lab)
        json.dump(result, out, indent=2)
        out.write("\n")
    audit(result)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        worker()
    else:
        main()
