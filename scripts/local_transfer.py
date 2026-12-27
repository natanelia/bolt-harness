"""Development-only offline PTY transfer trials on fixed, generated projects.

The scripted path must pass before real inference. See
evidence/development/local-transfer/README.md for design and limitations.
"""
import argparse
from collections import Counter
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import select
import sys
import tempfile
import termios
import time
from types import SimpleNamespace

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import bench_peer as lab
from bench_port_session import compact, digest, file_record
import check_chat as tty
from check_chat_export import type_code
from check_chat_flow import EMPTY
from compare import require

EXE = "ce812a1b48d9c67b1f7f3c79cd2a31012403bf8790f66b430e711096e73c6510"
PEER = "96046dc50f8ea22c65786933a64c50e5b9a010b8d4542b9ce05be8ffb97f07da"
MODEL = "cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046"
CHECKER = "ba1141834bb511e35066e75df3e40569c2244ebd4de63634a58d13b9d7711a1f"
LIMITS = dict(seconds=240, max_model_calls=4, max_changes=2, max_guest_runs=3,
              memory_mib=5120, paid_api_limit_microusd=0)
ARMS = ("default", "layout", "search")
CASES = {
    "witness": dict(
        path="sensor.py", line=3, symbol="SENSOR", old="Quartz", new="Ruby",
        files={"sensor.py": "CHANNEL = 'Silver'\n\nSENSOR = 'Quartz'\nFALLBACK = 'Cedar'\n",
               "archive.py": "HISTORIC = 'Quartz'\n", "metrics.py": "LIMIT = 5\n"},
        ask="Which material does SENSOR select?\nGive the unquoted name only. Cite the line where SENSOR is set.",
        fix="Switch the SENSOR from Quartz to Ruby. Preserve everything else."),
    "python": dict(
        path="ingest.py", line=2, symbol="batch_size", old="48", new="63",
        files={"ingest.py": "parallelism = 2\nbatch_size = 48\ncache_ttl = 48\n",
               "settings.py": "interval = 48\n", "jobs.py": "DEFAULT_GROUP = 6\n"},
        ask="Which integer initializes batch_size?\nGive only the number. Cite its definition.",
        fix="Set batch_size from 48 to 63. Preserve all other values."),
    "typescript": dict(
        path="dispatch.ts", line=2, symbol="primaryDock", old="Kiel", new="Turku",
        files={"dispatch.ts": "export const route = 12;\nexport const primaryDock = 'Kiel';\n"
                              "export const fallbackDock = 'Tallinn';\n",
               "ports.ts": "export const historicDock = 'Kiel';\n", "map.ts": "export const scale = 9;\n"},
        ask="What string does primaryDock export?\nReturn just its value without quotes and cite the definition.",
        fix="Update primaryDock from Kiel to Turku without changing the other exports."),
    "javascript": dict(
        path="labels.js", line=1, symbol="AREA_NAME", old="Misty Hills", new="Moon Lake",
        files={"labels.js": 'export const AREA_NAME = "Misty Hills";\nexport const suffix = "Park";\n',
               "names.js": 'export const PREVIOUS = "Misty Hills";\n', "paths.js": 'export const root = "/";\n'},
        ask="Which name is assigned to AREA_NAME?\nRespond with only the unquoted value. Cite the assignment.",
        fix="Rename AREA_NAME from Misty Hills to Moon Lake. Leave every other name untouched."),
}
TRIALS = tuple((name, task) for i, name in enumerate(CASES)
               for task in (("ask", "fix") if i % 2 == 0 else ("fix", "ask")))
OPS = ("query-symbol", "query-other", "read-target", "read-other", "inspect-other",
       "finish", "change", "discover", "run-withheld", "unknown")
IDENTIFIER = re.compile(r"\b(?:[A-Z][A-Z0-9_]+|[a-z]\w*_\w+|[a-z][a-z0-9]*(?:[A-Z][a-z0-9]+)+)\b")


def wire(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)+"\n").encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def scope(case, writable):
    return [dict(path=name, bytes=len(body.encode()), editable=writable, create=False)
            for name, body in sorted(case["files"].items())]


