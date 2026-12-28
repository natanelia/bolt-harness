#!/usr/bin/env python3
"""Compare scalar and grouped Code Mode searches in fresh attached Bolt sessions.

Run from the trusted repository root. Linux and Python 3.11+. A scripted client
only reads synthetic Python text. Audit mode does not launch Bolt.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import re
import signal
import subprocess
import sys
import tempfile

SCRIPTS = (Path.cwd() / "scripts").resolve(strict=True)
sys.path.insert(0, str(SCRIPTS))
from bench_welcome import host_info, record
from check_evidence import digest, require
from check_port_safety import image
from compare import distribution, environment, sha, terminal
from search_fixtures import clean_env, describe
from search_sessions import clock, close, encode, start_peer, stop, timeout

SCHEMA = "bolt.grouped-code/1"
SEED = 590710
ARMS = ("scalar", "grouped")
SHAPES = {"narrow": (1, 32), "wide": (56, 192)}
TERMS = ("def invoice_total", "def delivery_fee", "VOUCHER_CAP", "shipping_exempt")
GOAL = "Find both price functions, count VOUCHER_CAP and shipping_exempt, and cite the total."
ANSWER = "Both functions occur once. VOUCHER_CAP occurs twice and shipping_exempt is absent in this selection."
ADDONS = dict(skills=[], code_mode=True)
PHASES = ("open_ns", "tools_ns", "finish_ns", "exit_ns")
FIELDS = {*PHASES, "process_ns", "controller_us", "client_wait_us", "pss_kib", "task",
          "settings", "pair", "arm", "open_bytes", "terminal_bytes", "session_bytes"}
SHA = re.compile("[0-9a-f]{64}")


def drivers():
    files = ["bench_welcome", "check_evidence", "check_port_safety", "compare", "search_fixtures", "search_sessions"]
    return dict(driver=sha(Path(__file__)), helpers={name: sha(SCRIPTS/(name+".py")) for name in files})


def schedule(pairs):
    """Randomize first arm with equal counts in each complete block of two pairs."""
    rng = random.Random(SEED)
    for pair in range(pairs+1):
        if pair == 0 or pair % 2:
            reverse = rng.choice((False, True))
        else:
            reverse = not reverse
        for arm in ARMS[::-1] if reverse else ARMS:
            yield pair, arm


def action(arm):
    require(arm in ARMS, "Unknown arm")
    if arm == "scalar":
        expr = "[" + ",".join(f"await tools.search({{query:'{t}'}})" for t in TERMS) + "]"
    else:
        expr = "(await tools.search({queries:[" + ",".join(f"'{t}'" for t in TERMS) + "]})).results"
    # Both replies include the same complete search fields and exact span.
    fields = ["matches", "truncated", "hits", "scope", "edit"]
    result = ",".join(k + ":[" + ",".join(f"r[{i}].{k}" for i in range(len(TERMS))) + "]" for k in fields)
    code = ("const r=" + expr + ";const h=r[0].hits[0];"
            "const line=await tools.read({path:h.path,start:h.line,end:h.line});"
            "return {line:line," + result + "};")
    return encode(dict(op="run", name="code", input=code))


REQUEST = {arm: action(arm) for arm in ARMS}
FINISH = encode(dict(op="finish", answer=ANSWER, refs=["s1"]))


def fixture(shape):
    count, rows = SHAPES[shape]
    files = {}
    for i in range(count):
        lines = [f"item_{j:03} = {i*1000+j}\n" for j in range(rows)]
        if i == 0:
            lines[4:6] = ["def delivery_fee(total):\n", "    return 199\n"]
        if i == count-1:
            lines[-6] = "VOUCHER_CAP = 2500\n"
            lines[-5:-2] = ["def invoice_total(total, voucher):\n",
                            "    reduction = min(voucher, VOUCHER_CAP)\n", "    return total - reduction\n"]
        files[f"shop/module{i:02}.py"] = "".join(lines).encode()
    require(sum(map(len, files.values())) < 384*1024, "Oversized fixture")
    return files


def lookup(revision, **criteria):
    return digest("bolt.lookup/1", encode([revision, criteria]).rstrip(b"\n"))


def oracle(files):
    scope, nodes, revisions = [], [], {}
    hits = [[] for _ in TERMS]
    for name, body in sorted(files.items()):
        content = digest("bolt.file/1", body)
        rev = digest("bolt.working/1", name.encode(), b"file", (0o600).to_bytes(4, "big"), content.encode())
        nodes.append([dict(present=True, path=name, bytes=len(body), mode=0o600, content=content, revision=rev), False])
        scope.append(dict(path=name, bytes=len(body), editable=False, create=False))
        revisions[name] = rev
        for term, matches in zip(TERMS, hits, strict=True):
            for found in re.finditer(re.escape(term.encode()), body):
                off = found.start()
                matches.append(dict(path=name, line=body.count(b"\n", 0, off)+1, byte=off,
                                    excerpt=body[off:].split(b"\n", 1)[0].decode()[:96]))
    counts = list(map(len, hits))
    require(counts == [1, 1, 2, 0], "Changed fixture hits")
    root = digest("bolt.project/1", encode(nodes).rstrip(b"\n"))
    hit, = hits[0]
    name, line, start = (hit[k] for k in ("path", "line", "byte"))
    lines = files[name].splitlines(True)
    raw = lines[line-1]
    require(raw == b"def invoice_total(total, voucher):\n" and start == sum(map(len, lines[:line-1])),
            "Changed citation")
    ref = {"revision": root, "path": name, "line": line, "from": start, "to": start+len(raw),
           "content": digest("bolt.span/1", raw)}
    read = dict(base="r0", span="s1", path=name, start=line, end=line, more=line < len(lines),
                text=raw.decode(), editable=False, new_file=False)
    value = dict(matches=counts, truncated=[False]*len(TERMS), hits=hits, line=read,
                 scope=["selected files only"]*len(TERMS), edit=["inspect the exact lines to obtain a span"]*len(TERMS))
    keys = [lookup(root, kind="literal", selector=digest("bolt.query/1", t.encode()), matches=n)
            for t, n in zip(TERMS, counts, strict=True)]
    keys.append(lookup(revisions[name], kind="span", start=line, end=line))
    return dict(base=root, scope=scope, reference=ref, keys=keys, value=value)


def outcome(reply):
    return dict(status=reply["status"], exit=reply["exit"], reference_count=len(reply["references"]),
                obligations=reply["obligations"]["current"], stale=reply["obligations"]["stale"],
                effects=bool(reply["host_changes"] or reply["unresolved_effects"]),
                coverage=reply["usage"]["token_coverage"]["source"])


def expected(arm, task, proof):
    def event(**body):
        return (json.dumps(dict(schema="bolt.event/1", task=task, base="r0", **body),
                           sort_keys=True, separators=(",", ":")) + "\n").encode()
    calls = len(TERMS)+1
    reply = event(seq=3, event="observation", op="run",
                  result=dict(tool="code", advisory=True, calls=calls, value=proof["value"]))
    again = event(seq=4, event="decision_required", turn=2, revision=proof["base"],
                  allowed=["inspect", "discover", "run", "finish"], decisions_left=11, edits_left=4)
    wire = REQUEST[arm]+reply+again
    return dict(request_bytes=len(REQUEST[arm]), reply_bytes=len(reply)+len(again), wire_bytes=len(wire),
                transcript=hashlib.sha256(wire).hexdigest(), calls=calls, decisions=2,
                lookups=proof["keys"], references=[proof["reference"]],
                outcome=dict(status="answered", exit=0, reference_count=1, obligations=calls, stale=0,
                             effects=False, coverage="client unobserved"))


def interact(command, project, env, arm):
    def send(data):
        peer.stdin.write(data)
        peer.stdin.flush()

    def frame(event):
        raw = peer.stdout.readline(512*1024)
        require(raw.endswith(b"\n") and json.loads(raw)["event"] == event, "Missing or truncated " + event)
        return raw

    begin = clock()
    peer = start_peer(command, project, env)
    try:
        opening = frame("plan")+frame("decision_required")
        opened = clock()
        send(REQUEST[arm])
        reply = frame("observation")+frame("decision_required")
        ready = clock()
        send(FINISH)
        end = frame("terminal")
        delivered = clock()
        close(peer)
        exited = clock()
    finally:
        stop(peer)
    times = dict(open_ns=opened-begin, tools_ns=ready-opened, finish_ns=delivered-ready,
                 exit_ns=exited-delivered, process_ns=exited-begin)
    return opening, reply, end, times


def trial(binary, project, home, arm, proof):
    env = clean_env(home)
    cli = [binary, "--bare", "--state", home/"state", "--json"]
    command = [*cli, "ask", GOAL, "--provider", "session", "--code-mode", "--context", "shop"]
    opening, reply, end, times = interact(command, project, env, arm)
    plan, prompt, obs, again, event = terminal(opening+reply+end)
    receipt = event["receipt"]
    task, base = receipt["task"], proof["base"]
    require(plan["task"] == task and plan["selection"] == receipt["scope"] == proof["scope"]
            and plan["base"] == prompt["revision"] == receipt["base"] == base
            and plan["intent"] == "ask" and prompt["turn"] == 1 and "code" in prompt["addons"]
            and plan["addons"] == receipt["addons"] == ADDONS and plan["checker"] == receipt["checker"]
            and plan["limits"] == receipt["limits"] and receipt["limits"]["paid_api_limit_microusd"] == 0
            and plan["inventory"] == receipt["inventory"] and receipt["inventory"]["omitted"] == 0
            and receipt["inventory"]["directories"] == [["shop", False]] and not plan["host_apply"],
            "Changed plan, approval or selection")
    usage, path = receipt["usage"], receipt["critical_path"]
    require(event["exit"] == receipt["exit"] == 0 and receipt["status"] == event["status"] == "answered"
            and receipt["schema"] == "bolt.receipt/1" and receipt["provider"] == "session"
            and receipt["answer"] == ANSWER and receipt["candidate"] is None and receipt["contract"] is None
            and not receipt["host_changes"] and not receipt["unresolved_effects"]
            and receipt["obligations"]["current"] == len(proof["keys"]) and not receipt["obligations"]["stale"]
            and path["model_request_us"] == 0 and usage.get("mcp_requests", 0) == usage.get("local_requests", 0) == 0
            and all(usage[k] == 0 for k in ("invalid_actions", "checks", "edits", "repeated_reads", "api_key_calls",
                                             "codex_invocations", "chatgpt_requests", "guest_attempts", "reported_turns"))
            and usage["input_tokens"] is None and usage["output_tokens"] is None
            and usage["token_coverage"]["source"] == "client unobserved",
            "Unexpected task outcome, model use or external effect")
    # Outside the measured interval, independently read the stored receipt.
    check = subprocess.run([*cli, "explain", task], env=env, cwd=project, timeout=8,
                           stdin=subprocess.DEVNULL, capture_output=True, check=True)
    events = terminal(check.stdout, task)
    require(not check.stderr and events[-1]["receipt"] == receipt, "Receipt replay mismatch")
    facts = [v["data"] for v in events if v.get("operation") == "obligation"
             and v["data"]["id"].startswith("lookup.")]
    require(all(v["state"] == "supported" and v["observed_on"] == base and len(v["evidence_refs"]) == 1
                for v in facts), "Missing lookup evidence")
    wire = REQUEST[arm] + reply
    result = dict(request_bytes=len(REQUEST[arm]), reply_bytes=len(reply), wire_bytes=len(wire),
                  transcript=hashlib.sha256(wire).hexdigest(), calls=obs["result"]["calls"], decisions=usage["decisions"],
                  lookups=[v["evidence_refs"][0] for v in facts], references=receipt["references"], outcome=outcome(receipt))
    require(result == expected(arm, task, proof), "Different requests, results, citation, evidence or call budget")
    settings = [{k: v for k, v in msg.items() if k != "task"} for msg in (plan, prompt)]
    return dict(arm=arm, task=task, **times, **result, settings=hashlib.sha256(encode(settings)).hexdigest(),
                open_bytes=len(opening), terminal_bytes=len(end),
                session_bytes=len(opening)+len(wire)+len(FINISH)+len(end),
                pss_kib=receipt["memory"]["controller_pss_peak_sample_kib"],
                controller_us=path["controller_us"], client_wait_us=path["client_wait_us"])


def measure(binary, pairs, shape, root, output):
    require("BOLT_MANAGED_POLICY" not in os.environ, "Use a clean synthetic fixture host")
    files = fixture(shape)
    proof = oracle(files)
    project = root/"project"
    (project/"shop").mkdir(parents=True)
    for name, data in files.items():
        file = project/name
        file.write_bytes(data)
        file.chmod(0o600)
    initial = image(project)
    exe = describe(binary, clean_env(root))
    header = dict(schema=SCHEMA, seed=SEED, shape=shape, pairs=pairs, binary=exe, python=platform.python_version(),
                  script=drivers(), host=host_info(), affinity=sorted(os.sched_getaffinity(0)), before=environment(),
                  base=proof["base"], scope=proof["scope"])
    with output.open("xb") as sink:
        record(sink, header)
        for pair, arm in schedule(pairs):
            try:
                with tempfile.TemporaryDirectory(dir=root) as tmp:
                    signal.alarm(20)
                    try:
                        row = trial(binary, project, Path(tmp), arm, proof)
                    finally:
                        signal.alarm(0)
                require(image(project) == initial, "Source changed")
            except Exception as exc:
                record(sink, dict(pair=pair, arm=arm, failure=type(exc).__name__))
                raise
            record(sink, dict(pair=pair, **row))
        require(exe["sha256"] == sha(binary), "Binary changed during trial")
        record(sink, dict(after=environment(), binary=exe, base=proof["base"]))


def take(source):
    raw = source.readline(65536)
    require(raw.endswith(b"\n"), "Missing, truncated or oversized record")
    row = json.loads(raw)
    canonical = (json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False)+"\n").encode()
    require(isinstance(row, dict) and raw == canonical, "Noncanonical record")
    return row


def audit(path, binary_sha=None, *, historical=False):
    identities = drivers()
    if historical:
        from recorded_drivers import historical_recorder
        identities["driver"] = historical_recorder(Path(__file__))
        identities["helpers"]["bench_welcome"] = historical_recorder(SCRIPTS / "bench_welcome.py")
    samples = {arm: [] for arm in ARMS}
    seen, settings, first = set(), None, []
    with path.open("rb") as stream:
        h = take(stream)
        shape, pairs, binary = h["shape"], h["pairs"], h["binary"]
        proof = oracle(fixture(shape))
        require(set(h) == {"schema", "seed", "shape", "pairs", "binary", "python", "script",
                           "host", "affinity", "before", "base", "scope"}
                and h["schema"] == SCHEMA and h["seed"] == SEED and type(pairs) is int and 1 <= pairs <= 500
                and h["script"] == identities and h["base"] == proof["base"] and h["scope"] == proof["scope"]
                and set(binary) == {"version", "sha256"} and SHA.fullmatch(binary["sha256"])
                and (binary_sha is None or binary_sha == binary["sha256"]) and binary["version"].startswith("bh ")
                and h["host"]["platform"][0] == "Linux" and type(h["before"]["time_ns"]) is int
                and h["affinity"] and all(type(i) is int and i >= 0 for i in h["affinity"]),
                "Changed experiment inputs, binary or fixture")
        for index, (pair, arm) in enumerate(schedule(pairs)):
            row = take(stream)
            require("failure" not in row, f"Capture stopped at pair {pair}, {arm}")
            task = row["task"]
            require(type(row["pair"]) is int and (row["pair"], row["arm"]) == (pair, arm)
                    and re.fullmatch("[0-9a-f]{32}", task) and task not in seen,
                    "Unexpected trial order or duplicate task")
            seen.add(task)
            fixed = (row["settings"], row["open_bytes"])
            if settings is None:
                settings = fixed
            require(fixed == settings and SHA.fullmatch(fixed[0]), "Different plan or first prompt")
            require(all(type(row[k]) is int and row[k] > 0 for k in (*PHASES, "process_ns", "open_bytes",
                                                                       "session_bytes", "terminal_bytes", "pss_kib"))
                    and row["process_ns"] == sum(row[k] for k in PHASES)
                    and all(type(row[k]) is int and row[k] >= 0 for k in ("client_wait_us", "controller_us"))
                    and (row["controller_us"]+row["client_wait_us"])*1000 <= row["process_ns"]
                    and row["session_bytes"] == row["open_bytes"] + row["wire_bytes"] + len(FINISH) + row["terminal_bytes"],
                    "Broken timing, PSS sample or byte accounting")
            expected_row = expected(arm, task, proof)
            require(set(row) == FIELDS | expected_row.keys()
                    and json.dumps({k: row[k] for k in expected_row}, sort_keys=True) == json.dumps(expected_row, sort_keys=True),
                    "Wrong result, citation, calls or evidence")
            if pair:
                if not index % 2:
                    first.append(arm)
                samples[arm].append(row)
        end = take(stream)
        require(set(end) == {"after", "binary", "base"} and end["base"] == proof["base"]
                and end["binary"] == binary and type(end["after"]["time_ns"]) is int and not stream.read(1),
                "Missing trailer or trailing data")
    return h, first, samples


def report(path, binary_sha=None, *, historical=False):
    header, order, samples = audit(path, binary_sha, historical=historical)
    arms = {}
    for arm, rows in samples.items():
        static = {k: rows[0][k] for k in ("outcome", "calls", "decisions", "open_bytes", "request_bytes", "reply_bytes", "wire_bytes")}
        metrics = (*PHASES, "process_ns", "pss_kib", "terminal_bytes", "session_bytes", "controller_us", "client_wait_us")
        arms[arm] = dict(**static, **{k: distribution(r[k] for r in rows) for k in metrics})
    paired = {}
    for key in ("tools_ns", "process_ns", "pss_kib", "session_bytes"):
        values = [(a[key], b[key]) for a, b in zip(samples["scalar"], samples["grouped"], strict=True)]
        paired[key] = dict(scalar_minus_grouped=distribution(x-y for x, y in values),
                           grouped_over_scalar=distribution(y/x for x, y in values),
                           grouped_lower=sum(y < x for x, y in values),
                           by_first={arm: distribution(y/x for first, (x, y) in zip(order, values, strict=True)
                                                       if first == arm) for arm in ARMS})
    return dict(schema=SCHEMA, shape=header["shape"], binary=header["binary"], raw_sha256=sha(path),
                pairs=header["pairs"], excluded_warmup_pairs=1, files=len(header["scope"]),
                source_bytes=sum(s["bytes"] for s in header["scope"]), host=header["host"],
                affinity=header["affinity"], arms=arms, paired=paired)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path)
    parser.add_argument("--pairs", type=int, help="Measured pairs excluding warm-up, default 100")
    parser.add_argument("--shape", choices=SHAPES)
    parser.add_argument("--sha256", help="Require this trusted binary digest for capture or replay")
    parser.add_argument("--historical", action="store_true", help="Check the original alpha.9 recorder")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--audit", type=Path)
    args = parser.parse_args()
    if args.historical and not args.audit:
        parser.error("--historical is only for replay")
    if args.audit:
        if args.binary or args.pairs is not None or args.shape:
            parser.error("--audit uses only the captured file and optional --sha256")
    else:
        n = args.pairs if args.pairs is not None else 100
        if not args.binary or not args.shape or not 1 <= n <= 500:
            parser.error("Supply a binary, --shape and 1–500 measured pairs")
        binary = args.binary.resolve(strict=True)
        if args.sha256 and sha(binary) != args.sha256:
            parser.error("Binary digest differs from --sha256")
        signal.signal(signal.SIGALRM, timeout)
        with tempfile.TemporaryDirectory(prefix="bolt-grouped-query-") as name:
            measure(binary, n, args.shape, Path(name).resolve(), args.out)
    print(json.dumps(report(args.audit or args.out, args.sha256, historical=args.historical), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
