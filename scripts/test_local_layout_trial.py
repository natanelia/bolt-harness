"""Offline development experiment on synthetic projects. No credentials or live model service."""
import argparse
import difflib
import hashlib
import json
import os
from pathlib import Path
import platform
import secrets
import sys
import tempfile
import time
from types import SimpleNamespace

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import bench_peer as lab
from bench_port_session import compact, digest, file_record
from compare import require
import test_local_layout as presentation

SCHEMA = "bolt.local-layout/1"
MODEL = "cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046"
VERSION = "0.3.19"
MEMORY = 4096
DEV = dict(path=lab.PATH, before=lab.SOURCE, answer="Grey", line=1, goals=lab.GOALS, checks=lab.CONTRACT,
           after="export const color = 'Gray';\nexport const fallback = 'Blue';\n")
HOLDOUT = dict(path="routes.ts", line=2, answer="Oslo",
               before="export const region = 'Dawn';\nexport const depot = 'Oslo';\nexport const backup = 'Milan';\n",
               after="export const region = 'Dawn';\nexport const depot = 'Turin';\nexport const backup = 'Milan';\n",
               goals=dict(ask="What string value is exported by depot?\nReturn just the value, without quotes, and cite its definition.",
                          fix="Change depot from Oslo to Turin. Keep the other exports unchanged."),
               checks={"kind": "text", "cases": [
                   dict(name="new", path="routes.ts", literal="Turin", before=0, after=1),
                   dict(name="old", path="routes.ts", literal="Oslo", before=1, after=0),
                   dict(name="unchanged", path="routes.ts", literal="export const backup = 'Milan';", before=1, after=1)]})
CASES = dict(development=DEV, holdout=HOLDOUT)
BLOCKS = (("development", "control"), ("development", "layout"),
          ("holdout", "layout"), ("holdout", "control"))
ORDER = (("ask", "fresh"), ("ask", "focus"), ("fix", "focus"), ("fix", "fresh"))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return (json.dumps(obj, separators=(",", ":"), sort_keys=True, allow_nan=False)+"\n").encode()


def revision(case, key, writable):
    files = [file_record(case["path"], case[key].encode(), writable)]
    return digest(b"bolt.project/1", compact(files))


def patch_for(case):
    return "".join(difflib.unified_diff(case["before"].splitlines(True), case["after"].splitlines(True),
                                        "a/"+case["path"], "b/"+case["path"]))


def observed(case, key):
    rows = [dict(id=i, kind="return", value=case[key].count(test["literal"]), after=[])
            for i, test in enumerate(case["checks"]["cases"])]
    return digest(b"bolt.observations/1", compact(dict(error=None, line=None, rows=rows)))


def citation(case, refs):
    raw = case["before"].encode()
    lines = raw.splitlines(keepends=True)
    begin = sum(map(len, lines[:case["line"]-1]))
    finish = begin + len(lines[case["line"]-1].rstrip(b"\r\n"))
    covered = False
    for ref in refs:
        i, j = ref["from"], ref["to"]
        require(type(i) is type(j) is int and 0 <= i < j <= len(raw), "Invalid reference bounds")
        descriptor = dict(path=case["path"], revision=revision(case, "before", False),
                          line=1 + raw[:i].count(b"\n"), content=digest(b"bolt.span/1", raw[i:j]))
        require(encode(ref) == encode(dict(descriptor, **{"from": i, "to": j})), "Stale citation")
        covered |= i <= begin and j >= finish
    return covered


