#!/usr/bin/env python3
"""Measure output choices without changing prompt bytes, authority, or the task grade."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time
from types import SimpleNamespace

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import local_transfer as project
from local_transfer import CASES, TRIALS, lab, require, sha, wire

ARMS = ("scripted", "ordered", "choices")
PEER = "8de03fc7cefc941ef758c63cf29e81221b050399ec6dece1e884ddfb63428d3a"
SOURCE = "acf0f5d8ce205df325b1615741b72cefb01f7e7b5ac99380c6089412a046300e"
CPUS = [0, 1]


def configuration(arm):
    require(arm in ARMS and lab.sha(project.HERE) == SOURCE, "Unknown treatment or project protocol")
    cfg = project.config("scripted" if arm == "scripted" else "default")
    return dict(cfg, schema="bolt.decoder/1", arm=arm, cpu=CPUS, driver=lab.sha(HERE), referee=SOURCE,
                peer=PEER, operation_first=arm != "scripted", guide=arm == "choices",
                order=list(reversed(TRIALS)) if arm == "ordered" else TRIALS)


def serve(arm):
    """Accept only this experiment's exact generated projects. No shell or execution."""
    sys.path.insert(0, str(lab.PEER.parent))
    import peer
    original = peer.llama_backend
    cfg = configuration(arm)
    require(sorted(os.sched_getaffinity(0)) == CPUS and lab.sha(lab.PEER) == PEER, "Peer changed")

    def observe(request, checkpoint, decide=None):
        prompt = request["prompt"]
        ctx = peer.strict_object(prompt.removesuffix("\n").rsplit("\n", 1)[-1])
        name, task = next((n, t) for n, t in TRIALS if ctx["goal"] == CASES[n][t])
        case = CASES[name]
        write = task == "fix"
        require(ctx["permissions"] == dict(project_edits=write, live=False, host_commands=False)
                and ctx["mode"] == ("chat" if write else "ask")
                and [f["path"] for f in ctx["files"]] == sorted(case["files"]), "Wrong authority")
        # The referee's task, path and expected results are invisible to sampling.
        with Path(name+"-"+task+".log").open("ab") as out:
            out.write(wire(dict(extra=0, initial=sha(prompt.encode()) if not ctx["recent"] else None)))
            out.flush()
            if decide is None:
                result = dict(action=project.scripted(ctx, case, task), input_tokens=0, output_tokens=0)
            else:
                result = decide(request, checkpoint)
            op = project.describe(result["action"], case)
            out.write(wire(dict(op=op)))
            if op == "run-withheld":
                raise ValueError
            return result

    def native(*args, **kwargs):
        import llama_cpp
        require(llama_cpp.__version__ == "0.3.19" and not llama_cpp.llama_supports_gpu_offload()
                and not kwargs.get("reuse_prefix") and not kwargs.get("action_layout")
                and kwargs.get("op_first") is True and kwargs.get("guide") is cfg["guide"],
                "Unknown runtime or treatment")
        identity, sample = original(*args, **kwargs)
        return identity, lambda req, check: observe(req, check, sample)

    peer.llama_backend = native
    peer.decide_fixture = observe
    sys.argv = sys.argv[2:]
    if cfg["guide"]:
        sys.argv.append("--guide-actions")
    peer.main()


def check(row, arm):
    project.check(row, "scripted" if arm == "scripted" else "default")


