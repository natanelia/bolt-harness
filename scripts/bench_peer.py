#!/usr/bin/env python3
"""Run the reference local peer on generated work only, or replay saved observations.

Capture needs an explicit local model, its approved digest and an interpreter
with llama-cpp-python. This driver never downloads software or model weights.
Fixture mode checks plumbing only and records no model performance.
"""
import argparse
from contextlib import contextmanager
import difflib
import hashlib
import json
import os
import re
from pathlib import Path
import secrets
import select
import subprocess
import sys
import tempfile
import time

from compare import environment, require
from search_fixtures import record

ROOT = Path(__file__).resolve().parents[1]
PEER = ROOT / "integrations/local/peer.py"
SCHEMA = "bolt.peer-trial/4"  # Retained answer-example audit.
CURRENT = "bolt.peer-trial/5"
ORIGINAL_PEER = "9c7986eeb3258b377606f0a042de47b8e405503cc3021788c91e2e6b5c6cbd39"
FIXTURE = hashlib.sha256(b"bolt.local/1 deterministic fixture").hexdigest()
TASKS = ("ask", "fix")
MODES = ("fresh", "focus")
EXIT = dict(answered=0, verified=0, failed=1, blocked=2, exhausted=3, provider=4,
            partial=5, stale=5, unresolved=6, cancelled=130)
SOURCE = "export const color = 'Grey';\nexport const fallback = 'Blue';\n"
PATH = "label.ts"
GOALS = {
    "ask": "What is the string value of the exported color constant? Answer only its value and cite its definition.",
    "fix": "Change the string value of color from Grey to Gray. Preserve everything else.",
}
CONTRACT = {"kind": "text", "cases": [
    {"name": label, "path": PATH, "literal": text, "before": old, "after": new}
    for label, text, old, new in [("new", "Gray", 0, 1), ("old", "Grey", 1, 0),
                                   ("unchanged", "export const fallback = 'Blue';", 1, 1)]
]}
EXPECTED = "".join(difflib.unified_diff(
    SOURCE.splitlines(True), SOURCE.replace("Grey", "Gray").splitlines(True),
    "a/"+PATH, "b/"+PATH))


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fixture_id():
    return hashlib.sha256(json.dumps([SOURCE, PATH, GOALS, CONTRACT, EXPECTED],
                                     sort_keys=True).encode()).hexdigest()


def peer_memory(pid):
    status = Path(f"/proc/{pid}/status")
    try:
        data = status.read_text()
    except OSError:
        return None
    return {key: int(line.split()[1]) for line in data.splitlines() for key in ("VmRSS", "VmHWM", "VmSwap")
            if line.startswith(key+":")}


def now():
    return time.perf_counter_ns() // 1000


