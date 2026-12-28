#!/usr/bin/env python3
"""Offline PTY experiment. Vary opening evidence and decoding independently."""
import argparse
from collections import Counter
import hashlib
import importlib.util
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
from bench_decoder import PEER, SOURCE, CPUS, lab, require, sha, wire

# Keep the pilot fixtures and strict delivered-result grade fixed. Load a
# separate instance to avoid modifying any other study's pins or CLI.
def referee():
    path = HERE.with_name("local_transfer.py")
    require(lab.sha(path) == SOURCE, "Referee changed")
    spec = importlib.util.spec_from_file_location("opening_referee", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


project = referee()
project.CHECKER = "8a7d1448272167a2f62d7dffe9c476111af6f2e669081209bcba29f7d89f57ef"
project.EXE = "915907f315ff2889e4af64234eca59d25af790603a7191666b3f116ceb16b9af"
ARMS = ("scripted", "ordinary", "guided", "choices")
# Fresh numeric and string assignments. The rest are previously exposed.
project.CASES.update({
    "backoff": dict(
        path="policy.py", line=4, symbol="DELAY_MS", old="120", new="350",
        files={"api.py": "MAX_AGE = 120\n", "policy.py": "# Retry settings\nMAX_ATTEMPTS = 4\n\nDELAY_MS = 120\n",
               "queue.py": "MIN_WAIT = 120\nMAX_WAIT = 350\n"},
        ask="How many milliseconds is DELAY_MS? Cite where it is assigned. Reply with just the digits.",
        fix="Change DELAY_MS to 350 instead of 120. Keep every unrelated setting."),
    "locale": dict(
        path="profile.ts", line=3, symbol="defaultLocale", old="es-MX", new="en-GB",
        files={"profile.ts": 'export const origin = "es-MX";\n\nexport const defaultLocale = "es-MX";\n',
               "labels.ts": "export const product = 'Slate';\n", "fallback.ts": 'export const alternate = "es-MX";\n'},
        ask="Give me the value of defaultLocale without quotes or any other text. Cite the assignment.",
        fix="Set defaultLocale to en-GB in place of es-MX. Preserve all other values."),
})
TRIALS = project.TRIALS + (("backoff", "ask"), ("backoff", "fix"), ("locale", "fix"), ("locale", "ask"))
raw_command = project.task_command


def config(arm):
    require(arm in ARMS, "Unknown arm")
    base = project.config("scripted" if arm == "scripted" else "default")
    level = "auto" if arm == "ordinary" else "guided"
    return dict(base, schema="bolt.opening/1", arm=arm, help_level=level, checker=project.CHECKER,
                peer=PEER, referee=SOURCE, driver=lab.sha(HERE), control=lab.sha(HERE.with_name("bench_decoder.py")),
                cpu=CPUS, operation_first=arm != "scripted", guide=arm == "choices",
                order=TRIALS[::-1] if arm == "choices" else TRIALS)


def serve(arm):
    cfg = config(arm)
    sys.path.insert(0, str(lab.PEER.parent))
    import peer
    require(sorted(os.sched_getaffinity(0)) == CPUS and lab.sha(lab.PEER) == PEER, "Wrong runtime")
    original = peer.llama_backend

    def observe(request, checkpoint, decide=None):
        prompt = request["prompt"]
        ctx = peer.strict_object(prompt.removesuffix("\n").rsplit("\n", 1)[-1])
        name, task = next((n, t) for n, t in TRIALS if ctx["goal"] == project.CASES[n][t])
        case = project.CASES[name]
        write = task == "fix"
        require(ctx["permissions"] == dict(project_edits=write, live=False, host_commands=False)
                and ctx["mode"] == ("chat" if write else "ask") and ctx["continued"] is False
                and [f["path"] for f in ctx["files"]] == sorted(case["files"]), "Wrong authority")
        log = Path(name+"-"+task+".log")
        first = not log.exists()
        entry = dict(initial=sha(prompt.encode()) if first else None, extra=0, bytes=len(prompt.encode()))
        if first and cfg["help_level"] == "guided":
            observation, = ctx["recent"]
            view = observation["result"]
            require(observation["op"] == "inspect" and view["base"] == ctx["base"] == "r0"
                    and view["start"] == view["end"] == case["line"] and view["path"] == case["path"]
                    and view["text"] == case["files"][case["path"]].splitlines(True)[case["line"]-1]
                    and view["editable"] is write and view["span"] == "s1" and "s1" in ctx["response"]
                    and ('"change"' in ctx["response"]) is write, "Missing opening or incorrect example")
            entry["read"] = sha(view["text"].encode())
        elif first:
            require(not ctx["recent"] and "response" not in ctx, "Unexpected opening")
        # The unmodified peer sees only the request from Rust. No reference
        # solution, expected filename, source excerpt or span is added here.
        with log.open("ab") as out:
            out.write(wire(entry))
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
                "Unexpected model or treatment")
        identity, sample = original(*args, **kwargs)
        return identity, lambda req, check: observe(req, check, sample)

    peer.llama_backend = native
    peer.decide_fixture = observe
    sys.argv = sys.argv[2:]
    if cfg["guide"]:
        sys.argv.append("--guide-actions")
    peer.main()