def capture(binary, model, arm, out):
    binary = binary.resolve(strict=True)
    cfg = configuration(arm)
    fixture = arm == "scripted"
    require(sorted(os.sched_getaffinity(0)) == CPUS and lab.sha(binary) == project.EXE
            and lab.sha(lab.PEER) == PEER and (not model if fixture else model and lab.sha(model) == project.MODEL),
            "Wrong binary, CPUs, peer or model")
    args = SimpleNamespace(python=Path(sys.executable), fixture=fixture, gguf=model, memory_mib=cfg["memory_mib"],
                           threads=2, batch_tokens=512, sha256=cfg["model"], operation_first=cfg["operation_first"])
    with tempfile.TemporaryDirectory() as tmp, out.open("xb") as stream:
        root = Path(tmp)
        key = secrets.token_hex(32)
        chain = hashlib.sha256()
        def emit(row):
            data = wire(row)
            require(stream.write(data) == len(data), "Short observation")
            chain.update(data)
            stream.flush()
            os.fsync(stream.fileno())
        env = dict(HOME=tmp, PATH="", TMPDIR=tmp, OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1",
                   BOLT_LOCAL_SECRET=key)
        rows = []
        with lab.session(args, root, env, service=("-B", HERE, "--serve", arm)) as (proc, profile, launch):
            emit(dict(config=cfg, launch_us=launch, started_ns=time.time_ns()))
            for name, task in cfg["order"]:
                row = project.trial(binary, root/(name+task), proc, profile, key, name, task)
                emit(row)
                check(row, arm)
                rows.append(row)
                print(arm, name, task, row["status"], row["grade"]["delivered"], round(row["wall_us"]/1e6, 2),
                      [a.get("op") for a in row["actions"]], flush=True)
        require(configuration(arm) == cfg and lab.sha(binary) == project.EXE and lab.sha(lab.PEER) == PEER,
                "Inputs changed")
        emit(dict(finished_ns=time.time_ns(), summary=project.summary(rows), digest=chain.hexdigest()))


def audit(path, expected):
    chain = hashlib.sha256()
    with path.open("rb") as stream:
        def take(final=False):
            data = stream.readline(65537)
            obj = json.loads(data)
            require(len(data) <= 65536 and wire(obj) == data, "Oversized or malformed row")
            if not final:
                chain.update(data)
            return obj
        header = take()
        arm = header["config"]["arm"]
        require((expected is None or arm == expected) and header["launch_us"] > 0
                and wire(header["config"]) == wire(configuration(arm)), "Changed trial identity")
        rows = []
        for name, task in configuration(arm)["order"]:
            row = take()
            require((row["case"], row["task"]) == (name, task) and not any(r["id"] == row["id"] for r in rows),
                    "Missing or repeated task")
            check(row, arm)
            rows.append(row)
        end = take(True)
        require(not stream.read(1) and end["digest"] == chain.hexdigest()
                and end["finished_ns"] > header["started_ns"] and wire(end["summary"]) == wire(project.summary(rows)),
                "Missing or altered summary")
    return rows


def paired(rows, control):
    def prompts(group):
        return {(r["case"], r["task"]): r["actions"][0]["initial"] for r in group}
    require(len(rows) == len(control) == len(TRIALS) and prompts(rows) == prompts(control),
            "Unequal initial prompt bytes")


def main():
    if sys.argv[1:2] == ["--serve"]:
        serve(sys.argv[2])
        return
    parser = argparse.ArgumentParser(description=__doc__)
    op = parser.add_mutually_exclusive_group(required=True)
    op.add_argument("--capture", choices=ARMS)
    op.add_argument("--audit", type=Path)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--gguf", type=Path)
    parser.add_argument("--scripted", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--pair", type=Path, help="Audit choices against this ordered control")
    args = parser.parse_args()
    if args.capture:
        if not args.binary or not args.out or args.pair:
            parser.error("Select --binary and a new --out path.")
        if args.capture != "scripted":
            if not args.gguf or not args.scripted:
                parser.error("Run the scripted controls first. Supply --scripted and --gguf.")
            audit(args.scripted, "scripted")
        os.umask(0o077)
        capture(args.binary, args.gguf, args.capture, args.out)
    rows = audit(args.audit or args.out, "choices" if args.pair else args.capture)
    if args.pair:
        paired(rows, audit(args.pair, "ordered"))
    print(json.dumps(project.summary(rows), sort_keys=True))


if __name__ == "__main__":
    main()
