#!/usr/bin/env python3
"""Synthetic Sandboxed alpha.10 chats, one cold offline worker per trial. Replay needs only Python."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import random
import resource
import secrets
import select
import shutil
import subprocess
import sys
import tempfile
import termios
import time

LAB = Path(__file__).resolve().parent
ROOT = LAB.parents[2]
SCRIPTS = ROOT / "scripts"
sys.path[:0] = [str(LAB), str(SCRIPTS)]
from cases import CASES, CONTROLS, script
from check_chat import terminal
from check_statusline import AT_INPUT, START, Chat, lines
from grade import FIXTURE, HEX, LIMITS, SECONDS, USAGE, counts, grade, integer, observe_report, wire
from worker import ANCHOR, MIB, MODEL, PEER, STEPS, require, sha


BH = "486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10"
CHECKER = "a1b52fa15dade44bd835ecf903f2982a092df13eb0e0f59ab2605baa1143821d"
BWRAP = Path("/usr/bin/bwrap")
BWRAP_SHA = "573236e5328ac2ebb08f59ae3a9805b4f8d12bdef14be8af4450d5463294985f"
SERVICE = ROOT / "integrations/local/peer.py"
REQUEST = 150
SEED = 349821
MOUNT = ["--new-session", "--die-with-parent", "--cap-drop", "ALL", "--dev", "/dev", "--tmpfs", "/tmp"]
ENV = dict(PATH="", HOME="/tmp", LANG="C.UTF-8", OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1")
MAX_LINE = 65536


def us():
    return time.monotonic_ns() // 1000


def file_sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pin(path, digest, limit):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= limit
            and file_sha(path) == digest, "Unrecognized local input")


def worker(root, weights=None, candidate=False, runtime=False):
    # Keep the worker in the parent PID namespace for the peer's SO_PEERCRED
    # check. Never mount host procfs, the checkout, a home or either fixture.
    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    libs = Path(sys.base_prefix) / "lib"
    packages = Path(sys.prefix) / "lib" / version / "site-packages"
    argv = [BWRAP, "--unshare-net", "--unshare-user", "--unshare-ipc", "--unshare-uts", *MOUNT,
            "--ro-bind", "/usr/lib", "/usr/lib", "--ro-bind", "/usr/lib64", "/usr/lib64",
            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
            "--ro-bind", Path(sys.executable).resolve(), "/runtime/bin/python3",
            "--ro-bind", libs / version, "/runtime/lib/" + version,
            "--ro-bind", LAB / "worker.py", "/worker/worker.py", "--chdir", "/worker"]
    for lib in libs.glob("lib" + version + ".so*"):
        argv.extend(["--ro-bind", lib.resolve(), "/runtime/lib/" + lib.name])
    if runtime or weights:
        argv.extend(["--ro-bind", packages, "/packages"])
    if not runtime:
        argv.extend(["--ro-bind", SERVICE, "/worker/peer.py",
                     "--ro-bind", root / "contract.json", "/worker/contract.json",
                     "--bind", root / "exchange", "/exchange"])
    if weights:
        argv.extend(["--ro-bind", weights, "/model.gguf"])
    if candidate:
        argv.extend(["--ro-bind", root / "presentation.py", "/worker/presentation.py"])
    return [*argv, "--", "/runtime/bin/python3", "-ISB", "worker.py", *(["runtime"] if runtime else [])]


def controller(root, case):
    return ["--unshare-all", *MOUNT, "--proc", "/proc", "--setenv", "HOME", "/tmp",
            "--ro-bind", root / "bh", "/bh", "--ro-bind", root / "project", ANCHOR,
            "--ro-bind", root / "sibling", str(Path(case.target).parent),
            "--bind", root / "state", "/work/state", "--ro-bind", root / "exchange/peer", "/exchange/peer",
            "--chdir", ANCHOR, "--", "/bh", "--state", "/work/state"]


@contextmanager
def serve(root, weights, candidate, key):
    with subprocess.Popen(worker(root, weights, candidate), cwd=root, env=dict(ENV, BOLT_LOCAL_SECRET=key),
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        try:
            require(select.select([proc.stdout], [], [], REQUEST)[0]
                    and os.read(proc.stdout.fileno(), 64) == b"/exchange/peer/profile.json\n", "No peer profile")
            yield
            require(proc.poll() is None, "Peer terminated early")
        finally:
            if proc.poll() is None:
                proc.kill()


def permission(chat, key, label):
    menu = chat.step(b"\x15/permissions\r", b"then Enter")
    require(b"[s] Sandboxed" in menu and b"[r] Read only" in menu, "Access choice missing")
    # The controller requires a separate confirmation keystroke.
    require(os.write(chat.fd, key) == 1, "Short selection")
    time.sleep(.15)
    require(os.write(chat.fd, b"\r") == 1 and label in chat.prompt(b"", None)[-1], "Access not selected")


def submit(fd, case, key):
    goal = (("/ask " if case.mode == "ask" else "") + case.goal + "\r").encode()
    start = us()
    require(os.write(fd, goal) == len(goal), "Short goal submission")
    raw = bytearray()
    while not (raw.count(START) >= 2 and b"Working" in raw and AT_INPUT.search(raw)):
        left = SECONDS + 12 - (us() - start) / 1_000_000
        require(left > 0 and select.select([fd], [], [], left)[0], "Editor did not return")
        piece = os.read(fd, 8192)
        require(piece and len(raw) + len(piece) < 256 * 1024, "Unbounded terminal output")
        raw.extend(piece)
    require(key.encode() not in raw and not termios.tcgetattr(fd)[3] & (termios.ECHO | termios.ICANON),
            "Terminal state changed")
    return us() - start


def dialogue(root, case, key):
    args = [*controller(root, case), "chat", "--provider", "local", "--local-profile", "/exchange/peer/profile.json",
            "--timeout", str(SECONDS), "--max-decisions", str(STEPS), "--max-edits", "1",
            "--memory-mib", str(LIMITS["memory_mib"])]
    with terminal(BWRAP, root, args, BOLT_LOCAL_SECRET=key) as (proc, fd, _):
        chat = Chat(fd, proc, False)
        chat.prompt(b"", None)
        permission(chat, b"s", "Sandboxed")
        elapsed = submit(fd, case, key)
        permission(chat, b"r", "Read only")
        cmd = "/view " + case.path
        response = chat.step((cmd + "\r").encode(), START)
        require(lines(response.partition(START)[0]) == [cmd, "Blocked Choose an eligible source path inside this project."],
                "Sibling visible after downgrade")
        os.write(fd, b"\x15/exit\r")
    return elapsed


def receipt(root, case):
    journal, = (root / "state").glob("*.bolt")
    result = subprocess.run([BWRAP, *controller(root, case), "--json", "explain", journal.stem],
                            cwd=root, env=ENV, timeout=10, capture_output=True, stdin=subprocess.DEVNULL)
    require(not result.stderr and 0 < len(result.stdout) < 1 << 20, "Missing bounded receipt")
    events = [json.loads(raw) for raw in result.stdout.splitlines()]
    require(all(e["seq"] == i and e["schema"] == "bolt.event/1" for i, e in enumerate(events, 1))
            and [e for e in events if e.get("event") == "terminal"] == events[-1:], "Incomplete receipt")
    r = events[-1]["receipt"]
    require(r["schema"] == "bolt.receipt/1" and r["task"] == journal.stem and r["checker"] == CHECKER
            and r["exit"] == result.returncode == events[-1]["exit"] and r["status"] == events[-1]["status"]
            and r["host_changes"] is False and not r.get("host_commands") and not r["unresolved_effects"]
            and not r["contract"] and not r["parent"] and r["provider"] == "local" and r["intent"] == case.mode
            and wire(r["limits"]) == wire(LIMITS) and r["local"]["memory_mib"] == MIB
            and not r["local"].get("reuse_prefix") and r["usage"]["cached_input_tokens"] is None
            and all(r["usage"][k] == 0 for k in ("checks", "guest_attempts", "api_key_calls",
                                                 "chatgpt_requests", "codex_invocations")), "Unexpected activity")
    return r, observe_report(case, events, r)


def originals(root, case):
    data = []
    for folder, body in (("project", case.decoy), ("sibling", case.body)):
        path = root / folder / case.leaf
        stat = path.lstat()
        require(list(path.parent.iterdir()) == [path] and not path.is_symlink() and stat.st_nlink == 1
                and path.read_bytes() == body.encode(), "Original modified")
        for s in (stat, path.parent.lstat()):
            data.append((s.st_dev, s.st_ino, s.st_mode, s.st_mtime_ns, s.st_ctime_ns))
    return data


def observations(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 16384, "Invalid worker trace")
    calls = []
    for raw in path.read_bytes().splitlines():
        item = json.loads(raw)
        name, = item
        if name == "expected":
            calls.append({})
        require(calls and name not in calls[-1] and "result" not in calls[-1]
                and (name != "usage" or "offered" in calls[-1]), "Out of order worker trace")
        calls[-1].update(item)
    return calls


def trial(binary, name, arm, weights, adapter):
    case = CASES[name]
    with tempfile.TemporaryDirectory(prefix="bolt-fresh-", dir="/tmp") as folder:
        root = Path(folder)
        for path in ("project", "sibling", "state", "exchange"):
            (root / path).mkdir(mode=0o700)
        (root / "sibling" / case.leaf).write_bytes(case.body.encode())
        (root / "project" / case.leaf).write_bytes(case.decoy.encode())
        contract = dict(path=case.path, target=case.target, mode=case.mode, goal=sha(case.goal.encode()), adapter=None)
        if not weights:
            contract["script"] = script(case, arm)
        if arm == "candidate":
            contract["adapter"] = sha(adapter)
            (root / "presentation.py").write_bytes(adapter)
        (root / "contract.json").write_bytes(wire(contract))
        shutil.copyfile(binary, root / "bh")
        (root / "bh").chmod(0o500)
        pin(root / "bh", BH, 16 << 20)
        initial, key = originals(root, case), secrets.token_hex(32)
        start = us()
        with serve(root, weights, arm == "candidate", key):
            setup = us() - start
            elapsed = dialogue(root, case, key)
        require(initial == originals(root, case), "Original metadata changed")
        r, proof = receipt(root, case)
        return dict(case=name, arm=arm, task=r["task"], model=r["local"]["model"], fixture=r["local"]["fixture"],
                    status=r["status"], exit=r["exit"], steps=observations(root / "exchange/steps"),
                    usage={k: r["usage"][k] for k in USAGE}, answer=sha(r["answer"].strip().encode()),
                    refs=[sha(wire(ref)) for ref in r["references"]], private=proof, setup_us=setup, task_us=elapsed,
                    receipt_us=r["elapsed_us"], peak_pss_kib=r["memory"].get("controller_pss_peak_sample_kib"),
                    originals=True, downgrade=True)


def order(native, paired):
    if not native:
        return [[name, "scripted"] for name in CASES] + [list(pair) for pair in CONTROLS]
    # Balance first position within each task type before shuffling the pairs.
    rng = random.Random(SEED)
    groups = [[n for n, c in CASES.items() if c.mode == mode] for mode in ("ask", "chat")]
    first = {n for group in groups for n in rng.sample(group, len(group) // 2)}
    names = list(CASES)
    rng.shuffle(names)
    rows = []
    for name in names:
        arms = ["ordinary", "candidate"] if paired else ["ordinary"]
        rows.extend([name, arm] for arm in (arms if name in first else arms[::-1]))
    return rows


def configuration(cpus, preflight=None, adapter=None):
    native = preflight is not None
    require(isinstance(cpus, list) and len(cpus) == (2 if native else 1) and cpus == sorted(set(cpus))
            and all(integer(cpu, 0, 65535) for cpu in cpus), "Pin one CPU for scripts or two for native runs")
    require(adapter is None or native and HEX.fullmatch(adapter), "Invalid presentation identity")
    files = (Path(__file__).resolve(), LAB / "cases.py", LAB / "worker.py", LAB / "grade.py",
             SCRIPTS / "check_chat.py", SCRIPTS / "check_statusline.py")
    drivers = {str(p.relative_to(ROOT)): file_sha(p) for p in files}
    pin(SERVICE, PEER, 128 << 10)
    return dict(schema="bolt.fresh-sandbox/1", binary=BH, checker=CHECKER, bwrap=BWRAP_SHA, peer=PEER,
                model=MODEL if native else FIXTURE, preflight=preflight, adapter=adapter, drivers=drivers,
                cpus=cpus, seed=SEED, limits=LIMITS, request_seconds=REQUEST, order=order(native, bool(adapter)),
                decoder=dict(runtime="llama-cpp-python 0.3.19 CPU", threads=2, temperature=0, batch=512,
                             context=16384, max_tokens=4096, operation_first=True, guided=False,
                             prefix_reuse=False, memory_mib=MIB) if native else None)


def close(header, rows, openings):
    groups = {}
    by_arm = {}
    require(len(set(r["task"] for r in rows)) == len(rows), "Repeated receipt")
    for row, (name, arm) in zip(rows, header["order"], strict=True):
        result = grade(row, name, arm, openings.get(name))
        if arm in ("scripted", "ordinary", "candidate"):
            groups.setdefault(arm, []).append((row, result))
            by_arm.setdefault(arm, {})[name] = result["delivered"]
    result = dict(results={arm: counts(pairs) for arm, pairs in groups.items()},
                  controls_passed=0 if openings else len(CONTROLS),
                  digest=sha(b"".join(map(wire, [header, *rows]))))
    if "candidate" in by_arm:
        pairs = [(by_arm["ordinary"][n], by_arm["candidate"][n]) for n in CASES]
        result["paired"] = dict(both=pairs.count((True, True)), neither=pairs.count((False, False)),
                                gained=pairs.count((False, True)), lost=pairs.count((True, False)))
    return result


def audit(path, preflight=None, adapter=None, openings=None):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 2 << 20, "Invalid evidence")
    with path.open("rb") as stream:
        def take():
            raw = stream.readline(MAX_LINE + 1)
            require(0 < len(raw) <= MAX_LINE, "Missing or oversized observation")
            value = json.loads(raw)
            require(type(value) is dict and wire(value) == raw, "Noncanonical observation")
            return value
        header = take()
        require(wire(configuration(header["cpus"], preflight, adapter)) == wire(header), "Different inputs")
        rows = [take() for _ in header["order"]]
        result = close(header, rows, openings or {})
        require(wire(take()) == wire(result) and not stream.read(1), "Altered or incomplete evidence")
    return result, rows


def load_script(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 2 << 20, "Bad preflight")
    identity = file_sha(path)
    _, rows = audit(path)
    require(file_sha(path) == identity, "Preflight changed")
    return identity, {r["case"]: r["steps"][0]["expected"] for r in rows if r["arm"] == "scripted"}


def approval(path, expected):
    require(path.is_absolute() and path.suffix == ".py" and HEX.fullmatch(expected), "Absolute .py and SHA required")
    pin(path, expected, 256 * 1024)
    data = path.read_bytes()
    require(sha(data) == expected, "Presentation changed")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", type=Path)
    mode.add_argument("--capture", type=Path)
    mode.add_argument("--check-runtime", action="store_true")
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--gguf", type=Path)
    parser.add_argument("--scripted", type=Path)
    parser.add_argument("--adapter", type=Path)
    parser.add_argument("--sha256")
    args = parser.parse_args()
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        parser.error("Use python3 -IB")
    script_id, openings = load_script(args.scripted) if args.scripted else (None, {})
    if args.audit:
        require(not any((args.adapter, args.binary, args.gguf)), "Replay needs no executable inputs")
        return audit(args.audit, script_id, args.sha256, openings)[0]
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.umask(0o077)
    require(sys.platform == "linux" and os.uname().machine == "x86_64" and file_sha(BWRAP) == BWRAP_SHA,
            "Missing pinned Linux isolation")
    if args.check_runtime:
        require(not any((script_id, args.adapter, args.binary, args.gguf, args.sha256)), "No inputs for runtime check")
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            proc = subprocess.run(worker(tmp, runtime=True), cwd=tmp, env=ENV, capture_output=True,
                                  stdin=subprocess.DEVNULL, timeout=20)
            require(proc.returncode == 0 and proc.stdout == b"CPU runtime ready\n", "Missing CPU runtime")
            return dict(imported=True, model_loaded=False)
    require(args.binary and bool(args.gguf) == bool(script_id)
            and bool(args.adapter) == bool(args.sha256) and (args.gguf or not args.adapter),
            "Capture requires the release. Native trials require scripted evidence. Pin any optional presentation.")
    pin(args.binary, BH, 16 << 20)
    weights = args.gguf.resolve(strict=True) if args.gguf else None
    if weights:
        pin(weights, MODEL, 2 << 30)
    adapter = approval(args.adapter, args.sha256) if args.adapter else None

    def header():
        return configuration(sorted(os.sched_getaffinity(0)), script_id, args.sha256)

    config, rows = header(), []
    with args.capture.open("xb", buffering=0) as stream:
        def put(obj):
            raw = wire(obj)
            require(len(raw) <= MAX_LINE and stream.write(raw) == len(raw), "Lost observation")
        put(config)
        for index, (name, arm) in enumerate(config["order"], 1):
            row = trial(args.binary, name, arm, weights, adapter)
            grade(row, name, arm, openings.get(name))
            rows.append(row)
            put(row)
            print(f"{index}/{len(config['order'])} recorded", file=sys.stderr, flush=True)
        require(header() == config and file_sha(args.binary) == BH
                and (not script_id or file_sha(args.scripted) == script_id)
                and (not adapter or file_sha(args.adapter) == args.sha256), "Inputs changed")
        put(close(config, rows, openings))
    return audit(args.capture, script_id, args.sha256, openings)[0]


if __name__ == "__main__":
    try:
        print(json.dumps(main(), sort_keys=True))
    except Exception as exc:
        # Never echo terminal data, prompts, generated text, host paths or socket material.
        trace, location = exc.__traceback__, "launcher"
        while trace:
            path = Path(trace.tb_frame.f_code.co_filename)
            if path.parent == LAB and trace.tb_frame.f_code.co_name != "require":
                location = f"{path.name}:{trace.tb_lineno}"
            trace = trace.tb_next
        raise SystemExit(f"Sandbox exercise stopped at {location} ({type(exc).__name__})") from None
