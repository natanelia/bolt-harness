#!/usr/bin/env python3
"""One approved short line via an explicit read, an optional citation or native inspect.

Run from a trusted Bolt source root using Python 3.11+ on Linux.
Adapted from scripts/bench_code_mode.py (sha256 8a7b0deae55c6ba800fe6c866dcd817c46a7da36188fba58ea9107d7ffd44c85).
"""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import random
import re
import itertools
import sys
import signal
import subprocess
import tempfile

sys.path.insert(0, str((Path.cwd() / "scripts").resolve(strict=True)))
from bench_welcome import host_info, record, take
from check_evidence import digest, require
from check_port_safety import image
from compare import distribution, environment, sha, terminal
from search_fixtures import clean_env, describe
from search_sessions import clock, close, encode, response, start_peer, stop, timeout

SCHEMA = "bolt.optional-line/1"
SEED = 37463
ARMS = ("split", "line", "inspect")
QUERY = "function discounted"
GOAL = "Cite the line declaring the discounted function."
ANSWER = "The reference is the function declaration."
FALLBACK = ('if (r.truncated || r.matches !== 1) { return null; } '
            'const h = r.hits[0]; return await tools.read({path:h.path,start:h.line,end:h.line});')
ACTIONS = {
    "split": dict(op="run", name="code", input=f'const r = await tools.search({{query:"{QUERY}"}}); '+FALLBACK),
    "line": dict(op="run", name="code", input=f'const r = await tools.search({{query:"{QUERY}",include_line:true}}); '
                 'if (r.citation) { return r.citation; } '+FALLBACK),
    "inspect": dict(op="inspect", path="", start=0, end=0, query=QUERY, include_line=True),
}
SHAPES = {"narrow": (1, 32), "wide": (56, 192)}
ADDONS = dict(skills=[], code_mode=True)
PHASES = ("open_ns", "tools_ns", "finish_ns", "exit_ns")
FIELDS = {"pair", "arm", "task", "settings", "process_ns", "pss_kib", "controller_us", "client_wait_us", *PHASES}


def schedule(pairs):
    rng = random.Random(SEED)
    choices = list(itertools.permutations(ARMS))
    for arm in rng.choice(choices):
        yield 0, arm
    for n in range(pairs):
        if n % len(choices) == 0:
            rng.shuffle(choices)
        for arm in choices[n % len(choices)]:
            yield n+1, arm


def fixture(shape):
    # Two widths. Keep the independent query and the line content identical.
    modules, count = SHAPES[shape]
    files = {}
    for module in range(modules):
        lines = [f"export const item_{i:03} = {module * 1000 + i};\n" for i in range(count)]
        if module == modules - 1:
            lines.insert(count-4, "export function discounted(total: number, voucher: number) {\n"
                         "  const discount = Math.min(total, Math.max(0, voucher));\n"
                         "  return total - discount;\n"
                         "}\n")
        files[f"shop/module{module:02d}.ts"] = "".join(lines).encode()
    require(sum(map(len, files.values())) < 384*1024, "Source selection too large")
    return files


def lookup(revision, **criteria):
    return digest("bolt.lookup/1", encode([revision, criteria]).rstrip(b"\n"))