@contextmanager
def session(args, root, env, *, service=(PEER,)):
    model = ["--fixture"] if args.fixture else ["--gguf", args.gguf.absolute()]
    memory = 128 if args.fixture else args.memory_mib
    commands = [args.python.absolute(), "-I", *service, root/"server", "--threads", str(args.threads),
                "--memory-mib", str(memory), "--batch-tokens", str(args.batch_tokens), *model]
    if getattr(args, "interrupt_eval", False):
        commands.append("--interrupt-eval")
    if getattr(args, "operation_first", False):
        commands.append("--operation-first")
    if getattr(args, "reuse_prefix", False):
        commands.append("--reuse-prefix")
    start = now()
    # Never expose peer diagnostics in the report. Native errors can include
    # prompt text. The driver records only the peer's liveness and protocol.
    proc = subprocess.Popen(commands, env=env, cwd=root, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        require(select.select([proc.stdout], [], [], 150)[0], "Local peer startup timed out")
        profile = root/"server/profile.json"
        require(proc.stdout.readline().strip() == str(profile), "Local peer could not start")
        config = json.loads(profile.read_bytes())
        require(config["memory_mib"] == memory and config["model_sha256"] == args.sha256,
                "Different model or allowance")
        require(config.get("reuse_prefix", False) is getattr(args, "reuse_prefix", False),
                "Unexpected prefix reuse setting")
        yield proc, profile, now()-start
    finally:
        if proc.poll() is None:
            proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        proc.stdout.close()


def invoke(exe, work, env, argv):
    p = subprocess.run([exe, "--json", "--state", work.parent/"state", *argv], env=env, cwd=work,
                       capture_output=True, stdin=subprocess.DEVNULL, timeout=340)
    require(env["BOLT_LOCAL_SECRET"].encode() not in p.stdout + p.stderr and not p.stderr, "Unsafe output")
    rows = list(map(json.loads, p.stdout.splitlines()))
    require(rows and rows[-1]["event"] == "terminal" and rows[-1]["exit"] == p.returncode
            and all(e["seq"] == i and e["schema"] == "bolt.event/1" for i, e in enumerate(rows, 1))
            and sum(e["event"] == "terminal" for e in rows) == 1, "Incomplete result")
    return rows


def trial(exe, work, env, peer, profile, memory, task, mode, *, help_level="auto"):
    argv = [task, GOALS[task], "--provider", "local", "--local-profile", profile,
            "--timeout", "300", "--max-decisions", "4", "--memory-mib", str(memory+1024)]
    if task == "fix":
        argv += ["--file", PATH, "--contract", "../check.json", "--max-edits", "2"]
    else:
        argv += ["--read", PATH]
    if mode == "focus":
        argv += ["--focus", PATH]
    argv.extend(["--help-level", help_level])
    start = now()
    rows = invoke(exe, work, env, argv)
    wall = now()-start
    terminal = rows[-1]
    require("receipt" in terminal, f"Task failed before receipt creation (exit {terminal['exit']})")
    r = terminal["receipt"]
    require(peer.poll() is None, "Model process did not survive inference")
    memory_sample = peer_memory(peer.pid)
    require(list(work.iterdir()) == [work/PATH] and (work/PATH).read_text() == SOURCE,
            "Original source changed")
    explained = invoke(exe, work, env, ["explain", r["task"]])
    require(explained[-1].get("receipt") == r, "History did not reproduce the result")
    patch = "".join(e["part"] for e in explained if e["event"] == "patch")
    answer = r.get("answer", "").strip()
    cited = any(ref.get("path") == PATH and ref.get("line") == 1 and ref.get("from") == 0
                and ref.get("to", 0) >= len(SOURCE.splitlines()[0])
                for ref in r.get("references", []))
    spans = [e["data"] for e in explained if e.get("operation") == "timing"]
    timing = [dict(seq=s["seq"], op=s["operation"], outcome=s["outcome"],
                   us=s["finish_us"] - s["start_us"], first_byte_us=s["metrics"].get("first_byte_us"),
                   bytes_in=s["metrics"].get("bytes_in"), bytes_out=s["metrics"].get("bytes_out"),
                   tokens=s["metrics"].get("tokens"))
              for s in spans]
    # Do not persist prompts, model text, secrets, paths or the profile.
    usage = {k: v for k, v in r["usage"].items() if isinstance(v, (int, bool)) or v is None}
    after = r.get("after") or {}
    return dict(task=task, mode=mode, id=r["task"], status=r["status"], exit=r["exit"],
                provider=r["provider"], model=r["local"]["model"], elapsed_us=r["elapsed_us"],
                first_eligible_us=r["first_eligible_us"], wall_us=wall,
                host_changes=r["host_changes"], unresolved=len(r["unresolved_effects"]),
                usage=usage, cache=r["usage"]["cache"], transport=r["usage"]["transport"],
                coaching=r["usage"].get("coaching"), checker=r["checker"], base=r["base"], candidate=r["candidate"],
                correct_answer=answer == "Grey", cited=cited, exact_patch=patch == EXPECTED,
                empty_patch=not patch, checks_passed=after.get("passed", 0),
                checks_total=after.get("total", 0), peer_kib=memory_sample,
                controller=r["memory"], spans=timing, historical_match=True, checkout_unchanged=True)


def capture(args):
    exe = args.binary.resolve(strict=True)
    if args.fixture:
        args.sha256 = FIXTURE
    else:
        require(args.sha256 and sha(args.gguf) == args.sha256, "Check the selected GGUF and its digest")
    identity = sha(exe)
    runtime = "fixture"
    if not args.fixture:
        runtime = subprocess.check_output(
            [args.python.absolute(), "-I", "-c", "import importlib.metadata as m; print(m.version('llama-cpp-python'))"],
            text=True, timeout=20, env=dict(PATH=os.defpath)).strip()
    memory = 128 if args.fixture else args.memory_mib
    with tempfile.TemporaryDirectory(prefix="bh-peer-") as tmp, args.out.open("x") as f:
        root = Path(tmp).resolve()
        home = root/"home"
        home.mkdir(mode=0o700)
        env = dict(PATH=os.defpath, HOME=str(home), TMPDIR=str(root), NO_COLOR="1",
                   OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS=str(args.threads),
                   BOLT_LOCAL_SECRET=secrets.token_hex(32))
        start = time.time_ns()
        with session(args, root, env) as (proc, profile, launch_us):
            record(f, dict(schema=CURRENT, binary=identity, model=args.sha256, runtime=runtime,
                           peer=sha(PEER), driver=sha(Path(__file__)), fixture=fixture_id(),
                           tasks=args.tasks, modes=args.modes, memory_mib=memory, threads=args.threads,
                           batch_tokens=None if args.fixture else args.batch_tokens,
                           operation_first=args.operation_first, interrupt_eval=args.interrupt_eval,
                           reuse_prefix=args.reuse_prefix, help_level=args.help_level,
                           started_ns=start, startup_us=launch_us, peer_kib=peer_memory(proc.pid),
                           environment=environment()))
            print(f"Local peer ready in {launch_us/1e6:.3f} s", flush=True)
            for i, task in enumerate(args.tasks):
                for mode in (args.modes if i % 2 == 0 else args.modes[::-1]):
                    case = root / f"{task}-{mode}"
                    work = case/"work"
                    work.mkdir(mode=0o700, parents=True)
                    (work/PATH).write_text(SOURCE)
                    (case/"check.json").write_text(json.dumps(CONTRACT))
                    row = trial(exe, work, env, proc, profile, memory, task, mode, help_level=args.help_level)
                    record(f, row)
                    os.fsync(f.fileno())
                    display(row)
                    require(not row["unresolved"], "Unresolved effect. Inspect before any further work.")
        require(sha(exe) == identity and (args.fixture or sha(args.gguf) == args.sha256),
                "Binary or model changed")
        record(f, dict(finished_ns=time.time_ns(), environment=environment()))
        os.fsync(f.fileno())


def exact(row):
    if row["task"] == "ask":
        return row["status"] == "answered" and row["correct_answer"] and row["cited"] and row["empty_patch"]
    return row["status"] == "verified" and row["exact_patch"] and row["checks_passed"] == row["checks_total"] == 3


def display(row):
    u = row["usage"]
    print(row["task"], row["mode"], row["status"], "exact" if exact(row) else "miss",
          f"{row['wall_us']/1e6:.3f} s", u.get("local_requests"), "requests",
          u.get("input_tokens"), "input", u.get("output_tokens"), "output", flush=True)


def batch_size(record, version):
    synthetic = record["model"] == FIXTURE
    if record["schema"] == version+"/1":
        require("interrupt_eval" not in record and "batch_tokens" not in record and record["peer"] == ORIGINAL_PEER,
                "Unknown legacy inference batch")
        return None if synthetic else 512
    size = record["batch_tokens"]
    if record["schema"] == version+"/2":
        require("interrupt_eval" not in record, "Legacy peers did not use native interruption")
    else:
        current = version == "bolt.peer-trial" and record["schema"] in (SCHEMA, CURRENT)
        require((current or record["schema"] == version+"/3") and type(record.get("interrupt_eval")) is bool
                and (not synthetic or not record["interrupt_eval"]), "Invalid interrupt setting")
    require((size is None if synthetic else type(size) is int and 1 <= size <= 512),
            "Invalid or missing inference batch")
    return size


def audit(path):
    with path.open() as f:
        h, *rows, end = map(json.loads, f)
    batch_size(h, "bolt.peer-trial")
    require((type(h.get("answer_example")) is bool and (not h["answer_example"] or h["model"] != FIXTURE))
            if h["schema"] == SCHEMA else "answer_example" not in h, "Invalid presentation setting")
    require(("operation_first" not in h if h["schema"].endswith("/1")
             else type(h.get("operation_first")) is bool and
             (not h["operation_first"] or h["model"] != FIXTURE)), "Missing or invalid grammar mode")
    if h["schema"] == CURRENT:
        require(h.get("help_level") in ("auto", "minimal", "guided")
                and type(h.get("reuse_prefix")) is bool and (not h["reuse_prefix"]
                or h["runtime"] == "0.3.19" and h["model"] != FIXTURE), "Invalid prefix setting")
    else:
        require("reuse_prefix" not in h and "help_level" not in h, "Unexpected legacy settings")
    require(h["fixture"] == fixture_id() and h["startup_us"] > 0
            and end["finished_ns"] > h["started_ns"] and h["runtime"] and h["model"]
            and (h["model"] == FIXTURE) == (h["runtime"] == "fixture"), "Different peer or exercise")
    require(all(re.fullmatch("[0-9a-f]{64}", h[k]) for k in ("model", "binary", "peer", "driver"))
            and 1 <= h["threads"] <= 16 and 128 <= h["memory_mib"] <= 32768,
            "Unidentified software or resource settings")
    tasks, modes = h["tasks"], h["modes"]
    require(tasks and modes and len(tasks) == len(set(tasks)) and set(tasks) <= set(TASKS)
            and len(modes) == len(set(modes)) and set(modes) <= set(MODES)
            and len({r["id"] for r in rows}) == len(rows), "Repeated trial")
    order = [(task, mode) for i, task in enumerate(tasks)
             for mode in (modes if i % 2 == 0 else modes[::-1])]
    require([(r["task"], r["mode"]) for r in rows] == order, "Missing observations")
    for row in rows:
        audit_result(h, row)
    return h, rows


def audit_coverage(h, row, local, tokens):
    cache = row.get("cache")
    body = row.get("transport")
    require(isinstance(cache, dict) and isinstance(body, dict), "Missing observation coverage")
    covered = [t for t in tokens if t.get("cached_input") is not None]
    require(all(type(t["cached_input"]) is int and 0 <= t["cached_input"] < t["input"] for t in covered)
            and (len(covered) == len(tokens) if h["reuse_prefix"] else not covered)
            and (not covered or covered[0]["cached_input"] == 0), "Unexpected local cache counters")
    reused = sum(t["cached_input"] for t in covered)
    total = sum(t["input"] for t in covered)
    hits = sum(t["cached_input"] > 0 for t in covered)
    require(all(type(cache.get(k)) is int or cache.get(k) is None for k in (
                "reporting_turns", "positive_reads", "covered_input_tokens", "covered_cached_tokens"))
            and all(type(cache.get(k)) is float or cache.get(k) is None for k in (
                "coverage", "observed_hit_rate", "observed_share"))
            and cache == dict(reporting_turns=len(covered), coverage=len(covered)/len(local),
                          positive_reads=hits if covered else None,
                          observed_hit_rate=hits/len(covered) if covered else None,
                          covered_input_tokens=total if covered else None,
                          covered_cached_tokens=reused if covered else None,
                          observed_share=reused/total if total else None, eligible_hit_rate=None)
            and row["usage"]["cached_input_tokens"] == (reused if covered else None),
            "Cache coverage differs from native reports")
    require(all(k in body and (body[k] is None or type(body[k]) is int) for k in (
                "request_body_bytes", "request_bodies", "response_bytes_observed", "projection_bytes"))
            and body["response_bytes_observed"] == (sum(s["bytes_out"] or 0 for s in local) or None)
            and body["request_body_bytes"] == (sum(s["bytes_in"] or 0 for s in local) or None)
            and body.get("request_bodies") == sum(bool(s["bytes_in"]) for s in local)
            and body.get("projection_bytes") ==
                (sum(s["bytes_out"] or 0 for s in row["spans"] if s["op"] == "context") or None),
            "Request bytes differ from span measurements")
    help_note = row.get("coaching")
    require("coaching" in row and (help_note is None or (isinstance(help_note, dict)
            and h["help_level"] != "minimal"
            and help_note.get("shape") in ("read", "edit", "cite")
            and (help_note["shape"] != "edit" or row["task"] == "fix")
            and type(help_note.get("context_bytes")) is int and 1 <= help_note["context_bytes"] <= 1024
            and type(help_note.get("decision")) is int and 1 <= help_note["decision"] <= len(local)+1
            and (help_note.get("trigger") == "guided" if h["help_level"] == "guided" else
                 help_note.get("trigger") == "recovery" and help_note["decision"] > 1))),
            "Unexpected example")


def audit_result(h, row):
    u = row["usage"]
    require(row["model"] == h["model"] and row["provider"] == "local" and not row["host_changes"]
            and row["checkout_unchanged"] and row["historical_match"] and not row["unresolved"]
            and 0 < row["elapsed_us"] <= row["wall_us"] and u["guest_attempts"] == 0
            and not any(u.get(k) for k in ("api_key_calls", "codex_invocations", "bedrock_requests",
                                           "chatgpt_requests")), "Changed source, provider or timing")
    spans = row["spans"]
    local = [s for s in spans if s["op"] == "local"]
    require([s["seq"] for s in spans] == list(range(1, len(spans)+1))
            and len(local) == u["local_requests"] and 0 < len(local) <= 4
            and all(s["us"] >= 0 for s in spans), "Missing local calls")
    ops = [s["op"] for s in spans]
    completed = [s["op"] for s in spans if s["outcome"] == "complete"]
    require(ops[:3] == ["snapshot", "plan", "journal_open"]
            and ops.count("focus") == int(row["mode"] == "focus")
            and u["edits"] == completed.count("seal")
            and u["checks"] == completed.count("record_check") == completed.count("grade")
            and u["edits"] == completed.count("candidate")
            and completed.count("baseline") == int(row["task"] == "fix")
            and sum(s["us"] for s in local) <= row["elapsed_us"]
            and all(s["first_byte_us"] is None or 0 <= s["first_byte_us"] <= s["us"] for s in local),
            "Missing or stale tool timings")
    token_reports = [s["tokens"] for s in local if s["tokens"] is not None]
    require(len(token_reports) == u["reported_turns"]
            and all(s["tokens"] is not None or s["outcome"] != "complete" for s in local)
            and all(s["tokens"] is None or s["op"] == "local" for s in spans)
            and all(0 <= t["input"] <= 1048576 and 0 <= t["output"] <= 4096 for t in token_reports)
            and all(sum(t[k] for t in token_reports) == (u[k+"_tokens"] or 0) for k in ("input","output")),
            "Token usage differs from the observed responses")
    if h["schema"] == CURRENT:
        audit_coverage(h, row, local, token_reports)
    if row["peer_kib"] is not None:
        p = row["peer_kib"]
        require(0 < p["VmRSS"] <= p["VmHWM"] <= 1024 * h["memory_mib"] and p["VmSwap"] >= 0,
                "Invalid peer memory")
    require(all(re.fullmatch("[0-9a-f]{64}", row[k]) for k in ("base", "checker"))
            and re.fullmatch("[0-9a-f]{32}", row["id"]) and row["exit"] == EXIT.get(row["status"])
            and all(type(row[k]) is bool for k in ("cited", "correct_answer", "empty_patch", "exact_patch"))
            and not (row["empty_patch"] and row["exact_patch"]), "Missing identity or inconsistent outcome")
    require(all(row["usage"][k] == 0 for k in ("input_tokens", "output_tokens"))
            if h["model"] == FIXTURE else all(t["input"] and t["output"] for t in token_reports),
            "Unexpected model or fixture counts")
    if row["exit"] == 0:
        require(row["status"] == ("answered" if row["task"] == "ask" else "verified")
                and (h["model"] == FIXTURE or u["input_tokens"] > 0 and u["output_tokens"] > 0),
                "Unsupported successful outcome")
    if row["task"] == "ask":
        require(row["candidate"] is None and row["empty_patch"] and not row["first_eligible_us"]
                and u["edits"] == u["checks"] == 0, "Changed a read-only task")
    elif row["status"] == "verified":
        require(row["first_eligible_us"] and re.fullmatch("[0-9a-f]{64}", row["candidate"] or "")
                and not row["empty_patch"] and u["edits"] >= 1
                and u["checks"] == u["edits"]+1 and row["checks_passed"] == row["checks_total"] == 3,
                "Wrong repair evidence")
    if row["task"] == "fix" and row["first_eligible_us"] is not None:
        require(0 < row["first_eligible_us"] <= row["elapsed_us"], "Invalid first eligible time")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", type=Path)
    mode.add_argument("--gguf", type=Path)
    mode.add_argument("--fixture", action="store_true")
    parser.add_argument("--sha256", help="Expected model digest")
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--tasks", nargs="+", choices=TASKS, default=list(TASKS))
    parser.add_argument("--modes", nargs="+", choices=MODES, default=list(MODES))
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--batch-tokens", type=int, default=512)
    parser.add_argument("--operation-first", action="store_true")
    parser.add_argument("--interrupt-eval", action="store_true")
    parser.add_argument("--reuse-prefix", action="store_true")
    parser.add_argument("--help-level", choices=("auto", "minimal", "guided"), default="auto")
    parser.add_argument("--memory-mib", type=int, default=4096)
    args = parser.parse_args()
    if args.audit:
        h, rows = audit(args.audit)
        print("Runtime", h["runtime"], "startup", h["startup_us"], "µs")
        for row in rows:
            display(row)
    else:
        if not args.binary or not args.out or (args.gguf and not args.sha256):
            parser.error("Supply --binary, --out and the expected --sha256 for a GGUF")
        if len(set(args.tasks)) != len(args.tasks) or len(set(args.modes)) != len(args.modes):
            parser.error("Choose each task and mode once")
        if args.fixture and (args.operation_first or args.interrupt_eval or args.reuse_prefix):
            parser.error("Grammar and evaluation experiments require a GGUF")
        if not 1 <= args.batch_tokens <= 512 or (args.fixture and args.batch_tokens != 512):
            parser.error("Use 1–512 batch tokens for a GGUF and the default for fixtures")
        if not 1 <= args.threads <= 16 or not 128 <= args.memory_mib <= 32768:
            parser.error("Use 1–16 CPU threads and a 128–32768 MiB memory allowance")
        capture(args)
        audit(args.out)


if __name__ == "__main__":
    main()