def verdict(case, row):
    proof = row["proof"]
    asking = row["task"] == "ask"
    require(revision(case, "before", not asking) == row["base"], "Wrong base or permissions")
    require(not proof["refs"] or asking, "Unexpected repair references")
    grade = dict(correct_answer=proof["answer"] == sha(case["answer"].encode()),
                 cited=citation(case, proof["refs"]), empty_patch=proof["patch"] == sha(b""),
                 exact_patch=proof["patch"] == sha(patch_for(case).encode()))
    if asking:
        require(not proof["before"] and not proof["after"], "Check during read")
    else:
        contract_id = digest(b"bolt.contract-file/1", json.dumps(case["checks"]).encode())
        contract = digest(b"bolt.contract/1", compact([contract_id, row["checker"], case["checks"]]))
        require(proof["contract"] == contract, "Unexpected acceptance rules")
        for key, revision_key in (("before", "base"), ("after", "candidate")):
            if key == "after" and row["status"] != "verified":
                continue
            expected = dict(baseline=key == "before", revision=row[revision_key], contract=contract,
                            observed_digest=observed(case, key), passed=3, total=3, skips=0, failures=[])
            require(encode(proof[key]) == encode(expected), "Failed or missing required checks")
        if grade["exact_patch"]:
            require(row["candidate"] == revision(case, "after", True), "Stale candidate")
    return grade


def describe(action):
    op = action.get("op")
    if op == "inspect":
        for key in ("ranges", "handle", "queries"):
            if key in action:
                return key
        return "query" if action.get("query") else "read"
    return op if op in ("finish", "change", "run", "discover") else "unknown"


def serve(arm):
    """Wrap the messages at the native chat call. The result goes straight back to the original peer."""
    import llama_cpp
    require(llama_cpp.__version__ == VERSION, "Unreviewed CPU backend")
    peer = presentation.peer
    original = peer.checked_runtime

    def instrument(base):
        parent = original(base)

        class Runtime(parent):
            def create_chat_completion(self, **kwargs):
                message, = kwargs["messages"]
                require(message["role"] == "user", "Wrong channel")
                prompt, schema = message["content"], kwargs["response_format"]["schema"]
                rendered, shape = presentation.layout(prompt, schema) if arm == "layout" else (prompt, schema)
                require(shape == schema and rendered.startswith(prompt), "Changed data or constraints")
                kwargs["messages"] = [dict(message, content=rendered)]
                kwargs["response_format"]["schema"] = shape
                result = super().create_chat_completion(**kwargs)
                try:
                    content = result["choices"][0]["message"]["content"]
                    operation = describe(peer.strict_object(content)["action"])
                except (ValueError, AttributeError, KeyError, TypeError, IndexError):
                    operation = "unknown"
                with Path("observations.jsonl").open("ab") as log:
                    log.write(encode(dict(op=operation, extra=len(rendered.encode())-len(prompt.encode()))))
                return result

        return Runtime

    peer.checked_runtime = instrument
    sys.argv = sys.argv[2:]
    peer.main()


def trial(exe, root, env, proc, profile, case, task, mode):
    work = root/"project"
    work.mkdir(mode=0o700, parents=True)
    source = work/case["path"]
    source.write_bytes(case["before"].encode())
    source.chmod(0o600)
    before = source.stat()
    (root/"check.json").write_bytes(json.dumps(case["checks"]).encode())
    argv = [task, case["goals"][task], "--provider", "local", "--local-profile", profile,
            "--timeout", "300", "--max-decisions", "4", "--memory-mib", str(MEMORY+1024)]
    if task == "fix":
        argv += ["--file", case["path"], "--contract", "../check.json", "--max-edits", "2"]
    else:
        argv += ["--read", case["path"]]
    if mode == "focus":
        argv += ["--focus", case["path"]]
    start = lab.now()
    events = lab.invoke(exe, work, env, argv + ["--help-level", "auto"])
    wall = lab.now() - start
    receipt = events[-1]["receipt"]
    history = lab.invoke(exe, work, env, ["explain", receipt["task"]])
    require(receipt == history[-1]["receipt"] and events[-1]["exit"] == receipt["exit"]
            and receipt["local"]["fixture"] is False and proc.poll() is None, "Lost receipt or peer")
    require(list(work.iterdir()) == [source] and source.read_bytes() == case["before"].encode()
            and source.stat().st_ino == before.st_ino and source.stat().st_mode == before.st_mode,
            "Checkout changed")
    patch = "".join(e["part"] for e in history if e["event"] == "patch")
    proof = dict(answer=sha(receipt.get("answer", "").encode()), refs=receipt.get("references", []),
                 contract=receipt["contract"], patch=sha(patch.encode()))
    for key in ("before", "after"):
        grade = receipt.get(key)
        proof[key] = {k: grade[k] for k in ("baseline", "revision", "contract", "observed_digest", "passed",
                                           "total", "skips", "failures")} if grade else None
    after = proof["after"] or {}
    trace = [e["data"] for e in history if e.get("operation") == "timing"]
    timings = [dict(seq=s["seq"], op=s["operation"], outcome=s["outcome"], us=s["finish_us"]-s["start_us"],
                    first_byte_us=s["metrics"].get("first_byte_us"), tokens=s["metrics"].get("tokens"),
                    bytes_in=s["metrics"].get("bytes_in"), bytes_out=s["metrics"].get("bytes_out")) for s in trace]
    u = receipt["usage"]
    usage = {k: v for k, v in u.items() if type(v) in (int, bool) or v is None}
    log = root.parent/"observations.jsonl"
    operations = []
    if log.exists():
        operations = [json.loads(v) for v in log.read_bytes().splitlines()]
        log.unlink()
    row = {k: receipt[k] for k in ("status", "exit", "provider", "elapsed_us", "first_eligible_us",
                                    "host_changes", "base", "candidate", "checker")}
    row.update(task=task, mode=mode, id=receipt["task"], model=receipt["local"]["model"],
               unresolved=len(receipt["unresolved_effects"]), wall_us=wall, usage=usage, cache=u["cache"],
               transport=u["transport"], coaching=u.get("coaching"), spans=timings, proof=proof,
               peer_kib=lab.peer_memory(proc.pid), historical_match=True, checkout_unchanged=True,
               checks_passed=after.get("passed", 0), checks_total=after.get("total", 0), operations=operations)
    row.update(verdict(case, row))
    return row