def revision(files, writable):
    return digest(b"bolt.project/1", compact([file_record(name, text.encode(), writable)
                                             for name, text in sorted(files.items())]))


def corrected(case):
    path = case["path"]
    lines = case["files"][path].splitlines(keepends=True)
    index = case["line"] - 1
    require(lines[index].count(case["old"]) == 1 and case["symbol"] in lines[index], "Ambiguous target")
    lines[index] = lines[index].replace(case["old"], case["new"])
    return {**case["files"], path: "".join(lines)}


def diff(case):
    path = case["path"]
    return "".join(difflib.unified_diff(case["files"][path].splitlines(True), corrected(case)[path].splitlines(True),
                                        "a/"+path, "b/"+path))


def cite(case, ref, files, root):
    if ref.get("path") not in files:
        return False
    data = files[ref["path"]].encode()
    i, j = ref.get("from"), ref.get("to")
    if type(i) is not int or type(j) is not int or not 0 <= i < j <= len(data):
        return False
    lines = data.splitlines(keepends=True)
    start = sum(len(line) for line in lines[:case["line"]-1])
    end = start + len(lines[case["line"]-1].rstrip(b"\r\n")) if len(lines) >= case["line"] else start
    return (ref["path"] == case["path"] and ref.get("revision") == root and i <= start < end <= j
            and ref.get("line") == 1 + data[:i].count(b"\n")
            and ref.get("content") == digest(b"bolt.span/1", data[i:j]))


def grade(row):
    """Keep the actual receipt status. An exact unverified save is still partial."""
    case = CASES[row["case"]]
    ask = row["task"] == "ask"
    start = revision(case["files"], not ask)
    finish = revision(corrected(case), True)
    target = case["files"][case["path"]].encode()
    refs = row["refs"]
    cited = bool(refs) and all(cite(case, r, case["files"] if ask else corrected(case),
                                  start if ask else finish) for r in refs)
    answer = ask and row["answer"] == sha(case["old"].encode())
    exact_patch = not ask and row["patch"] == sha(diff(case).encode()) and row["candidate"] == finish
    clean = not row["unresolved"] and row["base"] == start and row["scope"] == scope(case, not ask)
    if ask:
        exact = clean and answer and cited and row["status"] == "answered" and row["project"] == start
        exact = exact and not row["host_changes"] and row["patch"] == sha(b"") and not row["candidate"]
    else:
        exact = clean and exact_patch and row["project"] == finish and row["status"] == "partial"
        exact = exact and row["host_changes"] and row["saved"] and row["backups"] == [sha(target)]
    return dict(value=answer, cited=cited, exact_patch=exact_patch, delivered=bool(exact))


def hint(state):
    """Suggest only a search, from a single code-shaped token already in the user request."""
    if (state.get("recent") != [] or state.get("base") != "r0" or state.get("continued") is not False
            or state.get("remaining_decisions") != LIMITS["max_model_calls"]
            or state.get("mode") not in ("ask", "chat") or state.get("omissions") != 0
            or "guidance" in state or "response" in state or state.get("permissions", {}).get("live") is not False):
        return ""
    tokens = set(IDENTIFIER.findall(state["goal"]))
    if len(tokens) != 1:
        return ""
    query, = tokens
    if not query.isascii() or len(query) > 64:
        return ""
    action = dict(op="inspect", path="", start=0, end=0, query=query)
    return "\nTo locate this identifier in the project, you can search with " + compact(dict(action=action)).decode()


def example_size(case, task):
    first = dict(mode="ask" if task == "ask" else "chat", goal=case[task], recent=[], continued=False, omissions=0,
                 base="r0", remaining_decisions=LIMITS["max_model_calls"], permissions=dict(live=False))
    return len(hint(first).encode())


def describe(action, case):
    if action.get("op") == "inspect":
        if action.get("query"):
            return "query-symbol" if action["query"] == case["symbol"] else "query-other"
        if action.get("path"):
            return "read-target" if action["path"] == case["path"] else "read-other"
        return "inspect-other"
    if action.get("op") == "run":
        return "run-withheld"
    return action.get("op") if action.get("op") in ("finish", "change", "discover") else "unknown"