def check(row, arm):
    case = project.CASES[row["case"]]
    guided = arm != "ordinary"
    limits = dict(row["limits"])
    require(limits.pop("help_level", "auto") == ("guided" if guided else "auto"), "Wrong help level")
    project.check(dict(row, limits=limits), "scripted" if arm == "scripted" else "default")
    for i, entry in enumerate(row["actions"]):
        expected = set(("op", "initial", "extra", "bytes"))
        if "op" not in entry:
            expected.remove("op")
        if not i and guided:
            expected.add("read")
            line = case["files"][case["path"]].splitlines(True)[case["line"]-1]
            require(sha(line.encode()) == entry.get("read"), "Wrong first evidence")
        require(expected == set(entry) and 0 < entry["bytes"] <= 65536
                and (not i or entry["initial"] is None), "Unexpected action data")
    if arm == "scripted":
        ops = ["finish"] if row["task"] == "ask" else ["change", "finish"]
        require([a["op"] for a in row["actions"]] == ops, "Unexpected script or missing opening")


def summary(rows):
    return dict(project.summary(rows),
                new_delivered=sum(r["grade"]["delivered"] for r in rows if r["case"] in ("backoff", "locale")),
                all_prompt_bytes=sum(a["bytes"] for row in rows for a in row["actions"]),
                initial=Counter(r["actions"][0].get("op", "unknown") for r in rows))


def capture(binary, model, arm, out):
    binary = binary.resolve(strict=True)
    cfg = config(arm)
    fixture = arm == "scripted"
    require(sorted(os.sched_getaffinity(0)) == CPUS and lab.sha(binary) == cfg["binary"]
            and lab.sha(lab.PEER) == PEER and (not model if fixture else model and lab.sha(model) == cfg["model"]),
            "Wrong binary, CPUs, peer or model")
    args = SimpleNamespace(python=Path(sys.executable), fixture=fixture, gguf=model, memory_mib=cfg["memory_mib"],
                           threads=2, batch_tokens=512, sha256=cfg["model"], operation_first=cfg["operation_first"])
    def command(state, profile):
        return [*raw_command(state, profile), "--help-level", cfg["help_level"]]
    project.task_command = command
    with tempfile.TemporaryDirectory() as tmp, out.open("xb") as stream:
        root = Path(tmp)
        key = secrets.token_hex(32)
        chain = hashlib.sha256()
        def emit(row):
            data = wire(row)
            require(stream.write(data) == len(data), "Short write")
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
        require(config(arm) == cfg and lab.sha(binary) == cfg["binary"] and lab.sha(lab.PEER) == PEER, "Source drift")
        emit(dict(finished_ns=time.time_ns(), summary=summary(rows), digest=chain.hexdigest()))


def audit(path, expected=None):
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
        require((expected is None or arm == expected) and header["launch_us"] > 0 and header["started_ns"] > 0
                and wire(header["config"]) == wire(config(arm)), "Changed experiment identity")
        rows = []
        for name, task in config(arm)["order"]:
            row = take()
            require((row["case"], row["task"]) == (name, task) and not any(r["id"] == row["id"] for r in rows),
                    "Missing or repeated task")
            check(row, arm)
            rows.append(row)
        end = take(True)
        require(not stream.read(1) and end["digest"] == chain.hexdigest()
                and end["finished_ns"] > header["started_ns"] and wire(end["summary"]) == wire(summary(rows)),
                "Missing or altered summary")
    return rows


def compare(rows, control):
    def prompts(group):
        return {(r["case"], r["task"]): r["actions"][0]["initial"] for r in group}
    require(len(rows) == len(control) == len(TRIALS) and prompts(rows) == prompts(control),
            "Guided presentation mismatch")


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
    parser.add_argument("--pair", type=Path, help="Audit choices against a guided control")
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
        compare(rows, audit(args.pair, "guided"))
    print(json.dumps(summary(rows), sort_keys=True))


if __name__ == "__main__":
    main()
