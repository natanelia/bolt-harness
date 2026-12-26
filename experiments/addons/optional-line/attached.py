#!/usr/bin/env python3
"""Check an opt-in Code Mode citation on fixed synthetic inputs. No timing."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path("scripts").resolve(strict=True)))
from check_evidence import digest, require
from check_port_safety import image
from compare import sha, terminal
from search_fixtures import clean_env
from search_sessions import encode, response, start_peer, stop, timeout

CONTROL_SHA = "eb2bff69ca12b7b322b856a5b79fbb452b21818fe56eacddc57bcea865c3a82b"
TRIAL_SHA = "b826de93d9176a540c98b6f314c7a096adab94b48705e42f5af53c1d2106e3f8"
PATH = "shop/prices.ts"
GOAL = "Cite the requested marker lines in the selected source."
ANSWER = "The references identify the requested lines."
TERMS = [f"marker_{i}" for i in range(8)] + ["aba", "long_marker"]
LINES = [f"const {s} = 0;".encode().ljust(1022, b" ") + b"\r\n" for s in TERMS[:8]]
LINES += [b"// ababa\n", b"// long_marker".ljust(1025, b" ")]
BODY = b"".join(LINES)


def request(seq):
    if len(seq) == 1:
        name, arg = "extension", dict(name="source.definition", input=dict(query=TERMS[seq[0]]))
        program = encode(arg).decode().strip()
    else:
        name = "code"
        calls = [f'const h{i}=await tools.search({{query:"{TERMS[n]}",include_line:true}});'
                 for i, n in enumerate(seq)]
        program = "".join(calls) + "return [" + ",".join(f"h{i}.citation" for i in range(len(seq))) + "];"
    return dict(op="run", name=name, input=program)


def oracle(seq):
    digest_file = digest("bolt.file/1", BODY)
    file_rev = digest("bolt.working/1", PATH.encode(), b"file", (0o600).to_bytes(4, "big"), digest_file.encode())
    node = dict(present=True, path=PATH, bytes=len(BODY), mode=0o600, content=digest_file, revision=file_rev)
    base = digest("bolt.project/1", encode([[node, False]]).rstrip(b"\n"))
    def lookup(rev, props):
        return digest("bolt.lookup/1", encode([rev, props]).rstrip(b"\n"))
    views, refs, evidence = {}, [], []
    for n in seq:
        if n in views:
            continue
        term, line = TERMS[n].encode(), LINES[n]
        require(BODY.count(term) == 1 and term in line, "Incorrect marker fixture")
        begin = sum(map(len, LINES[:n]))
        views[n] = dict(path=PATH, start=n+1, end=n+1, text=line.decode(), base="r0",
                        span=f"s{len(views)+1}", editable=False, new_file=False, more=n+1 < len(LINES))
        refs.append(dict(path=PATH, revision=base, line=n+1, content=digest("bolt.span/1", line),
                         **{"from": begin, "to": begin + len(line)}))
        evidence += [lookup(base, dict(kind="literal", selector=digest("bolt.query/1", term), matches=1)),
                     lookup(file_rev, dict(kind="span", start=n+1, end=n+1))]
    return base, [views[n] for n in seq], refs, evidence


def cases():
    for name, raw in (("split", CONTROL_SHA), ("line", TRIAL_SHA)):
        for change in ("none", "source", "pack"):
            yield name, raw, [0], change, (1 if name == "line" else 2)
        yield name, raw, [8], "none", 2
        yield name, raw, [9], "none", 2
    for seq in (list(range(8)), [0]*8):
        yield "code", None, seq, "none", 8


def check(binary, packs, root, name, raw, seq, change, calls):
    action = request(seq)
    code = name == "code"
    base, spans, refs, keys = oracle(seq)
    project, home, pack = root/"project", root/"home", root/"trusted.json"
    home.mkdir()
    file = project/PATH
    file.parent.mkdir(parents=True)
    file.write_bytes(BODY)
    file.chmod(0o600)
    if code:
        args, plan = ["--code-mode"], dict(code_mode=True, skills=[])
    else:
        data = packs[raw]
        pack.write_bytes(data)
        args = ["--extension", pack]
        pin = dict(name="source", bytes=len(data), id=digest("bolt.extension/1", data))
        plan = dict(extensions=[pin], skills=[])
    env = clean_env(home)
    cli = [binary, "--bare", "--state", home/"state", "--json"]
    initial = image(project)
    child = start_peer([*cli, "ask", GOAL, "--provider", "session", "--context", "shop", *args], project, env)
    try:
        opening, prompt = response(child)
        require(opening["event"] == "plan" and opening["addons"] == plan and opening["base"] == base
                and prompt["turn"] == 1 and prompt["revision"] == base and "run" in prompt["allowed"],
                "Selection or first prompt changed")
        child.stdin.write(encode(action))
        child.stdin.flush()
        observed, next_turn = response(child)
        expected = dict(tool=action["name"], advisory=True, calls=calls, value=spans if code else spans[0])
        require(observed["event"] == "observation" and observed["op"] == "run"
                and observed["result"] == expected and next_turn["turn"] == 2
                and next_turn["revision"] == base, "Wrong source, handle, call count or second prompt")
        require(image(project) == initial and (code or pack.read_bytes() == packs[raw]), "Changed before finish")
        if change == "source":
            file.write_bytes(BODY.replace(b"marker_0", b"marker_N"))
        elif change == "pack":
            pack.write_bytes(packs[raw] + b"\n")
        before_finish = image(project)
        handles = list(dict.fromkeys(v["span"] for v in spans))
        child.stdin.write(encode(dict(op="finish", answer=ANSWER, refs=handles)))
        child.stdin.close()
        end, = response(child)
        events = (opening, prompt, observed, next_turn, end)
        terminal(b"".join(encode(e) for e in events))
        status, rc = {"none": ("answered", 0), "source": ("stale", 5), "pack": ("blocked", 2)}[change]
        require(child.stdout.read(1) == b"" and child.wait() == rc, "Unexpected CLI exit")
    finally:
        stop(child)
    r = end["receipt"]
    require(end["status"] == r["status"] == status and end["exit"] == r["exit"] == rc
            and r["base"] == base and r["addons"] == plan and r["provider"] == "session"
            and r["contract"] is None and r["candidate"] is None and not r["host_changes"]
            and not r["unresolved_effects"] and r["usage"]["decisions"] == 2
            and r["usage"].get("mcp_requests", 0) == r["usage"].get("local_requests", 0) == 0
            and all(r["usage"][k] == 0 for k in ("invalid_actions", "checks", "edits", "api_key_calls",
                "codex_invocations", "chatgpt_requests", "guest_attempts", "reported_turns"))
            and r["usage"]["input_tokens"] is None and r["usage"]["output_tokens"] is None
            and r["usage"]["token_coverage"]["source"] == "client unobserved",
            "Wrong receipt or unexpected effect")
    require(r["answer"] == (ANSWER if not rc else "") and r["references"] == (refs if not rc else []),
            "Stale answer or different source reference")
    if not rc:
        saved = subprocess.run([*cli, "explain", r["task"]], cwd=project, env=env, stdin=subprocess.DEVNULL,
                               capture_output=True, check=True, timeout=8)
        events = terminal(saved.stdout, r["task"])
        require(events[-1]["receipt"] == r and not saved.stderr, "Saved receipt changed")
        lookups = [e["data"] for e in events if e.get("operation") == "obligation"
                   and e["data"]["id"].startswith("lookup.")]
        require(r["obligations"]["current"] == len(keys) and r["obligations"]["stale"] == 0
                and all(v["state"] == "supported" and v["observed_on"] == base for v in lookups)
                and [v["evidence_refs"] for v in lookups] == [[key] for key in keys],
                "Wrong observation count, order or evidence")
    require(image(project) == before_finish and (code or pack.read_bytes() ==
            packs[raw] + (b"\n" if change == "pack" else b"")), "Changed project or pack")
    return dict(pack=name, indices=seq, change=change, status=status, exit=rc, calls=calls,
                request_bytes=len(encode(action)), decisions=r["usage"]["decisions"],
                refs=len(r["references"]), obligations=r["obligations"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", nargs="?", type=Path, help="Omit to validate synthetic fixtures without running Bolt")
    parser.add_argument("--trial", required=True, type=Path)
    args = parser.parse_args()
    paths = {CONTROL_SHA: Path("examples/addons/source.json"), TRIAL_SHA: args.trial}
    packs = {h: path.read_bytes() for h, path in paths.items()}
    require(all(hashlib.sha256(data).hexdigest() == h for h, data in packs.items()), "Changed pack")
    require(len(LINES[0]) == 1024 and len(LINES[-1]) == 1025
            and BODY.rfind(b"aba") != BODY.find(b"aba"), "Wrong line limits or overlap")
    for _, _, seq, _, _ in cases():
        _, spans, refs, keys = oracle(seq)
        require(len(spans) == len(seq) and 2*len(refs) == len(keys) == 2*len(set(seq))
                and len(set(keys)) == len(keys), "Invalid oracle")
    if not args.binary:
        print("Static fixtures passed. No Bolt checks or measurements.")
        return
    require("BOLT_MANAGED_POLICY" not in os.environ, "Use an isolated fixture host without managed policy")
    binary = args.binary.resolve(strict=True)
    original = sha(binary)
    signal.signal(signal.SIGALRM, timeout)
    rows = []
    for case in cases():
        with tempfile.TemporaryDirectory(prefix="bolt-named-citation-") as d:
            signal.alarm(20)
            try:
                rows.append(check(binary, packs, Path(d), *case))
            except Exception as exc:
                raise ValueError(f"Case {len(rows)+1}, {case[0]} {case[2]} {case[3]}: {exc}") from exc
            finally:
                signal.alarm(0)
    require(sha(binary) == original and all(sha(p) == h for h, p in paths.items()), "Inputs changed")
    print(json.dumps(dict(schema="bolt.named-citation/1", binary=original, packs=list(packs), cases=rows),
                     indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