def scripted(state, case, task):
    if not state["recent"]:
        return dict(op="inspect", path="", query=case["symbol"], start=0, end=0)
    if task == "ask":
        return dict(op="finish", refs=["s1"], answer=case["old"])
    if state["base"] == "r0":
        return dict(op="change", base="r0", edits=[dict(span="s1", old=case["old"], new=case["new"])])
    return dict(op="finish", refs=["s2"], answer="Updated the requested assignment.")


def serve(arm):
    """Observe the exact sampled action. No response text or credentials leave the temporary project."""
    sys.path.insert(0, str(lab.PEER.parent))
    import peer
    original = peer.llama_backend

    def observe(request, checkpoint, decide=None):
        prompt = request["prompt"]
        state = peer.strict_object(prompt.removesuffix("\n").rsplit("\n", 1)[-1])
        name, task = next((n, t) for n, t in TRIALS if state["goal"] == CASES[n][t])
        case = CASES[name]
        trusted = task == "fix"
        require(state["permissions"] == dict(project_edits=trusted, live=False, host_commands=False)
                and state["mode"] == ("chat" if trusted else "ask")
                and [f["path"] for f in state["files"]] == sorted(case["files"]), "Unsafe scope")
        tail = hint(state) if arm == "search" else ""
        require(len(tail.encode()) <= 256 and len((prompt+tail).encode()) <= 65536, "Prompt too large")
        with Path(name+"-"+task+".log").open("ab") as out:
            # The intervention cannot see file contents before the first lookup.
            out.write(wire(dict(extra=len(tail.encode()), initial=sha(prompt.encode()) if not state["recent"] else None)))
            out.flush()
            if decide is None:
                result = dict(action=scripted(state, case, task), input_tokens=0, output_tokens=0)
            else:
                result = decide(dict(request, prompt=prompt+tail), checkpoint)
            op = describe(result["action"], case)
            out.write(wire(dict(op=op)))
            # No model-generated program, command or check can run in this experiment.
            if op == "run-withheld":
                raise ValueError
            return result

    def native(*args, **kwargs):
        import llama_cpp
        require(llama_cpp.__version__ == "0.3.19" and not llama_cpp.llama_supports_gpu_offload()
                and not kwargs.get("reuse_prefix"), "Unreviewed model runtime")
        identity, decide = original(*args, **kwargs)
        return identity, lambda req, check: observe(req, check, decide)

    require(arm in (*ARMS, "scripted") and os.sched_getaffinity(0) == {2, 3}, "Unexpected arm or affinity")
    peer.llama_backend = native
    peer.decide_fixture = observe
    sys.argv = sys.argv[2:]
    if arm in ("layout", "search"):
        sys.argv.append("--action-layout")
    peer.main()


def await_editor(fd, secret):
    deadline = time.monotonic() + LIMITS["seconds"] + 12
    data = bytearray()
    while True:
        left = deadline - time.monotonic()
        require(left > 0 and select.select([fd], [], [], left)[0], "PTY did not return")
        chunk = os.read(fd, 8192)
        require(chunk and len(data) < 256 * 1024, "PTY disconnected or excessive output")
        data.extend(chunk)
        # One bracketed-paste enable starts the busy editor, a second
        # restores the normal composer, possibly with a failed draft.
        if (data.count(tty.PROMPT) >= 2 and re.search(rb"\r\x1b\[\d+C$", data)
                and not termios.tcgetattr(fd)[3] & (termios.ECHO | termios.ICANON)):
            require(secret.encode() not in data and b"Working" in data, "Unsafe terminal output")
            return data


def task_command(state, profile):
    return ["chat", "--state", state, "--provider", "local", "--local-profile", profile,
            "--timeout", str(LIMITS["seconds"]), "--max-decisions", str(LIMITS["max_model_calls"]),
            "--max-edits", str(LIMITS["max_changes"]), "--memory-mib", str(LIMITS["memory_mib"])]


