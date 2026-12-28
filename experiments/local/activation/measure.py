#!/usr/bin/env python3
"""Fresh CPU activations and one genuine read-only model decision. Never execute the generated action."""
import argparse
import hashlib
import itertools
import json
import os
from pathlib import Path
import random
import resource
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from variant import ARMS, ROOT, MODEL, HASHES, build, digest, require, verify

WIRE = HERE.parent/"permission-prefix"/"wire.py"
SEED = 546917
MIB = 1 << 20
TRIALS = ("released", "single", "mapped")
CPU = [0, 1]


def encode(x):
    return (json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False)+"\n").encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def observation():
    info = Path("/proc/self/status").read_text().splitlines()
    usage = {s.split(":")[0]: int(s.split()[1]) for s in info
             if s.startswith(("VmHWM:", "VmSize:", "VmRSS:", "VmSwap:", "VmData:", "RssAnon:", "RssFile:", "RssShmem:"))}
    usage["rchar"] = int(Path("/proc/self/io").read_text().splitlines()[0].split()[1])
    return usage


def decision(backend, request, checkpoint):
    start = time.monotonic_ns()
    raw = backend(request, checkpoint)
    elapsed = time.monotonic_ns() - start
    name = raw["action"].get("op")
    return dict(ns=elapsed, input=raw["input_tokens"], output=raw["output_tokens"],
                action=name if name in ("inspect", "discover", "finish", "change", "run") else "other",
                action_sha=sha(encode(raw["action"])))


def child(arm, gguf, directory, load_only, width):
    """Run the actual lazy loader in a process with no task, network, keys or tool dispatcher."""
    require(sys.flags.isolated and sorted(os.sched_getaffinity(0)) == CPU, "Pin CPU 0 and 1, use -IB")
    resource.setrlimit(resource.RLIMIT_AS, (4096*MIB,)*2)
    verify(directory, arm)
    sys.path.insert(0, str(directory))
    import chat
    import peer

    require(Path(chat.__file__) == directory/"chat.py" and Path(peer.__file__) == directory/"peer.py", "Wrong bridge")
    request = None if load_only else peer.strict_object(sys.stdin.buffer.read(131072))
    if request is not None:
        require(set(request) == {"model","response_schema","prompt","max_tokens"}
                and request["model"] == MODEL and request["max_tokens"] == 4096, "Unexpected model input")

    original = peer.llama_backend
    def batches(*args, **kwargs):
        return original(*args, batch_tokens=width, **kwargs)

    if width != 512:
        peer.llama_backend = batches
    start = time.monotonic()
    def guard():
        if time.monotonic() > start+170:
            raise TimeoutError

    # No debug output from an input path reaches a report.
    opts = SimpleNamespace(threads=2, guided=False, reuse_prefix=False)
    with gguf.open("rb") as f:
        selector = chat.LazyModel(peer, f.fileno(), MODEL, opts)
        before = observation()
        origin = time.monotonic_ns()
        backend = selector.load(guard)
        activated = time.monotonic_ns()
        ready = observation()
        calls = []
        if request is not None:
            # No cache slot. Read-only replay after a cold load and again after the first answer.
            calls.append(decision(backend, request, guard))
            calls.append(decision(backend, request, guard))
        require(backend is selector.load(guard) and os.lseek(f.fileno(), 0, os.SEEK_CUR) == 0,
                "Unexpected second backend or descriptor offset")
        final = observation()
    record = dict(load_ns=activated-origin, before=before, ready=ready, final=final, calls=calls)
    sys.stdout.buffer.write(encode(record))


def command(label, width, file, folder, request):
    stmt = [sys.executable, "-IB", __file__, "--gguf", file, "--directory", folder, "--child", label,
            "--width", str(width)] + (["--load-only"] if request is None else [])
    p = subprocess.run(stmt, cwd=folder, input=b"" if request is None else encode(request),
                       env=dict(PATH=os.defpath, HOME=str(folder.parent), OMP_NUM_THREADS="2",
                                OPENBLAS_NUM_THREADS="1", LANG="C.UTF-8"),
                       capture_output=True, timeout=200)
    # This runtime announces the difference between the installed 16k context and training.
    warning = "6a90ef19b11e2cc5fc6b2ad511e0456244e8607b87ad2037d6a3bd14ed7885f7"
    require(p.returncode == 0 and sha(p.stderr) in (sha(b""), warning) and 0 < len(p.stdout) < 16384,
            f"Worker stopped ({p.returncode}, output {len(p.stdout)}, diagnostic bytes {len(p.stderr)})")
    record = json.loads(p.stdout)
    require(encode(record) == p.stdout, "Unexpected worker record")
    return record