def oracle(files):
    """Rebuild the sealed revision, hit offset, span and both evidence keys."""
    nodes, hits, scope = [], [], []
    revisions = {}
    for path, body in sorted(files.items()):
        content = digest("bolt.file/1", body)
        rev = digest("bolt.working/1", path.encode(), b"file", (0o600).to_bytes(4, "big"), content.encode())
        revisions[path] = rev
        nodes.append([dict(present=True, path=path, bytes=len(body), mode=0o600, content=content, revision=rev), False])
        scope.append(dict(path=path, bytes=len(body), editable=False, create=False))
        for hit in re.finditer(QUERY.encode(), body):
            hits.append(dict(path=path, byte=hit.start(), line=body.count(b"\n", 0, hit.start()) + 1,
                             excerpt=body[hit.start():].split(b"\n", 1)[0].decode()))
    require(len(hits) == 1, "Expected one exact hit")
    path, start = hits[0]["path"], hits[0]["line"]
    end = start
    lines = files[path].splitlines(True)
    lo = sum(map(len, lines[:start-1]))
    text = lines[start-1]
    require(text == b"export function discounted(total: number, voucher: number) {\n"
            and hits[0]["byte"] == lo + len("export "), "Unexpected function location")
    base = digest("bolt.project/1", encode(nodes).rstrip(b"\n"))
    ref = {"revision": base, "path": path, "line": start, "from": lo, "to": lo+len(text),
           "content": digest("bolt.span/1", text)}
    read = dict(path=path, start=start, end=end, text=text.decode(), base="r0", span="s1",
                editable=False, new_file=False, more=end < len(lines))
    search = dict(matches=1, truncated=False, scope="selected files only",
                  edit="read only", hits=hits, citation=read)
    keys = [lookup(base, kind="literal", selector=digest("bolt.query/1", QUERY.encode()), matches=1),
            lookup(revisions[path], kind="span", start=start, end=end)]
    return dict(scope=scope, base=base, reference=ref, search=search, read=read, keys=keys)


def wire(messages):
    sent = sum(len(req) for req, _, _ in messages)
    received = sum(len(obs)+len(prompt) for _, obs, prompt in messages)
    stream = b"".join(part for message in messages for part in message)
    return dict(request_bytes=sent, reply_bytes=received, wire_bytes=sent+received,
                transcript=hashlib.sha256(stream).hexdigest())


def expected(arm, task, proof):
    """Reconstruct each client's tool requests and the precise JSONL replies."""
    read = proof["read"]
    value = proof["search"] if arm == "inspect" else dict(
        tool="code", advisory=True, calls=(2 if arm == "split" else 1), value=read)
    actions = [(ACTIONS[arm], value)]

    def event(**body):
        return (json.dumps(dict(schema="bolt.event/1", base="r0", task=task, **body),
                           separators=(",", ":"), sort_keys=True) + "\n").encode()

    messages = []
    for n, (request, value) in enumerate(actions, 1):
        observed = event(seq=2*n+1, event="observation", op=request["op"], result=value)
        prompt = event(seq=2*n+2, event="decision_required", revision=proof["base"],
                       allowed=["inspect", "discover", "run", "finish"], turn=n+1,
                       decisions_left=12-n, edits_left=4)
        messages.append((encode(request), observed, prompt))
    return dict(**wire(messages), decisions=len(actions)+1, lookups=proof["keys"],
                references=[proof["reference"]])


def interact(cmd, project, env, arm):
    messages = []

    def issue(request):
        data = encode(request)
        peer.stdin.write(data)
        peer.stdin.flush()
        return data

    def tool(request):
        sent = issue(request)
        observed = peer.stdout.readline(65536)
        value = json.loads(observed)
        require(value["event"] == "observation", "Missing tool observation")
        prompt = peer.stdout.readline(65536)
        require(json.loads(prompt)["event"] == "decision_required", "Missing next prompt")
        messages.append((sent, observed, prompt))
        return value["result"]

    begin = clock()
    peer = start_peer(cmd, project, env)
    try:
        plan, initial = response(peer)
        opened = clock()
        result = tool(ACTIONS[arm])
        read = result["citation" if arm == "inspect" else "value"]
        ready = clock()
        issue(dict(op="finish", answer=ANSWER, refs=[read["span"]]))
        end, = response(peer)
        delivered = clock()
        close(peer)
        exited = clock()
    finally:
        stop(peer)
    times = dict(open_ns=opened-begin, tools_ns=ready-opened, finish_ns=delivered-ready,
                 exit_ns=exited-delivered, process_ns=exited-begin)
    return plan, initial, end, times, messages