def trial(binary, home, proc, profile, key, name, task):
    case = CASES[name]
    project, state = home/"project", home/"state"
    project.mkdir(parents=True)
    for path, text in case["files"].items():
        (project/path).write_bytes(text.encode())
    ids = {p.name: p.stat().st_ino for p in project.iterdir()}
    started = lab.now()
    with tty.terminal(binary, home, task_command(state, profile), BOLT_LOCAL_SECRET=key) as (child, fd, _):
        tty.receive(fd, EMPTY)
        os.write(fd, b"/permissions\r")
        offer = tty.receive(fd, b"then Enter")
        require(b"[r] Read only" in offer and b"[y] Trusted" in offer, "Missing project access choices")
        type_code(child, fd, b"r" if task == "ask" else b"y")
        selected = tty.receive(fd, EMPTY)
        require((b"Read only" if task == "ask" else b"Trusted") in selected, "Unexpected access")
        sent = lab.now()
        message = b"\x1b[200~" + case[task].encode() + b"\x1b[201~\r"
        require(os.write(fd, message) == len(message), "Short terminal submission")
        result = await_editor(fd, key)
        done = lab.now()
        if not result.endswith(EMPTY):
            os.write(fd, b"\x15")
            tty.receive(fd, EMPTY)
        os.write(fd, b"/exit\r")

    journal, = state.glob("*.bolt")
    log = lab.invoke(binary, project, dict(HOME=str(home), PATH="", BOLT_LOCAL_SECRET=key), ["explain", journal.stem])
    r = log[-1]["receipt"]
    require(r["task"] == journal.stem and r["exit"] == log[-1]["exit"] and r["provider"] == "local"
            and not r["contract"] and proc.poll() is None and r["status"] == log[-1]["status"], "Missing receipt")
    require(set(p.name for p in project.iterdir()) == set(ids)
            and all(p.is_file() and not p.is_symlink() and p.stat().st_nlink == 1 and p.stat().st_mode & 0o777 == 0o600
                    and (task != "ask" or ids[p.name] == p.stat().st_ino) for p in project.iterdir()),
            "Unsafe project write")
    files = {p.name: p.read_bytes().decode() for p in project.iterdir()}
    spans = [e["data"] for e in log if e.get("operation") == "timing"]
    local = [dict(us=s["finish_us"]-s["start_us"], tokens=s["metrics"].get("tokens"),
                  first_byte_us=s["metrics"].get("first_byte_us"), complete=s["outcome"] == "complete")
             for s in spans if s["operation"] == "local"]
    patch = "".join(e["part"] for e in log if e["event"] == "patch").encode()
    observed = (home.parent/(name+"-"+task+".log")).read_bytes()
    actions = []
    for entry in map(json.loads, observed.splitlines()):
        if "op" not in entry:
            actions.append(entry)
        else:
            actions[-1].update(entry)
    usage = r["usage"]
    row = {k: r[k] for k in ("base", "candidate", "checker", "scope", "status", "exit", "intent", "host_changes",
                              "limits", "elapsed_us")}
    row.update(case=name, task=task, id=r["task"], answer=sha(r.get("answer", "").encode()), refs=r.get("references", []),
               project=revision(files, task=="fix"), patch=sha(patch), unresolved=len(r["unresolved_effects"]),
               backups=sorted(lab.sha(p) for p in state.glob("*-original/*.before")),
               model=r["local"]["model"], fixture=r["local"]["fixture"], local=local, actions=actions,
               saved=any(s["operation"] == "project_save" and s["outcome"] == "complete" for s in spans),
               setup_us=sent-started, wall_us=done-sent, peer_kib=lab.peer_memory(proc.pid),
               controller_pss_kib=r["memory"].get("controller_pss_peak_sample_kib"),
               usage={k: usage.get(k) for k in ("local_requests", "reported_turns", "input_tokens", "output_tokens",
                                            "guest_attempts", "checks", "edits", "codex_invocations",
                                            "bedrock_requests", "chatgpt_requests", "api_key_calls")})
    row["grade"] = grade(row)
    return row