def arms(scope):
    if scope == "activation":
        return {arm:(arm,512) for arm in TRIALS}
    if scope == "batch":
        return {f"b{w}":("mapped",w) for w in (512,128,64)}
    if scope == "confirm":
        return {"released":("released",512),"mapped":("mapped",512)}
    raise ValueError("Unknown trial")


def schedule(rounds, scope, seed):
    rng = random.Random(seed)
    treatments = list(arms(scope))
    orders = list(itertools.permutations(treatments))
    rng.shuffle(orders)
    for i in range(rounds+1):
        if i == 0:
            # One labelled warmup per arm, retained, excluded from summaries.
            yield i, rng.sample(treatments, len(treatments))
        else:
            if i > 1 and (i-1) % len(orders) == 0:
                rng.shuffle(orders)
            yield i, list(orders[(i-1) % len(orders)])


def method():
    inputs = (HERE/"measure.py", HERE/"variant.py", HERE/"verified.patch", HERE/"mapped.patch",
              WIRE, ROOT/"formal/check_permissions_runtime.py")
    return {str(f.relative_to(ROOT)):digest(f) for f in inputs}


def sample_request(binary):
    sys.path.insert(0, str(WIRE.parent))
    import wire
    with wire.presentations(binary.resolve(strict=True)) as recorded:
        raw = recorded.requests[0]
        require(wire.coordinates(0)["permission"] == "r" and raw["model"] == MODEL, "Unexpected first decision")
        # A fresh direct decoder cannot inherit a conversation cache key. Resolve this
        # synthetic test to a constant request object and withhold the connection details.
        result = {k:raw[k] for k in ("model", "prompt", "response_schema", "max_tokens")}
        require(0 < len(encode(result)) < 131072 and "cache_scope" not in result, "Invalid test length")
        return result, wire.BINARY


def capture(args):
    require(sys.flags.isolated and args.gguf and sorted(os.sched_getaffinity(0)) == CPU, "Choose pinned CPU and model")
    model = args.gguf.resolve(strict=True)
    require(digest(model) == MODEL and 1 <= args.rounds <= 250 and args.seed > 0, "Incorrect model or run count")
    request, binary = (None, None) if args.load_only else sample_request(args.binary)
    paths = method()
    meta = dict(schema="bolt.activation/1", controls=HASHES, model=MODEL, model_bytes=model.stat().st_size,
                platform=os.uname().machine, kernel=os.uname().release, python=sys.version.split()[0],
                cpu=next(v.split(": ",1)[1] for v in Path("/proc/cpuinfo").read_text().splitlines()
                         if v.startswith("model name")), affinity=CPU, threads=2, context=16384, address_mib=4096,
                runtime="llama-cpp-python 0.3.19 CPU", driver=paths, rounds=args.rounds,
                order_seed=args.seed, scope=args.scope, controller=binary,
                first_request=None if not request else sha(encode(request)))
    with args.capture.open("xb") as out, tempfile.TemporaryDirectory(prefix="bolt-timing-", dir="/tmp") as tmp:
        samples = hashlib.sha256()
        def write(record):
            data = encode(record)
            require(out.write(data) == len(data), "Short record")
            out.flush()
            samples.update(data)

        generated = {k:build(Path(tmp)/k, k) for k in ARMS}
        write(meta)
        for n, order in schedule(args.rounds, args.scope, args.seed):
            for treatment in order:
                source, width = arms(args.scope)[treatment]
                body = command(source, width, model, generated[source], request)
                write(dict(round=n, treatment=treatment, **body))
                print(f"{n}/{args.rounds} {treatment} ready {body['load_ns']/1e6:.1f} ms", flush=True)
        for k in ARMS:
            verify(generated[k], k)
        require(digest(model) == MODEL and paths == method(), "Changed inputs")
        write(dict(sha256=samples.hexdigest()))