BINARY = "1b80c5a41aedaa06b3fc269d2794a705a800a4f0df88d2beb89cdbc09523c590"
CHECKER = "38e0bb6e377bc8793cc606de108155a2bcee6c09dfbadd98ac0b3b12e46ae102"
PEER = "670697332835045ab67e303c1af210b2dbca84f38c5e0f5a068777d0ef30c3b6"


def identity():
    return dict(schema=SCHEMA, model=MODEL, binary=BINARY, checker=CHECKER, peer=PEER,
                driver=lab.sha(HERE), layout=lab.sha(presentation.HERE), benchmark=lab.sha(Path(lab.__file__)),
                fixtures=sha(encode(CASES)), blocks=BLOCKS, order=ORDER, threads=2, memory_mib=MEMORY,
                runtime=VERSION, help_level="auto", batch_tokens=512, operation_first=True, reuse_prefix=True)


def check(row, case, arm):
    require(row["checker"] == CHECKER and not row["host_changes"] and not row["unresolved"], "Unexpected effects")
    lab.audit_result(dict(identity(), schema=lab.CURRENT), row)
    require(verdict(case, row).items() <= row.items(), "Changed independent answer or patch grade")
    usage = row["usage"]
    require(usage["reported_turns"] <= len(row["operations"]) <= usage["local_requests"]
            and all(op["op"] in ("read", "query", "ranges", "handle", "queries", "finish",
                                "change", "run", "discover", "unknown")
                    and type(op["extra"]) is int and 0 <= op["extra"] <= (0 if arm == "control" else 1024)
                    for op in row["operations"]), "Changed treatment or missing observations")
    require(all(x is True for x in (row["checkout_unchanged"], row["historical_match"])),
            "Lost checkout or history proof")


def summary(rows):
    totals = {}
    for name, arm in BLOCKS:
        group = [r for r in rows if r["case"] == name and r["arm"] == arm]
        usage = [r["usage"] for r in group]
        require(len(group) == len(ORDER), "Missing trial")
        calls = sum(u["local_requests"] for u in usage)
        reporting = sum(u["reported_turns"] for u in usage)
        totals[name+"/"+arm] = dict(qualified=sum(lab.exact(r) for r in group), attempts=len(group),
                                   calls=calls, reporting=reporting, wall_us=sum(r["wall_us"] for r in group),
                                   **{key: sum(u[key] or 0 for u in usage) if calls == reporting else None
                                      for key in ("input_tokens", "output_tokens", "cached_input_tokens")})
    return totals