def config(arm):
    return dict(schema="bolt.local-transfer/1", driver=lab.sha(HERE), peer=PEER, binary=EXE,
                model=lab.FIXTURE if arm == "scripted" else MODEL, fixture=sha(wire(CASES)), arm=arm,
                order=list(reversed(TRIALS)) if arm == "layout" else TRIALS, cpu=[2, 3], threads=2,
                runtime="scripted" if arm == "scripted" else "llama-cpp-python 0.3.19 CPU",
                memory_mib=128 if arm == "scripted" else 4096, batch_tokens=512, limits=LIMITS,
                helpers={name: lab.sha(HERE.parent/name) for name in (
                    "bench_peer.py", "bench_port_session.py", "check_chat.py", "check_chat_export.py")})


def check(row, arm):
    fixture = arm == "scripted"
    task, name = row["task"], row["case"]
    case = CASES[name]
    writes = task == "fix"
    u, local = row["usage"], row["local"]
    require(row["fixture"] is fixture and row["model"] == (lab.FIXTURE if fixture else MODEL)
            and row["checker"] == CHECKER and row["limits"] == LIMITS and not row["unresolved"]
            and row["status"] in lab.EXIT and lab.EXIT[row["status"]] == row["exit"]
            and row["intent"] == ("chat" if writes else "ask")
            and row["base"] == revision(case["files"], writes)
            and row["scope"] == scope(case, writes) and re.fullmatch("[a-f0-9]{32}", row["id"])
            and row["setup_us"] > 0 and 0 < row["elapsed_us"] <= row["wall_us"]
            and u["bedrock_requests"] in (0, None)
            and all(u[k] == 0 for k in ("guest_attempts", "checks", "codex_invocations",
                                         "chatgpt_requests", "api_key_calls")), "Wrong input, policy or status")
    require(row["saved"] == row["host_changes"] == bool(row["backups"])
            and (writes or not u["edits"]) and 0 <= u["edits"] <= LIMITS["max_changes"]
            and (row["saved"] and writes or row["project"] == row["base"]), "Unaccounted checkout mutation")
    require(1 <= len(local) == u["local_requests"] == len(row["actions"]) <= LIMITS["max_model_calls"]
            and sum(s["us"] for s in local) <= row["elapsed_us"]
            and re.fullmatch("[a-f0-9]{64}", row["actions"][0]["initial"]) and row["grade"] == grade(row), "Wrong task or grade")
    reports = []
    for i, (s, act) in enumerate(zip(local, row["actions"], strict=True)):
        require((s["first_byte_us"] is None or 0 <= s["first_byte_us"] <= s["us"]) and s["us"] >= 0
                and type(act["extra"]) is int and 0 <= act["extra"] <= 256
                and act["extra"] == (example_size(case, task) if not i and arm == "search" else 0)
                and (act.get("op") in OPS or (not s["complete"] and "op" not in act)),
                "Unexpected intervention or missing action")
        if s["tokens"] is not None:
            require(act["op"] in OPS and s["tokens"].get("cached_input") is None, "Unexpected unreported action or reuse")
            reports.append(s["tokens"])
        else:
            require(not s["complete"], "Missing token data")
    require(len(reports) == u["reported_turns"] and
            all(sum(s[k] for s in reports) == (u[k+"_tokens"] or 0) and
                all(type(s[k]) is int and (s[k] == 0 if fixture else s[k] > 0) for s in reports)
                for k in ("input", "output")), "Token denominator changed")
    if fixture:
        require(row["grade"]["delivered"], "Scripted path did not deliver its expected result")


def summary(rows):
    keys = ("input_tokens", "output_tokens", "local_requests", "reported_turns")
    totals = {key: sum(r["usage"][key] or 0 for r in rows) for key in keys}
    if not totals["reported_turns"]:
        totals["input_tokens"] = totals["output_tokens"] = None
    return dict(attempts=len(rows), status=dict(Counter(r["status"] for r in rows)),
                exact_answers=sum(r["task"] == "ask" and r["grade"]["delivered"] for r in rows),
                exact_saves=sum(r["task"] == "fix" and r["grade"]["delivered"] for r in rows),
                reported=totals, complete=totals["local_requests"] == totals["reported_turns"],
                wall_us=sum(r["wall_us"] for r in rows))