def verify_trial(row, arm, header):
    info = ("VmSize", "VmHWM", "VmRSS", "VmSwap", "VmData", "RssFile", "RssAnon", "RssShmem", "rchar")
    n = header["model_bytes"]
    k = 2 if arm == "released" else 1
    reads = row["ready"]["rchar"]-row["before"]["rchar"]
    require(k*n <= reads <= k*n + 64*MIB and 0 < row["load_ns"] < 200_000_000_000,
            "Unexpected model input or duration")
    for stage in ("before","ready","final"):
        v = row[stage]
        require(set(v) == set(info) and all(type(x) is int and x >= 0 for x in v.values())
                and 0 < v["VmRSS"] <= v["VmHWM"] < 4096*1024 and v["VmSize"] <= 4096*1024, "Invalid memory")
    calls = row["calls"]
    require(len(calls) == (2 if header["controller"] else 0), "Missing decision")
    for decision in calls:
        require(1 <= decision["input"] <= 16384 and 1 <= decision["output"] <= 4096
                and decision["input"] + decision["output"] <= 16384 and decision["ns"] > 0
                and len(decision["action_sha"]) == 64, "Missing output or tokens")
    return dict(load_ms=row["load_ns"]/1e6, read_bytes=reads, ready_mib=row["ready"]["VmRSS"]/1024,
                high_mib=row["final"]["VmHWM"]/1024,
                **(dict(first_ms=(row["load_ns"]+calls[0]["ns"])/1e6, second_ms=calls[1]["ns"]/1e6)
                   if calls else {}))


def audit(path):
    from statistics import median
    raw = path.read_bytes()
    require(0 < len(raw) < 8*MIB, "Unexpected length")
    meta, *rows, footer = list(map(json.loads, raw.splitlines()))
    require(raw == b"".join(map(encode, [meta,*rows,footer]))
            and hashlib.sha256(raw[:-len(encode(footer))]).hexdigest() == footer.get("sha256"), "Damaged file")
    require(meta["schema"] == "bolt.activation/1" and meta["model"] == MODEL
            and meta["controls"] == json.loads(encode(HASHES)) and meta["driver"] == method()
            and meta["threads"] == 2 and meta["context"] == 16384 and meta["affinity"] == CPU
            and meta["address_mib"] == 4096 and meta["model_bytes"] == 1117320768 and 1 <= meta["rounds"] <= 250,
            "Outside the fixed setup")
    if meta["first_request"]:
        require(meta["controller"] == "486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10"
                and len(meta["first_request"]) == 64, "Unknown release")
    else:
        require(meta["controller"] is None, "Missing question")
    group = {label:[] for label in arms(meta["scope"])}
    decodes = {label:set() for label in group}
    expected = [(r,key) for r,sequence in schedule(meta["rounds"],meta["scope"],meta["order_seed"])
                for key in sequence]
    for (n, label), row in zip(expected, rows, strict=True):
        require(row["round"] == n and row["treatment"] == label, "Missing or moved operation")
        points = verify_trial(row, arms(meta["scope"])[label][0], meta)
        for action in row["calls"]:
            decodes[label].add((action["input"], action["output"], action["action"], action["action_sha"]))
        if n:
            group[label].append(points)
    def metric(s):
        s = sorted(s)
        return [round(median(s),3), round(s[(len(s)*95+99)//100-1],3)]
    values = {}
    for label, items in group.items():
        metrics = {k:metric(v[k] for v in items) for k in items[0]}
        values[label] = dict(n=len(items), actions=sorted(decodes[label]), **metrics)
    return values


def main():
    a = argparse.ArgumentParser(description=__doc__)
    cmd = a.add_mutually_exclusive_group(required=True)
    cmd.add_argument("--child", choices=ARMS, help=argparse.SUPPRESS)
    cmd.add_argument("--capture", type=Path)
    cmd.add_argument("--audit", type=Path)
    a.add_argument("--scope", choices=("activation","batch","confirm"), default="activation")
    a.add_argument("--rounds", type=int, default=6)
    a.add_argument("--seed", type=int, default=SEED)
    a.add_argument("--binary", type=Path)
    a.add_argument("--gguf", type=Path)
    a.add_argument("--load-only", action="store_true")
    a.add_argument("--directory", type=Path, help=argparse.SUPPRESS)
    a.add_argument("--width", type=int, choices=[512,128,64], default=512, help=argparse.SUPPRESS)
    args = a.parse_args()
    if args.child:
        child(args.child, args.gguf, args.directory, args.load_only, args.width)
        return
    if args.capture:
        os.umask(0o077)
        capture(args)
    print(json.dumps(audit(args.audit or args.capture), indent=2))


if __name__ == "__main__":
    main()
