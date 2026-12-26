#!/usr/bin/env python3
"""Exercise real alpha.8 history on alpha.9 using an offline Linux fixture."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
import time

OLD = "ebd4969983dbe97f950e5fa88b96e35671a4c417b6f7290eb1f7d41b236260f8"
CODES = {"answered": 0, "verified": 0, "failed": 1, "blocked": 2, "stale": 5, "unresolved": 6}
ORIGINAL = b'export const colour = "Grey";\r\n// preserve working changes\r\n'
CASES = [("old spelling", "Grey", 1, 0), ("new spelling", "Gray", 0, 1),
         ("preserve", "working changes", 1, 1)]
READ = {"op": "inspect", "path": "names.ts"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "Repeated JSON field")
    return result


def matches(row, **fields):
    return all(k in row and type(row[k]) is type(v) and row[k] == v for k, v in fields.items())


def patch(events):
    chunks = [e for e in events if e["event"] == "patch"]
    data = bytearray()
    for i, e in enumerate(chunks, 1):
        require(matches(e, offset=len(data), more=i < len(chunks)), "Incomplete review patch")
        data.extend(e["part"].encode())
    require(data, "Missing patch")
    return bytes(data)


def edit(base, old, new):
    return [READ, dict(op="change", base=base, edits=[dict(span="s1", old=old, new=new)])]


def verify(old, new, builds, root):
    require(platform.system() == "Linux" and platform.machine() == "x86_64", "Requires Linux x86-64")
    header, *rows = [json.loads(s, object_pairs_hook=unique) for s in builds.read_bytes().splitlines()]
    row, = [r for r in rows if r.get("label") == "linux-x86_64"]
    require(matches(header, schema="bolt.build/1", checkpoint=True)
            and matches(row, target="x86_64-unknown-linux-musl", exit=0, bytes=new.stat().st_size)
            and sha(old) == OLD and sha(new) == row["sha256"] != OLD, "Unexpected release executable")
    project, state, cases, out = (root / name for name in ("working tree", "state", "cases.json", "out"))
    project.mkdir()
    source = project / "names.ts"
    source.write_bytes(ORIGINAL)
    cases.write_bytes(json.dumps(dict(kind="text", cases=[
        dict(name=n, literal=s, path=source.name, before=b, after=a) for n, s, b, a in CASES])).encode())
    def metadata(p):
        stat = p.stat()
        return stat.st_ino, stat.st_mode, stat.st_mtime_ns, sha(p)

    initial = metadata(source), metadata(cases)
    env = dict(HOME=str(root), PATH="", LANG="C.UTF-8", TERM="dumb", TMPDIR=str(root))
    if "BOLT_MANAGED_POLICY" in os.environ:
        env["BOLT_MANAGED_POLICY"] = os.environ["BOLT_MANAGED_POLICY"]
    deadline = time.monotonic() + 45
    passed = {}

    def invoke(binary, args, body=b""):
        timeout = min(8, deadline - time.monotonic())
        require(timeout > 0, "Fixture deadline elapsed")
        return subprocess.run([binary, *args], cwd=project, env=env, input=body,
                              capture_output=True, timeout=timeout)

    for binary, number in ((old, 8), (new, 9)):
        p = invoke(binary, ["--version"])
        require(p.returncode == 0 and p.stdout.strip() == f"bh 5.0.0-alpha.{number}".encode(),
                "Unexpected binary version")

    def run(label, binary, status, args, actions=(), store=state):
        body = "".join(json.dumps(a) + "\n" for a in actions).encode()
        p = invoke(binary, ["--bare", "--state", store, "--json", *args], body)
        require(not p.stderr and p.returncode == CODES[status], f"{label} exited {p.returncode}")
        events = [json.loads(line, object_pairs_hook=unique) for line in p.stdout.splitlines()]
        require(events and all(matches(e, schema="bolt.event/1", seq=i)
                and (e["event"] == "terminal") == (i == len(events)) for i, e in enumerate(events, 1))
                and matches(events[-1], status=status, exit=CODES[status]), f"{label} event stream")
        if "receipt" in events[-1]:
            r = events[-1]["receipt"]
            require(matches(r, schema="bolt.receipt/1", task=events[-1]["task"], status=status,
                            exit=CODES[status], host_changes=False, unresolved_effects=[])
                    and all(matches(r["usage"], **{k: 0}) for k in
                            ("codex_invocations", "chatgpt_requests", "api_key_calls"))
                    and all(r["usage"].get(k, 0) == 0 for k in ("local_requests", "mcp_requests")),
                    f"{label} effects or receipt")
        require(list(project.iterdir()) == [source] and not source.is_symlink()
                and (metadata(source), metadata(cases)) == initial, f"{label} touched input")
        require(label not in passed, "Duplicate check")
        passed[label] = status
        return events

    sid = run("create", old, "answered", ["session", "new"])[-1]["result"]["session"]
    require(re.fullmatch("[a-f0-9]{32}", sid), "Unexpected session ID")
    scope = ["--file", source.name, "--contract", cases]
    fix = ["fix", "Use Gray", "--provider", "session", *scope, "--session", sid]
    wrong = run("reject", old, "failed", [*fix, "--max-edits", "1"],
                edit("r0", "Grey", "Red"))[-1]["receipt"]
    good = run("repair", old, "verified", [*fix, "--from", wrong["task"]],
               edit("r1", "Red", "Gray"))[-1]["receipt"]
    first, task = wrong["task"], good["task"]
    require(first != task and matches(good["parent"], task=first, revision=wrong["candidate"])
            and matches(good["usage"], checks=3, decisions=2, edits=2), "Unexpected repair lineage")
    run("old_export", old, "answered", ["export", task, "--out", out])
    diff = (out / "change.patch").read_bytes()
    require((out / "COMPLETE").is_file() and len(diff) == good["patch_bytes"]
            and b"Grey" in diff and b"Gray" in diff and b"Red" not in diff, "Wrong exported change")

    def history():
        return {str(p.relative_to(state)): metadata(p) for p in state.rglob("*") if p.is_file()}

    saved = history()
    journals = {key + ".bolt" for key in (first, task)}
    require(journals | {f"session-{sid}.bin"} <= saved.keys(), "Missing durable history")
    audit = ["session", sid, "--audit"]
    none = dict(grants_restored=0, effects_replayed=0, current=False)

    def check_audit(label, binary, tasks, recorded, store=state):
        r = run(label, binary, "answered", audit, store=store)[-1]["result"]
        require(matches(r, schema="bolt.session/1", session=sid, turns=len(tasks), replay="all",
                        journals_checked=len(tasks), latest=tasks[-1], recorded=recorded,
                        context_restored=False, through=len(tasks), more=False, **none)
                and r["entries"] == [dict(turn=i, task=t) for i, t in enumerate(tasks, 1)],
                label + " session replay")
        return r

    require(check_audit("old_audit", old, [first, task], "verified") ==
            check_audit("new_audit", new, [first, task], "verified"), "History diverged")
    recovered = run("old_recover", old, "answered", ["recover", task])[-1]["result"]
    require(recovered == run("new_recover", new, "answered", ["recover", task])[-1]["result"]
            and matches(recovered, schema="bolt.recovery/1", task=task, state="complete",
                        recorded="verified", pending=None, launcher=None, revision=good["candidate"],
                        more=False, through=len(recovered["events"]), watermark=len(recovered["events"]), **none)
            and [r["revision"] for r in recovered["events"] if r["kind"] == "check"] ==
            [good["base"], wrong["candidate"], good["candidate"]], "Recovered ledger differed")

    review = run("new_review", new, "stale", ["review", task])
    before = run("old_claims", old, "verified", ["explain", task])
    after = run("new_claims", new, "stale", ["explain", task])
    for stream in (before, review, after):
        r = stream[-1]["receipt"]
        require(patch(stream) == diff and all(good[k] == r[k] for k in
                ("task", "session", "checker", "contract", "base", "candidate", "parent", "patch_digest",
                 "patch_bytes", "before", "after", "usage")), "Historical patch or evidence changed")
    rows = [e["data"] for e in before if e.get("operation") == "obligation"]
    actual = [e["data"] for e in after if e.get("operation") == "obligation"]
    claims = {f"{phase}.{n}" for phase in ("baseline", "candidate") for n in range(1, 4)}
    require({r["id"] for r in rows if r["origin"] == "operator contract" and r["state"] == "supported"
             and r["evidence_refs"]} == claims and {r["id"]: r["state"] for r in rows
             if r["id"] in {"intent", "effects"}} == {"intent": "open", "effects": "supported"}
            and actual == [dict(r, state="stale") if r["id"] in claims or r["origin"] == "inspect"
                           else r for r in rows]
            and matches(after[-1]["receipt"]["obligations"], current=0), "Wrong claim freshness")

    denied = root / "stale"
    question = ["ask", "Locate the spelling", "--provider", "session", "--session", sid]
    for label, status, args in [
            ("deny_export", "stale", ["export", task, "--out", denied]),
            ("deny_regrade", "stale", ["check", *scope, "--candidate", task]),
            ("deny_from", "blocked", [*fix, "--from", first]),
            ("deny_no_grant", "blocked", question)]:
        require(len(run(label, new, status, args)) == 1, label + " dispatched work")
    require(not denied.exists() and history() == saved, "Historical operations changed state")

    checked = run("fresh_validation", new, "verified", ["check", *scope, "--patch", out / "change.patch",
                  "--expected-revision", good["candidate"]])[-1]["receipt"]
    require(checked["task"] not in (first, task) and checked["checker"] != good["checker"]
            and checked["contract"] != good["contract"] and matches(checked["usage"], decisions=0, checks=2)
            and all(checked[k] == good[k] for k in ("base", "candidate", "patch_digest", "patch_bytes")),
            "Independent validation reused a historical grade or changed the patch")
    for r in (good, checked):
        for phase, version in (("before", "base"), ("after", "candidate")):
            require(matches(r[phase], revision=r[version], contract=r["contract"], baseline=phase == "before",
                            passed=3, total=3, skips=0, failures=[]) and not r[phase].get("not_run"),
                    "Incomplete acceptance inventory")

    fresh = run("new_turn", new, "answered", [*question, "--read", source.name],
                [READ, dict(op="finish", answer="Line one.", refs=["s1"])])
    answer = fresh[-1]["receipt"]
    require(matches(fresh[0]["session"], id=sid, turn=3, prior=task, grants_restored=0, context_restored=False)
            and answer["task"] not in (first, task, checked["task"]) and answer["references"][0]["line"] == 1,
            "Unexpected grant or task after reopen")
    mixed = [first, task, answer["task"]]
    check_audit("mixed_audit", new, mixed, "answered")
    final = history()
    require(all(final[p] == saved[p] for p in journals), "Fresh task rewrote earlier journals")

    # Damage only a disposable copy, leaving the original fixture untouched.
    copy = root / "torn"
    shutil.copytree(state, copy)
    check_audit("copy_audit", new, mixed, "answered", copy)
    journal = copy / (first + ".bolt")
    journal.write_bytes(journal.read_bytes()[:-1])
    run("deny_torn_earlier", new, "unresolved", audit, store=copy)
    require(sha(old) == OLD and sha(new) == row["sha256"], "Binary changed")
    return dict(schema="bolt.cross-journal/1", alpha8_sha256=OLD, alpha9_sha256=row["sha256"],
                alpha8_checker=good["checker"], alpha9_checker=checked["checker"],
                verified_claims_made_stale=len(claims), patch_sha256=hashlib.sha256(diff).hexdigest(),
                original_grants_restored=0, effects_replayed=0, checkout_unchanged=True,
                original_journals_unchanged=True, outcomes=passed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("alpha8", "alpha9", "builds"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--out", type=Path, help="Fresh JSON path. Defaults to stdout.")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="bolt-cross-journal-") as tmp:
        result = verify(args.alpha8.resolve(strict=True), args.alpha9.resolve(strict=True),
                        args.builds, Path(tmp).resolve())
    text = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.out:
        with args.out.open("x", encoding="utf-8") as stream:
            stream.write(text)
    else:
        print(text, end="")