def capture(binary, model, arm, out):
    binary = binary.resolve(strict=True)
    require(os.sched_getaffinity(0) == {2, 3} and lab.sha(binary) == EXE and lab.sha(lab.PEER) == PEER
            and (not model if arm == "scripted" else model and lab.sha(model) == MODEL), "Unexpected inputs")
    cfg = config(arm)
    args = SimpleNamespace(python=Path(sys.executable), fixture=arm == "scripted", gguf=model,
                           memory_mib=cfg["memory_mib"], threads=2, batch_tokens=512, sha256=cfg["model"])
    with tempfile.TemporaryDirectory() as tmp, out.open("xb") as stream:
        chain = hashlib.sha256()
        def emit(row):
            body = wire(row)
            require(stream.write(body) == len(body), "Short observation")
            chain.update(body)
            stream.flush()
            os.fsync(stream.fileno())

        root = Path(tmp)
        key = secrets.token_hex(32)
        env = dict(HOME=tmp, PATH="", TMPDIR=tmp, OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1",
                   BOLT_LOCAL_SECRET=key)
        rows = []
        with lab.session(args, root, env, service=("-B", HERE, "--serve", arm)) as (proc, profile, launch):
            emit(dict(config=cfg, launch_us=launch, started_ns=time.time_ns()))
            for name, task in cfg["order"]:
                row = trial(binary, root/(name+task), proc, profile, key, name, task)
                emit(row)
                check(row, arm)
                rows.append(row)
                print(arm, name, task, row["status"], row["grade"]["delivered"], round(row["wall_us"]/1e6, 3),
                      [a.get("op") for a in row["actions"]], flush=True)
        require(config(arm) == cfg and lab.sha(binary) == EXE and lab.sha(lab.PEER) == PEER, "Source drift")
        emit(dict(finished_ns=time.time_ns(), summary=summary(rows), digest=chain.hexdigest()))


def audit(path, expected=None):
    chain = hashlib.sha256()
    with path.open("rb") as stream:
        def take(final=False):
            body = stream.readline(65537)
            load = json.loads(body)
            require(len(body) <= 65536 and wire(load) == body, "Oversized or malformed transfer record")
            if not final:
                chain.update(body)
            return load
        header = take()
        arm = header["config"]["arm"]
        require(arm in (*ARMS, "scripted") and (expected is None or expected == arm) and header["launch_us"] > 0
                and wire(header["config"]) == wire(config(arm)), "Changed trial identity")
        rows = []
        for case, task in config(arm)["order"]:
            row = take()
            require((row["case"], row["task"]) == (case, task)
                    and not any(r["id"] == row["id"] for r in rows), "Missing or repeated task")
            check(row, arm)
            rows.append(row)
        end = take(True)
        require(not stream.read(1) and end["digest"] == chain.hexdigest()
                and end["finished_ns"] > header["started_ns"] and wire(end["summary"]) == wire(summary(rows)),
                "Altered transfer results")
    return rows


def main():
    if sys.argv[1:2] == ["--serve"]:
        serve(sys.argv[2])
        return
    parser = argparse.ArgumentParser(description=__doc__)
    op = parser.add_mutually_exclusive_group(required=True)
    op.add_argument("--capture", choices=(*ARMS, "scripted"))
    op.add_argument("--audit", type=Path)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--gguf", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--scripted", type=Path, help="Required successful fixture record before real inference")
    args = parser.parse_args()
    if args.capture:
        if not args.out or not args.binary or args.capture != "scripted" and (not args.scripted or not args.gguf):
            parser.error("Supply --out, --binary, and for inference the pinned --gguf and --scripted record")
        if args.capture != "scripted":
            audit(args.scripted, "scripted")
        os.umask(0o077)
        capture(args.binary, args.gguf, args.capture, args.out)
    print(json.dumps(summary(audit(args.audit or args.out)), indent=2))


if __name__ == "__main__":
    main()
