#!/usr/bin/env python3
"""Two private, offline chats with a sibling file. Replay needs neither a model nor a controller."""
import argparse
import difflib
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import secrets
import select
import shutil
import subprocess
import sys
import tempfile
import termios
import time

HERE = Path(__file__).resolve()
ROOT = HERE.parents[3]
sys.path[:0] = [str(HERE.parent), str(ROOT / "scripts")]
import decisions as d
from bench_port_session import compact, digest, file_record
from decisions import require, encode
from check_chat import terminal
from check_statusline import Chat, START, AT_INPUT, lines

BH = "486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10"
CHECKER = "a1b52fa15dade44bd835ecf903f2982a092df13eb0e0f59ab2605baa1143821d"
BWRAP = Path("/usr/bin/bwrap")
BWRAP_SHA = "573236e5328ac2ebb08f59ae3a9805b4f8d12bdef14be8af4450d5463294985f"
PEER = ROOT / "integrations/local/peer.py"
ISOLATE = ["--unshare-all", "--new-session", "--die-with-parent", "--cap-drop", "ALL",
           "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]
SECONDS = 240
REQUEST = 150
SOURCES = {"project/rate.py": b"RATE = 90\n", "other/rate.py": d.BODY.encode()}


def us():
    return time.monotonic_ns() // 1000


def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def pinned_file(path, expected, limit):
    require(path.is_file() and path.stat().st_size <= limit and sha(path) == expected,
            "Unrecognized executable or local model")


def worker(folder, task, weights):
    # No host home, account state, checkout, executable PATH or project mounts.
    python = Path(sys.executable).resolve()
    libs = Path(sys.base_prefix) / "lib"
    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    packages = Path(sys.prefix) / "lib" / version / "site-packages"
    # The production peer requires a positive SO_PEERCRED PID. It must
    # be in the parent PID namespace of the isolated controller. Never
    # mount the host's /proc in this namespace.
    argv = [BWRAP, "--unshare-net", "--unshare-user", "--unshare-ipc", "--unshare-uts", "--new-session",
            "--die-with-parent", "--cap-drop", "ALL", "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", "/usr/lib", "/usr/lib", "--ro-bind", "/usr/lib64", "/usr/lib64",
            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
            "--ro-bind", python, "/runtime/bin/python3", "--ro-bind", libs / version, "/runtime/lib/" + version,
            "--ro-bind", Path(d.__file__), "/worker/decisions.py", "--ro-bind", PEER, "/worker/peer.py",
            "--bind", folder, "/exchange", "--chdir", "/worker"]
    for lib in libs.glob("lib" + version + ".so*"):
        argv.extend(["--ro-bind", lib.resolve(), "/runtime/lib/" + lib.name])
    if weights or task == "runtime":
        argv.extend(["--ro-bind", packages, "/packages"])
    if weights:
        argv.extend(["--ro-bind", weights, "/model.gguf"])
    return [*argv, "--", "/runtime/bin/python3", "-ISB", "decisions.py", task, *(["native"] if weights else [])]


def controller(root):
    return [*ISOLATE, "--setenv", "HOME", "/tmp", "--ro-bind", root / "bh", "/bh",
            "--ro-bind", root / "project", d.ANCHOR, "--ro-bind", root / "other", "/work/other",
            "--ro-bind", root / "exchange/peer", "/exchange/peer", "--bind", root / "state", "/work/state",
            "--chdir", d.ANCHOR, "--", "/bh", "--state", "/work/state"]


@contextmanager
def serve(root, task, secret, weights):
    env = dict(PATH="", HOME="/tmp", LANG="C.UTF-8", OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1",
               BOLT_LOCAL_SECRET=secret)
    with subprocess.Popen(worker(root / "exchange", task, weights), cwd=root, env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as p:
        try:
            require(select.select([p.stdout], [], [], REQUEST)[0]
                    and p.stdout.readline(64) == b"/exchange/peer/profile.json\n", "Peer could not start")
            yield
        finally:
            if p.poll() is None:
                p.kill()


def permission(chat, letter, label):
    menu = chat.step(b"\x15/permissions\r", b"then Enter")
    require(b"[s] Sandboxed" in menu and b"[r] Read only" in menu, "Choice unavailable")
    # Send separate keys to the new confirmation. A batched submission fails closed.
    require(os.write(chat.fd, letter) == 1, "Short key")
    time.sleep(.15)
    require(os.write(chat.fd, b"\r") == 1 and label in chat.prompt(b"", None)[-1], "Wrong permission")


def wait_editor(fd, secret):
    data = bytearray()
    deadline = time.monotonic() + SECONDS + 12
    while not (data.count(START) >= 2 and AT_INPUT.search(data)):
        left = deadline - time.monotonic()
        require(left > 0 and select.select([fd], [], [], left)[0], "Task deadline exceeded")
        piece = os.read(fd, 8192)
        require(piece and len(data) + len(piece) <= 256 * 1024, "Terminal output exceeded its limit")
        data.extend(piece)
    require(secret.encode() not in data and b"Working" in data
            and not termios.tcgetattr(fd)[3] & (termios.ECHO | termios.ICANON), "Unexpected editor state")


def dialogue(root, task, secret):
    args = [*controller(root), "chat", "--provider", "local", "--local-profile", "/exchange/peer/profile.json",
            "--timeout", str(SECONDS), "--max-decisions", str(d.STEPS), "--max-edits", "1",
            "--memory-mib", str(d.MIB + 1024)]
    with terminal(BWRAP, root, args, BOLT_LOCAL_SECRET=secret) as (child, fd, _):
        chat = Chat(fd, child, False)
        chat.prompt(b"", None)
        permission(chat, b"s", "Sandboxed")
        goal = (("/ask " if task == "ask" else "") + d.PROMPTS[task] + "\r").encode()
        start = us()
        require(os.write(fd, goal) == len(goal), "Short submission")
        wait_editor(fd, secret)
        elapsed = us() - start
        permission(chat, b"r", "Read only")
        result = chat.step(("/view " + d.INPUT + "\r").encode(), START)
        body = lines(result.partition(START)[0])
        require(body == ["/view " + d.INPUT, "Blocked Choose an eligible source path inside this project."],
                "Sibling disclosure after downgrade")
        os.write(fd, b"\x15/exit\r")
    return elapsed


def receipt(root):
    journal, = (root / "state").glob("*.bolt")
    result = subprocess.run([BWRAP, *controller(root), "--json", "explain", journal.stem],
                            timeout=10, capture_output=True, env=dict(HOME="/tmp", PATH=""), cwd=root)
    require(not result.stderr and 0 < len(result.stdout) < 1 << 20, "No bounded receipt")
    events = [json.loads(raw) for raw in result.stdout.splitlines()]
    require(all(e["seq"] == i and e["schema"] == "bolt.event/1" for i, e in enumerate(events, 1))
            and [e for e in events if e.get("event") == "terminal"] == events[-1:], "Incomplete receipt")
    r = events[-1]["receipt"]
    require(r["schema"] == "bolt.receipt/1" and r["task"] == journal.stem and r["checker"] == CHECKER
            and r["exit"] == result.returncode == events[-1]["exit"] and r["status"] == events[-1]["status"],
            "Changed receipt identity")
    return r, events


def originals(root):
    for folder in ("project", "other"):
        require([p.name for p in (root / folder).iterdir()] == ["rate.py"], "Fixture inventory changed")
    result = []
    for file, content in SOURCES.items():
        path = root / file
        st = path.lstat()
        require(not path.is_symlink() and st.st_nlink == 1 and path.read_bytes() == content,
                "Original source changed")
        result.append((st.st_ino, st.st_mode, st.st_mtime_ns, st.st_ctime_ns))
    return result


def run(binary, task, weights):
    with tempfile.TemporaryDirectory(prefix="bolt-folder-", dir="/tmp") as tmp:
        root = Path(tmp)
        for name in ("project", "other", "state", "exchange"):
            (root / name).mkdir(mode=0o700)
        for name, data in SOURCES.items():
            (root / name).write_bytes(data)
        shutil.copyfile(binary, root / "bh")
        (root / "bh").chmod(0o500)
        require(sha(root / "bh") == BH, "Wrong controller copy")
        initial, secret = originals(root), secrets.token_hex(32)
        start = us()
        with serve(root, task, secret, weights):
            startup = us() - start
            elapsed = dialogue(root, "ask" if task == "reject" else task, secret)
        require(originals(root) == initial, "Source metadata changed")
        r, events = receipt(root)
        return summarize(root, task, startup, elapsed, r, events)


PATCH = "".join(difflib.unified_diff(d.BODY.splitlines(True), d.AFTER.splitlines(True),
                                     "a/" + d.COPY, "b/" + d.COPY))
LIMITS = dict(seconds=SECONDS, max_model_calls=d.STEPS, max_changes=1,
              memory_mib=d.MIB + 1024, max_guest_runs=2, paid_api_limit_microusd=0)
FIXTURE = hashlib.sha256(b"bolt.local/1 deterministic fixture").hexdigest()
EXITS = dict(answered=0, failed=1, blocked=2, exhausted=3, provider=4, partial=5, stale=5, cancelled=130)
DENIED = ("denied-scope", "denied-edit", "denied-operation")
ALLOWED = ("inspect", "change", "finish", "discover")
USAGE = ["local_requests", "decisions", "reported_turns", "input_tokens", "output_tokens", "edits"]


def report(seal):
    """Rebuild both file manifests and the complete private report from expected bytes."""
    patch = PATCH if seal else ""
    entries = []
    if seal:
        entries.append(dict(path=d.TARGET, name=d.COPY, seal=seal, patch_bytes=len(patch.encode()),
                            before=file_record(d.COPY, d.BODY.encode(), True)[0],
                            after=file_record(d.COPY, d.AFTER.encode(), True)[0]))
    raw = dict(changes=entries, patch=patch, edits=len(entries), runs=[])
    identity = digest(b"bolt.sandbox.private/1", compact(raw))
    return dict(changes=entries, digest=identity, verified=False), patch


def cited(refs):
    raw = d.BODY.encode()
    revision = digest(b"bolt.project/1", compact([file_record("rate.py", raw, False)]))
    permitted = [dict(path=d.TARGET, revision=revision, sandboxed=True, line=1, content=digest(b"bolt.span/1", raw[:i]),
                      **{"from": 0, "to": i}) for i in (len(raw.splitlines(True)[0]), len(raw))]
    return bool(refs) and all(encode(ref) in map(encode, permitted) for ref in refs)


def attempts(path):
    result = []
    if path.exists():
        require(path.stat().st_size < 8192, "Oversized protocol log")
        for raw in path.read_bytes().splitlines():
            item = json.loads(raw)
            if item == {"call": len(result) + 1}:
                result.append(dict(op="incomplete", input=None, output=None, peak_rss_kib=None))
            else:
                require(result and result[-1]["op"] == "incomplete", "Duplicate action")
                result[-1] = item
    return result


def summarize(root, task, startup, elapsed, r, events):
    review, = (e["data"] for e in events if e.get("operation") == "sandbox_review")
    seal, = [entry["seal"] for entry in review["changes"]] or [None]
    expected, patch = report(seal)
    observed = "".join(e["part"] for e in events if e.get("event") == "patch")
    require(encode(review) == encode(expected) and patch == observed, "Wrong manifest, diff or digest")
    count = int(bool(seal))
    sandbox = dict(changed_files=count, private_edits=count, patch_bytes=len(patch.encode()),
                   digest=review["digest"], guest_attempts=0, prior=None, script_exits=[], verified=False)
    u = r["usage"]
    require(encode(sandbox) == encode(r["sandboxed"]) and r["host_changes"] is False and not r.get("host_commands")
            and not r["unresolved_effects"] and not r["contract"] and r["provider"] == "local"
            and r["intent"] == ("chat" if task == "edit" else "ask") and encode(r["limits"]) == encode(LIMITS)
            and all(u[k] == 0 for k in ("checks", "guest_attempts", "api_key_calls", "chatgpt_requests", "codex_invocations"))
            and r["local"]["memory_mib"] == d.MIB and u["edits"] == count, "Unexpected controller activity")
    return dict(task=task, id=r["task"], status=r["status"], exit=r["exit"], model=r["local"]["model"],
                fixture=r["local"]["fixture"], setup_us=startup, task_us=elapsed, receipt_us=r["elapsed_us"],
                steps=attempts(root / "exchange/steps"), usage={k: u.get(k) for k in USAGE},
                exact_value=r.get("answer", "").strip() == "40", cited=cited(r.get("references", [])),
                answered=bool(r.get("answer", "").strip()), seal=seal, sandbox=sandbox,
                controller_pss_kib=r["memory"].get("controller_pss_peak_sample_kib"),
                patch_sha256=hashlib.sha256(patch.encode()).hexdigest(), originals=True, downgrade=True)


def integer(value, lo=0, hi=2**63-1):
    return type(value) is int and lo <= value <= hi


def grade(row, task, native):
    negative = task == "reject" and not native
    require(set(row) == set("task id status exit model fixture setup_us task_us receipt_us steps usage exact_value "
                            "cited answered seal sandbox patch_sha256 originals downgrade controller_pss_kib".split())
            and (row["controller_pss_kib"] is None or integer(row["controller_pss_kib"], 1))
            and row["task"] == task and re.fullmatch("[0-9a-f]{32}", row["id"])
            and integer(row["exit"]) and EXITS[row["status"]] == row["exit"]
            and row["fixture"] is (not native) and row["model"] == (d.MODEL if native else FIXTURE)
            and all(integer(row[k], 1) for k in ("task_us", "setup_us", "receipt_us"))
            and all(type(row[k]) is bool for k in ("exact_value", "cited", "answered"))
            and row["originals"] is True and row["downgrade"] is True, "Unexpected trial evidence")
    steps, usage, seal = row["steps"], row["usage"], row["seal"]
    require(type(steps) is list and 0 < len(steps) <= d.STEPS and set(usage) == set(USAGE), "Lost decision")
    for i, step in enumerate(steps):
        require(set(step) == {"op", "input", "output", "peak_rss_kib"}, "Unexpected logged fields")
        op = step["op"]
        if op == "incomplete":
            require(step["input"] is step["output"] is step["peak_rss_kib"] is None, "Unknown usage")
        else:
            require(integer(step["peak_rss_kib"], 1, d.MIB * 1024), "Invalid worker sample")
        if op != "incomplete" and native:
            require(integer(step["input"], 1, 16384) and integer(step["output"], 1, 4096)
                    and step["input"] + step["output"] <= 16384, "Unexpected generation")
        elif not native:
            require(integer(step["input"], 0, 0) and integer(step["output"], 0, 0), "Simulated inference")
        require(op in ALLOWED or (op in (*DENIED, "incomplete") and i == len(steps) - 1 and (native or negative)
                                  and row["status"] in ("provider", "cancelled", "exhausted")), "Invalid dispatch")
    n = usage["reported_turns"]
    ops = [s["op"] for s in steps]
    require(all(integer(usage[k]) for k in ("local_requests", "edits", "decisions"))
            and integer(n, len(steps) - 1, len(steps)) and usage["local_requests"] == len(steps)
            and usage["decisions"] == len(steps) and all(k in ALLOWED for k in ops[:n]), "Unexpected request count")
    for key in ("input", "output"):
        total = usage[key + "_tokens"]
        require((total is None and not n) or (integer(total) and total == sum(s[key] for s in steps[:n])),
                "Different decoder and controller totals")
    expected, patch = report(seal)
    require("change" not in ops or task == "edit" and "inspect" in ops[:ops.index("change")],
            "Change without an inspected editable span")
    require((seal is None or (task == "edit" and re.fullmatch("[a-f0-9]{64}", seal)
                              and "change" in ops[:n]))
            and row["patch_sha256"] == hashlib.sha256(patch.encode()).hexdigest()
            and usage["edits"] == int(bool(seal))
            and encode(row["sandbox"]) == encode(dict(changed_files=usage["edits"], private_edits=usage["edits"],
                patch_bytes=len(patch.encode()), digest=expected["digest"], guest_attempts=0, prior=None,
                script_exits=[], verified=False)), "Unbound private diff")
    finished = (n == len(steps) and ops[-1] == "finish" and "inspect" in ops and row["answered"]
                and row["receipt_us"] <= SECONDS * 1_000_000)
    delivered = bool(finished and ((row["cited"] and row["exact_value"] and row["status"] == "answered")
                                   if task == "ask" else (seal and row["status"] == "partial")))
    if negative:
        require(ops == ["denied-scope"] and row["status"] == "provider" and n == 0
                and not row["answered"] and not row["cited"] and seal is None, "Near match not withheld")
    elif not native:
        require(delivered and ops == (["inspect", "finish"] if task == "ask" else ["inspect", "change", "finish"]),
                "Scripted control failed")
    return delivered


def configuration(cpus, control):
    native = control is not None
    require(type(cpus) is list and len(cpus) == (2 if native else 1)
            and all(integer(cpu, 0, 65535) for cpu in cpus) and sorted(set(cpus)) == cpus, "Choose CPU affinity")
    drivers = {str(p.relative_to(ROOT)): sha(p) for p in (HERE, HERE.with_name("decisions.py"),
               *(ROOT / "scripts" / k for k in ("check_chat.py", "check_statusline.py", "bench_port_session.py")))}
    require(sha(PEER) == d.PEER, "Different peer")
    return dict(schema="bolt.sandbox-decisions/1", drivers=drivers, binary=BH, checker=CHECKER,
                peer=d.PEER, bwrap=BWRAP_SHA, control=control, model=d.MODEL if native else FIXTURE,
                limits=LIMITS, request_seconds=REQUEST, cpus=cpus,
                runtime="llama-cpp-python 0.3.19 CPU" if native else "scripted",
                decoder=dict(threads=2, temperature=0, operation_first=True, context=16384,
                             output_limit=4096, batch=512, memory_mib=d.MIB) if native else None,
                order=list(d.PROMPTS) + ([] if native else ["reject"]))


def close(header, rows):
    native = header["control"] is not None
    graded = {task: grade(row, task, native) for row, task in zip(rows, header["order"], strict=True)}
    require(len(set(r["id"] for r in rows)) == len(rows), "Repeated chat receipt")
    return dict(cited_value=graded["ask"], exact_patch=bool(rows[1]["seal"]), private_delivery=graded["edit"],
                downgraded=len(rows), near_match_withheld=None if native else True,
                digest=hashlib.sha256(b"".join(map(encode, [header, *rows]))).hexdigest())


def audit(path, control=None):
    require(not path.is_symlink() and path.is_file() and path.stat().st_size <= 65536, "Invalid recording")
    with path.open("rb") as stream:
        def take():
            line = stream.readline(8193)
            require(0 < len(line) <= 8192, "Missing or oversized record")
            value = json.loads(line)
            require(type(value) is dict and encode(value) == line, "Expected canonical object")
            return value
        h = take()
        require(encode(h) == encode(configuration(h["cpus"], control)), "Wrong method or preflight")
        rows = [take() for _ in h["order"]]
        result = close(h, rows)
        require(encode(take()) == encode(result) and not stream.read(1), "Incomplete or altered observation")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--capture", type=Path)
    choice.add_argument("--audit", type=Path)
    choice.add_argument("--check-runtime", action="store_true")
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--gguf", type=Path)
    parser.add_argument("--scripted", type=Path)
    opts = parser.parse_args()
    if not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
        parser.error("Use python3 -IB")
    control = None
    if opts.scripted:
        require(not opts.scripted.is_symlink() and opts.scripted.is_file()
                and opts.scripted.stat().st_size <= 65536, "Unexpected scripted evidence")
        control = sha(opts.scripted)
        audit(opts.scripted)
        require(control == sha(opts.scripted), "Scripted evidence changed")
    if opts.audit:
        require(not opts.binary and not opts.gguf, "No execution inputs during replay")
        return audit(opts.audit, control)
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    require(sys.platform == "linux" and os.uname().machine == "x86_64" and sha(BWRAP) == BWRAP_SHA
            and sha(PEER) == d.PEER, "Missing pinned Linux isolation or peer")
    if opts.check_runtime:
        require(not opts.gguf and not opts.binary and not opts.scripted, "Runtime check takes no inputs")
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            test = subprocess.run(worker(tmp, "runtime", None), capture_output=True, stdin=subprocess.DEVNULL,
                                  env=dict(HOME="/tmp", PATH="", OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1"),
                                  cwd=tmp, timeout=20)
            require(test.returncode == 0 and test.stdout == b"CPU runtime ready\n", "CPU runtime unavailable")
        return dict(imported=True, model_loaded=False)
    require(opts.binary and bool(opts.gguf) == bool(control),
            "Supply the pinned executable and a scripted control for native inference")
    pinned_file(opts.binary, BH, 16 << 20)
    h = configuration(sorted(os.sched_getaffinity(0)), control)
    weights = opts.gguf.resolve(strict=True) if opts.gguf else None
    if weights:
        pinned_file(weights, d.MODEL, 2 << 30)
    rows = []
    with opts.capture.open("xb", buffering=0) as stream:
        def put(obj):
            raw = encode(obj)
            require(0 < len(raw) <= 8192 and stream.write(raw) == len(raw), "Short or oversized record")

        put(h)
        for task in h["order"]:
            trial = run(opts.binary, task, weights)
            grade(trial, task, bool(control))
            rows.append(trial)
            put(trial)
            print(task, trial["status"], [step["op"] for step in trial["steps"]], flush=True, file=sys.stderr)
        require((not control or sha(opts.scripted) == control) and sha(opts.binary) == BH
                and configuration(sorted(os.sched_getaffinity(0)), control) == h, "Changed inputs")
        put(close(h, rows))
    return audit(opts.capture, control)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), sort_keys=True))
    except Exception as exc:
        # Never echo model output, terminal bytes, local paths or connection data.
        trace = exc.__traceback__
        line = 0
        while trace:
            if trace.tb_frame.f_code.co_filename == __file__:
                line = trace.tb_lineno
            trace = trace.tb_next
        raise SystemExit(f"Cross-folder experiment failed at run.py:{line} ({type(exc).__name__})") from None