def capture(binary, model, path):
    binary, model = binary.resolve(strict=True), model.resolve(strict=True)
    require(sys.platform == "linux" and lab.sha(binary) == BINARY and lab.sha(model) == MODEL
            and lab.sha(lab.PEER) == PEER, "Different model, executable or inference peer")
    settings = SimpleNamespace(python=Path(sys.executable), gguf=model, memory_mib=MEMORY, fixture=False,
                               threads=2, batch_tokens=512, sha256=MODEL, operation_first=True, reuse_prefix=True)
    config = identity()
    rows, chain = [], hashlib.sha256()
    with path.open("xb") as stream:
        def emit(obj):
            data = encode(obj)
            require(stream.write(data) == len(data), "Short record")
            stream.flush()
            os.fsync(stream.fileno())
            chain.update(data)

        emit(dict(config=config, start_ns=time.time_ns(), kernel=platform.release(), machine=platform.machine(),
                  python=platform.python_version(), affinity=sorted(os.sched_getaffinity(0))))
        for name, arm in BLOCKS:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                env = dict(PATH="", HOME=tmp, TMPDIR=tmp, BOLT_LOCAL_SECRET=secrets.token_hex(32),
                           NO_COLOR="1", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="2")
                with lab.session(settings, root, env, service=("-B", HERE, "--serve", arm)) as ready:
                    proc, profile, launch = ready
                    emit(dict(case=name, arm=arm, startup_us=launch))
                    for i, (task, mode) in enumerate(ORDER):
                        row = trial(binary, root/str(i), env, proc, profile, CASES[name], task, mode)
                        row.update(case=name, arm=arm)
                        emit(row)
                        check(row, CASES[name], arm)
                        print(name, arm, end=" ", flush=True)
                        lab.display(row)
                        rows.append(row)
        require(identity() == config and lab.sha(binary) == BINARY and lab.sha(lab.PEER) == PEER
                and lab.sha(model) == MODEL, "Changed inputs")
        emit(dict(end_ns=time.time_ns(), digest=chain.hexdigest(), summary=summary(rows)))


def audit(path):
    chain, tasks, rows = hashlib.sha256(), set(), []
    with path.open("rb") as f:
        def take(last=False):
            wire = f.readline(65537)
            require(0 < len(wire) <= 65536 and wire.endswith(b"\n"), "Partial or oversized capture")
            row = json.loads(wire)
            require(type(row) is dict and encode(row) == wire, "Invalid record")
            if not last:
                chain.update(wire)
            return row

        header = take()
        require(encode(header["config"]) == encode(identity()) and header["machine"] == "x86_64"
                and header["affinity"], "Different model or experiment")
        for name, arm in BLOCKS:
            block = take()
            require((block["case"], block["arm"]) == (name, arm) and block["startup_us"] > 0,
                    "Wrong peer lifecycle")
            for task, mode in ORDER:
                row = take()
                require((row["case"], row["arm"], row["task"], row["mode"]) == (name, arm, task, mode)
                        and row["id"] not in tasks, "Mismatched or repeated trial")
                tasks.add(row["id"])
                check(row, CASES[name], arm)
                rows.append(row)
        end = take(True)
        require(end["end_ns"] > header["start_ns"] and end["digest"] == chain.hexdigest()
                and encode(end["summary"]) == encode(summary(rows)) and not f.read(1),
                "Missing or changed evidence")
    return rows


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--serve":
        require(sys.argv[2] in ("control", "layout"), "Unknown treatment")
        serve(sys.argv[2])
        raise SystemExit
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--capture", type=Path)
    mode.add_argument("--audit", type=Path)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--gguf", type=Path)
    args = parser.parse_args()
    if args.capture:
        if not args.binary or not args.gguf:
            parser.error("Supply the approved local --binary and --gguf.")
        os.umask(0o077)
        capture(args.binary, args.gguf, args.capture)
    elif args.binary or args.gguf:
        parser.error("Use --audit alone.")
    print(json.dumps(summary(audit(args.audit or args.capture)), indent=2))