def trial(binary, project, home, arm, proof):
    env = clean_env(home)
    cli = [binary, "--state", home / "state", "--json"]
    cmd = [*cli, "ask", GOAL, "--provider", "session", "--code-mode", "--context", "shop"]
    plan, prompt, end, times, messages = interact(cmd, project, env, arm)
    r = end["receipt"]
    task, base = r["task"], proof["base"]
    for event, seq, tag in ((plan, 1, "plan"), (prompt, 2, "decision_required"),
                            (end, 3 + 2*len(messages), "terminal")):
        require((event["schema"], event["task"], event["seq"], event["event"]) ==
                ("bolt.event/1", task, seq, tag), "Broken session sequence")
    require(plan["selection"] == r["scope"] == proof["scope"] and plan["base"] == r["base"] == base
            and prompt["revision"] == base and prompt["turn"] == 1 and "code" in prompt["addons"]
            and plan["addons"] == r["addons"] == ADDONS and plan["checker"] == r["checker"]
            and plan["limits"] == r["limits"] and r["limits"]["paid_api_limit_microusd"] == 0
            and plan["inventory"] == r["inventory"] and r["inventory"]["omitted"] == 0
            and r["inventory"]["directories"] == [["shop", False]] and not plan["host_apply"],
            "Different scope, rights, revision or check settings")
    usage = r["usage"]
    require(end["exit"] == r["exit"] == 0 and end["status"] == r["status"] == "answered"
            and r["schema"] == "bolt.receipt/1" and r["answer"] == ANSWER and r["provider"] == "session"
            and r["contract"] is None and r["candidate"] is None and not r["host_changes"]
            and not r["unresolved_effects"] and r["obligations"]["current"] == 2
            and r["obligations"]["stale"] == 0 and r["critical_path"]["model_request_us"] == 0
            and all(usage[k] == 0 for k in ("invalid_actions", "checks", "edits", "repeated_reads",
                "api_key_calls", "codex_invocations", "chatgpt_requests", "guest_attempts")),
            "Unexpected effect, execution or incomplete response")

    # Re-open the durable receipt after the measured session. Both arms must
    # have recorded the same literal count and exact span on the sealed base.
    saved = subprocess.run([*cli, "explain", task], cwd=project, env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, check=True, timeout=10)
    events = terminal(saved.stdout, task)
    require(events[-1]["receipt"] == r and not saved.stderr, "Changed saved receipt")
    lookups = [e["data"] for e in events if e.get("operation") == "obligation"
               and e["data"]["id"].startswith("lookup.")]
    require(len(lookups) == 2 and all(v["state"] == "supported" and v["observed_on"] == base
            and len(v["evidence_refs"]) == 1 for v in lookups), "Incomplete lookup evidence")
    result = dict(**wire(messages), decisions=usage["decisions"], references=r["references"],
                  lookups=[v["evidence_refs"][0] for v in lookups])
    require(result == expected(arm, task, proof), "Wrong transcript, evidence or references")
    # Bind all non-unique launch inputs, including the first tool catalog.
    settings = [{k: v for k, v in e.items() if k != "task"} for e in (plan, prompt)]
    return dict(arm=arm, task=task, **times, **result, settings=hashlib.sha256(encode(settings)).hexdigest(),
                client_wait_us=r["critical_path"]["client_wait_us"],
                controller_us=r["critical_path"]["controller_us"],
                pss_kib=r["memory"]["controller_pss_peak_sample_kib"])


def measure(binary, pairs, shape, root, output):
    files = fixture(shape)
    proof = oracle(files)
    project = root / "project"
    (project / "shop").mkdir(parents=True)
    for name, body in files.items():
        path = project / name
        path.write_bytes(body)
        path.chmod(0o600)
    before = image(project)
    executable = describe(binary, clean_env(root))
    with output.open("xb") as sink:
        record(sink, dict(schema=SCHEMA, pairs=pairs, shape=shape, seed=SEED, binary=executable, python=platform.python_version(),
                          script=sha(Path(__file__)), host=host_info(), before=environment(),
                          scope=proof["scope"], base=proof["base"]))
        for pair, arm in schedule(pairs):
            with tempfile.TemporaryDirectory(dir=root) as folder:
                signal.alarm(20)
                try:
                    row = trial(binary, project, Path(folder), arm, proof)
                finally:
                    signal.alarm(0)
            require(image(project) == before, "Changed source selection")
            record(sink, dict(pair=pair, **row))
        require(sha(binary) == executable["sha256"], "Binary changed during trial")
        record(sink, dict(after=environment(), binary=executable, base=proof["base"]))


def audit(path):
    samples = {arm: [] for arm in ARMS}
    tasks = set()
    settings = None
    with path.open("rb") as source:
        h = take(source)
        proof = oracle(fixture(h["shape"]))
        require(sha(Path(__file__)) == h["script"], "Different driver")
        pairs = h["pairs"]
        require(set(h) == {"schema", "shape", "seed", "pairs", "binary", "python", "script", "host", "before", "scope", "base"}
                and h["schema"] == SCHEMA and h["seed"] == SEED and type(pairs) is int and 1 <= pairs <= 500
                and h["base"] == proof["base"] and h["scope"] == proof["scope"]
                and re.fullmatch("[0-9a-f]{64}", h["binary"]["sha256"])
                and h["binary"]["version"].startswith("bh ") and re.fullmatch("[0-9a-f]{64}", h["script"])
                and h["host"]["platform"][0] == "Linux" and type(h["before"]["time_ns"]) is int,
                "Wrong measurement method, binary or fixture")
        for pair, arm in schedule(pairs):
            row = take(source)
            task = row["task"]
            require(type(row["pair"]) is int and (row["pair"], row["arm"]) == (pair, arm)
                    and re.fullmatch("[0-9a-f]{32}", task) and task not in tasks, "Wrong trial or reused task")
            tasks.add(task)
            if settings is None:
                settings = row["settings"]
            require(re.fullmatch("[0-9a-f]{64}", settings) and settings == row["settings"],
                    "Changed plan or first prompt")
            require(all(type(row[k]) is int and row[k] > 0 for k in (*PHASES, "process_ns"))
                    and sum(row[k] for k in PHASES) == row["process_ns"]
                    and all(type(row[k]) is int and row[k] >= 0 for k in ("client_wait_us", "controller_us"))
                    and (row["client_wait_us"] + row["controller_us"]) * 1000 <= row["process_ns"]
                    and (row["pss_kib"] is None or type(row["pss_kib"]) is int and row["pss_kib"] > 0),
                    "Invalid timing or controller sample")
            check = expected(arm, task, proof)
            require(set(row) == FIELDS | check.keys() and all(row[k] == v and type(row[k]) is type(v)
                    for k, v in check.items()), "Transcript or receipt differs from oracle")
            if pair:
                samples[arm].append(row)
        end = take(source)
        require(set(end) == {"after", "binary", "base"} and end["binary"] == h["binary"] and end["base"] == h["base"]
                and type(end["after"]["time_ns"]) is int and not source.read(1), "Bad or incomplete trailer")
    return samples


def report(samples):
    for arm, rows in samples.items():
        print(arm, {k: rows[0][k] for k in ("decisions", "request_bytes", "reply_bytes", "wire_bytes")})
        for key in ("tools_ns", "process_ns", "pss_kib"):
            print(" ", key, distribution(r[key] for r in rows))
    for baseline in ("split", "inspect"):
        for key in ("tools_ns", "process_ns"):
            savings = [a[key]-b[key] for a, b in zip(samples[baseline], samples["line"], strict=True)]
            print(f"Paired {baseline} minus line {key}", distribution(savings),
                  "lower on", sum(d>0 for d in savings), "of", len(savings))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?")
    parser.add_argument("--pairs", type=int, help="Measured triples, default 120, plus one warmup triple")
    parser.add_argument("--shape", choices=SHAPES, help="Measure one width, default wide")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--audit", type=Path)
    args = parser.parse_args()
    if args.audit:
        if args.binary or args.pairs is not None or args.shape:
            parser.error("--audit only needs a sample file")
    else:
        n = args.pairs if args.pairs is not None else 120
        if not args.binary or not 1 <= n <= 500:
            parser.error("Supply a binary and 1–500 triples")
        signal.signal(signal.SIGALRM, timeout)
        with tempfile.TemporaryDirectory(prefix="bolt-code-mode-") as name:
            measure(args.binary.resolve(strict=True), n, args.shape or "wide", Path(name).resolve(), args.out)
    report(audit(args.audit or args.out))


if __name__ == "__main__":
    main()
