#!/usr/bin/env python3
"""Exercise an in-place history upgrade and disposable rollback with real Linux builds."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import time

from check_cross_journal import CASES, CODES, OLD, ORIGINAL, READ, edit, matches, patch, require, sha, unique

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "Bolt-5.0.0-alpha.8-preview-linux-x86_64"
ARCHIVE = ROOT / "website/downloads" / (PREFIX + ".tar.gz")
ARCHIVE_SHA = "e0c82fb52068102487787658c2885e1b7a31b63bcaf2dda9e016c65eaa52a67c"
PRIOR_ROWS = ROOT / "evidence/alpha8/platforms/builds.jsonl"
PRIOR_SHA = "3cb59f7ae466b7f1cf2d722a53fe647574f8fb903e91c8301acea3c6feae79e8"
HISTORY = ROOT / "evidence/alpha9/offline/upgrade.json"
HISTORY_SHA = "c66430578fdaf86faff9dd62f21d62d754fa148ae50df34cbc7de32980f421b7"
LINUX = "linux-x86_64"
CURRENT = "5.0.0-alpha.10"
STATUS = dict(CODES, partial=5)
HEX = re.compile(r"[a-f0-9]{64}")
SIZE = 1024 * 1024
CONTRACT = json.dumps(dict(kind="text", cases=[
    dict(name=n, literal=s, path="names.ts", before=b, after=a) for n, s, b, a in CASES])).encode()


def parse(data):
    return json.loads(data, object_pairs_hook=unique, parse_constant=lambda _: require(False, "Invalid JSON"))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def framed(domain, *parts):
    h = hashlib.sha256()
    for part in (domain.encode(), *parts):
        h.update(len(part).to_bytes(8, "little"))
        h.update(part)
    return h.hexdigest()


def contents(path, cap=SIZE):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= cap, "Expected bounded regular file")
    with path.open("rb") as f:
        data = f.read(cap + 1)
    require(len(data) == info.st_size and path.lstat().st_mtime_ns == info.st_mtime_ns,
            "Input changed during capture")
    return data


def build(data, size, checksum):
    header, *rows = [parse(line) for line in data.splitlines()]
    matches_linux = [r for r in rows if r.get("label") == LINUX]
    require(matches(header, schema="bolt.build/1", checkpoint=True)
            and re.fullmatch("[0-9a-f]{40}", header.get("revision", ""))
            and len(matches_linux) == 1
            and matches(matches_linux[0], target="x86_64-unknown-linux-musl", exit=0,
                        elf_interpreter=None, image_override=None, bytes=size, sha256=checksum),
            "Unexpected platform build receipt")
    return header["revision"]


def historical():
    rows = contents(PRIOR_ROWS)
    evidence = contents(HISTORY)
    require(digest(rows) == PRIOR_SHA and digest(evidence) == HISTORY_SHA, "Historical measurement changed")
    revision = build(rows, 7524384, OLD)
    prior = parse(evidence)
    require(matches(prior, schema="bolt.cross-journal/1", alpha8_sha256=OLD), "Wrong historical executable")
    return revision, prior


def unpack_prior(archive, target):
    revision, prior = historical()
    # Check the exact compressed bytes before opening a tar stream. Never
    # extract an archive path, run a package script, or trust the label alone.
    data = contents(archive, 20 * SIZE)
    require(digest(data) == ARCHIVE_SHA, "Wrong alpha.8 release archive")
    found = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r|gz") as bundle:
        for member in bundle:
            if member.name not in (PREFIX + "/BUILD.json", PREFIX + "/bh"):
                continue
            key = member.name.split("/")[-1]
            require(member.isfile() and key not in found and 0 < member.size <= 7524384, "Invalid archive member")
            with bundle.extractfile(member) as f:
                found[key] = f.read()
            if len(found) == 2:
                break
    require(set(found) == {"BUILD.json", "bh"}, "Missing executable or distribution metadata")
    meta = parse(found["BUILD.json"])
    require(matches(meta, schema="bolt.distribution/1", checkpoint=True, version="5.0.0-alpha.8",
                    build_revision=revision, checker=prior["alpha8_checker"])
            and matches(meta["executables"][LINUX], bytes=7524384, sha256=OLD)
            and len(found["bh"]) == 7524384 and digest(found["bh"]) == OLD, "Wrong alpha.8 package contents")
    with target.open("xb") as f:
        f.write(found["bh"])
    require(sha(target) == OLD, "Private copy of alpha.8 differs")
    target.chmod(0o500)


def candidate(source, target, builds):
    info = source.lstat()
    require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= 192 * SIZE, "Invalid candidate path")
    with source.open("rb") as src, target.open("xb") as dst:
        require(os.path.samestat(info, os.fstat(src.fileno())), "Candidate replaced before copy")
        remaining = info.st_size
        while remaining:
            block = src.read(min(remaining, 128 * 1024))
            require(block, "Short candidate binary")
            dst.write(block)
            remaining -= len(block)
        require(not src.read(1) and os.fstat(src.fileno()).st_ctime_ns == info.st_ctime_ns,
                "Candidate changed during copy")
    checksum = sha(target)
    require(target.stat().st_size == info.st_size and checksum != OLD, "Changed candidate")
    if builds is not None:
        build(contents(builds), info.st_size, checksum)
    target.chmod(0o500)
    return checksum


def stamp(path):
    meta = path.lstat()
    folder = stat.S_ISDIR(meta.st_mode)
    require(folder or (stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1), "Unexpected link or special file")
    return (meta.st_dev, meta.st_ino, meta.st_mode, meta.st_mtime_ns, meta.st_ctime_ns,
            None if folder else sha(path))


def tree(folder):
    return {str(p.relative_to(folder)): stamp(p) for p in (folder, *folder.rglob("*"))}


class Fixture:
    def __init__(self, root, archive, binary, builds):
        require(platform.system() == "Linux" and platform.machine() == "x86_64", "Requires Linux x86-64")
        require("BOLT_MANAGED_POLICY" not in os.environ, "Use a dedicated unmanaged test environment")
        self.root = root
        self.old, self.new = root / "old-bh", root / "current-bh"
        unpack_prior(archive, self.old)
        self.binary = candidate(binary, self.new, builds)
        self.state, self.project, self.cases = root / "state", root / "dirty checkout", root / "checks.json"
        home = root / "empty-home"
        home.mkdir()
        self.project.mkdir()
        self.env = dict(HOME=str(home), XDG_STATE_HOME=str(home), TMPDIR=str(root),
                        PATH="", LANG="C.UTF-8", TERM="dumb")
        git = shutil.which("git", path=os.defpath)
        require(git, "This fixture requires a system Git installation")
        git_env = dict(self.env, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1",
                       GIT_CEILING_DIRECTORIES=str(root), GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")

        def vcs(*args):
            return subprocess.run([git, "-c", "core.autocrlf=false", "-c", "core.hooksPath=/dev/null",
                                   *args], cwd=self.project, env=git_env, capture_output=True,
                                  input=b"", check=True, timeout=8).stdout

        source = self.project / "names.ts"
        vcs("init", "--quiet", "--template=", "--initial-branch=main")
        source.write_bytes(b"// committed\n")
        source.chmod(0o644)
        vcs("add", "--", source.name)
        vcs("-c", "user.name=Bolt fixture", "-c", "user.email=test@example.invalid",
            "commit", "-qm", "Synthetic prior commit")
        source.write_bytes(b"// prior stage\n")
        vcs("add", "--", source.name)
        source.write_bytes(ORIGINAL)
        (self.project / "draft.txt").write_bytes(b"untracked\n")
        require(vcs("show", "HEAD:names.ts") == b"// committed\n"
                and vcs("show", ":names.ts") == b"// prior stage\n", "Missing distinct index and HEAD")
        self.cases.write_bytes(CONTRACT)
        self.home = home
        self.original = tree(self.project), stamp(self.cases), tree(self.home)
        self.deadline = time.monotonic() + 60
        self.results, self.exports = {}, {}
        for exe, version in ((self.old, "5.0.0-alpha.8"), (self.new, CURRENT)):
            result = self.invoke(exe, ["--version"])
            require(not result.returncode and not result.stderr and result.stdout.strip() == f"bh {version}".encode(),
                    "Unexpected binary version")

    def invoke(self, binary, args, actions=()):
        body = b"".join(json.dumps(a).encode() + b"\n" for a in actions)
        timeout = min(8, self.deadline - time.monotonic())
        require(timeout > 0, "Upgrade fixture exceeded its deadline")
        result = subprocess.run([binary, *args], cwd=self.project, env=self.env, input=body,
                                capture_output=True, timeout=timeout)
        require((tree(self.project), stamp(self.cases), tree(self.home)) == self.original,
                "Bolt changed the checkout, contract or private home")
        return result

    def run(self, label, binary, status, args, actions=(), *, append=False):
        before = tree(self.state) if self.state.exists() else {}
        p = self.invoke(binary, ["--bare", "--state", self.state, "--json", *args], actions)
        events = stream(label, p, status, len(actions))
        allowed = set()
        if args == ["session", "new"]:
            sid = events[-1]["result"]["session"]
            require(not before and re.fullmatch("[0-9a-f]{32}", sid), "Expected a new session")
            allowed = {".", f"session-{sid}.bin"}
        elif append:
            receipt = events[-1]["receipt"]
            journal = receipt["task"] + ".bolt"
            require(journal not in before, label + " reused task")
            allowed = {".", journal}
            if "--session" in args:
                sid = args[args.index("--session") + 1]
                require(receipt["session"]["id"] == sid, label + " task session")
                allowed.add(f"session-{sid}.bin")
        elif args[0] not in ("review", "explain"):
            require(len(events) == 1, label + " unexpectedly dispatched")
        unchanged(before, tree(self.state), allowed)
        require(label not in self.results, "Duplicate check")
        self.results[label] = events[-1]["status"]
        return events


def unchanged(before, after, allowed):
    require(before.keys() | allowed == after.keys()
            and all(after[p] == value for p, value in before.items() if p not in allowed),
            "Prior journal changed or unexpected state mutation")


def stream(label, result, status, decisions):
    require(not result.stderr and result.returncode == STATUS[status] and result.stdout.endswith(b"\n"),
            f"{label} expected {status}, exited {result.returncode}")
    rows = [parse(line) for line in result.stdout.splitlines()]
    require(rows and all(matches(e, schema="bolt.event/1", seq=i)
                         and (e["event"] == "terminal") == (i == len(rows)) for i, e in enumerate(rows, 1))
            and matches(rows[-1], status=status, exit=STATUS[status])
            and sum(e["event"] == "decision_required" for e in rows) == decisions, label + " event stream")
    if "receipt" in rows[-1]:
        r = rows[-1]["receipt"]
        u = r["usage"]
        require(matches(r, schema="bolt.receipt/1", task=rows[-1]["task"], status=status,
                        exit=STATUS[status], host_changes=False, unresolved_effects=[], history="journal")
                and re.fullmatch("[0-9a-f]{32}", r["task"])
                and matches(u, codex_invocations=0, chatgpt_requests=0, api_key_calls=0, guest_attempts=0)
                and all(matches(u, **{k: 0}) for k in ("local_requests", "mcp_requests") if k in u),
                label + " effects or receipt")
    return rows


def contract_id(checker):
    # The exact source document and the typed plan are separate inputs.
    plan = dict(kind="text", cases=[
        dict(name=n, path="names.ts", literal=s, before=b, after=a) for n, s, b, a in CASES])
    frozen = [framed("bolt.contract-file/1", CONTRACT), checker, plan]
    return framed("bolt.contract/1", json.dumps(frozen, separators=(",", ":")).encode())


def manifest(body):
    fingerprint = framed("bolt.file/1", body)
    revision = framed("bolt.working/1", b"names.ts", b"file", (0o644).to_bytes(4, "big"), fingerprint.encode())
    return dict(present=True, path="names.ts", bytes=len(body), mode=0o644, content=fingerprint, revision=revision)


def project(body):
    return framed("bolt.project/1", json.dumps([[manifest(body), True]], separators=(",", ":")).encode())


def diff(word):
    return (b'--- a/names.ts\n+++ b/names.ts\n@@ -1,2 +1,2 @@\n-export const colour = "Grey";\r\n'
            b'+export const colour = "' + word + b'";\r\n // preserve working changes\r\n')


def expect_patch(word):
    change = diff(word)
    return dict(base=project(ORIGINAL), candidate=project(ORIGINAL.replace(b"Grey", word)),
                patch_digest=framed("bolt.patch/1", json.dumps(change.decode()).encode()), patch_bytes=len(change))


def check_receipt(r, word, checks, decisions, edits):
    require(matches(r, **expect_patch(word), provider="session" if decisions else "none")
            and matches(r["usage"], decisions=decisions, edits=edits, checks=checks),
            "Wrong revision, patch identity or task accounting")
    if not checks:
        require(matches(r, status="partial", contract=None, before=None, after=None),
                "A proposal received a grade without a contract")
        return
    require(r["contract"] == contract_id(r["checker"])
            and r["status"] == ("verified" if word == b"Gray" else "failed"),
            "Wrong contract or grade")
    for phase, revision in (("before", "base"), ("after", "candidate")):
        failures = ["new spelling"] if phase == "after" and word != b"Gray" else []
        require(matches(r[phase], revision=r[revision], contract=r["contract"], baseline=phase == "before",
                        passed=3 - len(failures), total=3, skips=0, failures=failures)
                and not r[phase].get("not_run"), "Incomplete or changed acceptance inventory")
        if failures:
            require(matches(r[phase]["example"], name="new spelling", actual=0, expected=1,
                            input=dict(path="names.ts", literal="Gray")), "Wrong failure identity")


def pretty(value):
    return json.dumps(value, ensure_ascii=False, indent=2).encode()


def exact_export(folder, receipt, word):
    base, change, proof = pretty([manifest(ORIGINAL)]), diff(word), pretty(receipt)
    seal = framed("bolt.export/1", base, change, proof)
    expected = {"base.json": base, "change.patch": change, "receipt.json": proof, "COMPLETE": seal.encode()}
    require(set(tree(folder)) == {".", *expected}
            and all(contents(folder / name) == data for name, data in expected.items()),
            "Package differs from the exact base, diff, receipt or completion marker")
    return dict(status=receipt["status"], base_sha256=digest(base), patch_sha256=digest(change),
                receipt_sha256=digest(proof), seal=seal, **expect_patch(word))


def export(f, tag, author, receipt, word):
    task, out = receipt["task"], f.root / tag
    args = ["export", task, "--out", out]
    verified = receipt["status"] == "verified"
    if not verified:
        f.run(tag + ".require_opt_in", author, "blocked", args)
        require(not out.exists(), "Partial proposal escaped without permission")
        args.append("--unverified")
    row = f.run(tag + ".export", author, "answered", args)[-1]["result"]
    record = exact_export(out, receipt, word)
    f.exports[tag] = record
    seal = record["seal"]
    require(matches(row, domain="bolt.export/1", exported=True, verified=verified, host_changes=False,
                    patch_bytes=len(diff(word)), revision=receipt["candidate"], seal=seal, undo_bytes=0),
            "Unexpected export result")
    args = ["verify-export", task, "--dir", out, "--expected-seal"]
    saved = tree(out)
    ok = f.run(tag + ".inspect", author, "answered", [*args, seal])[-1]["result"]
    require(matches(ok, applied=False, base=receipt["base"], candidate=receipt["candidate"], checks_run=0,
                    contract_status=receipt["status"], domain="bolt.export/1", host_changes=False,
                    matches_checkout="base", matches_receipt=True, verified=False, seal=seal, undo_bytes=0),
            "Export inspection changed grade or did not match")
    f.run(tag + ".wrong_seal", author, "blocked", [*args, "f" * 64])
    require(tree(out) == saved, "Export inspection changed the package")
    return out


def substitute(f, tag, author, receipt, folder):
    # Even an internally consistent marker cannot authorize somebody else's diff.
    copy = shutil.copytree(folder, f.root / (tag + ".substitute"))
    (copy / "change.patch").write_bytes(diff(b"Silver"))
    seal = framed("bolt.export/1", *(contents(copy / n) for n in ("base.json", "change.patch", "receipt.json")))
    (copy / "COMPLETE").write_text(seal)
    before = tree(copy)
    f.run(tag + ".resealed", author, "blocked",
          ["verify-export", receipt["task"], "--dir", copy, "--expected-seal", seal])
    require(tree(copy) == before, "Substituted export changed during inspection")


INERT = dict(current=False, grants_restored=0, effects_replayed=0)


def audit_session(f, tag, binary, turns, latest_only=False):
    sid = turns[0]["session"]["id"]
    args = ["session", sid] if latest_only else ["session", sid, "--audit"]
    r = f.run(tag, binary, "answered", args)[-1]["result"]
    require(matches(r, schema="bolt.session/1", session=sid, turns=len(turns), context_restored=False,
                    journals_checked=1 if latest_only else len(turns), replay="latest" if latest_only else "all",
                    latest=turns[-1]["task"], recorded=turns[-1]["status"], more=False, through=len(turns), **INERT)
            and r["entries"] == [dict(turn=i, task=t["task"]) for i, t in enumerate(turns, 1)],
            tag + " session replay")
    return r


def recover(f, tag, binary, receipt):
    task = receipt["task"]
    r = f.run(tag, binary, "answered", ["recover", task])[-1]["result"]
    expected = []
    if receipt["before"]:
        expected.append(receipt["base"])
        if receipt["parent"]:
            expected.append(receipt["parent"]["revision"])
        expected.append(receipt["candidate"])
    events = r["events"]
    require(matches(r, schema="bolt.recovery/1", task=task, state="complete", pending=None, launcher=None,
                    recorded=receipt["status"], revision=receipt["candidate"], more=False,
                    through=len(events), watermark=len(events), **INERT)
            and all(matches(e, sequence=i) for i, e in enumerate(events, 1))
            and [e["revision"] for e in events if e["kind"] == "check"] == expected,
            tag + " incomplete or modified recovery ledger")
    return r


def claims(rows):
    return [e["data"] for e in rows if e.get("operation") == "obligation"]


def historical_claims(before, after, verified):
    require(len({r["id"] for r in before}) == len(before), "Duplicate historical claim")
    ids = {f"{phase}.{i}" for phase in ("baseline", "candidate") for i in range(1, 4)} if verified else set()
    require({r["id"] for r in before if r["origin"] == "operator contract"
             and r["state"] == "supported" and r["evidence_refs"]} == ids
            and {r["id"]: r["state"] for r in before if r["id"] in ("intent", "effects", "acceptance")} ==
            ({"intent": "open", "effects": "supported"} if verified else
             {"intent": "open", "effects": "supported", "acceptance": "unavailable"})
            and after == [dict(r, state="stale") if r["id"] in ids or r["origin"] == "inspect"
                          else r for r in before], "Historical claims became current or changed")


def view(receipt):
    # alpha.10 adds an optional cache-usage summary. The alpha.8 reader
    # cannot project that field. Compare every other immutable public field.
    if "cache" in receipt["usage"]:
        cache = receipt["usage"]["cache"]
        require(matches(cache, reporting_turns=0)
                and all(v is None for k, v in cache.items() if k != "reporting_turns"), "Invented cache usage")
    return {**{k: v for k, v in receipt.items() if k not in ("status", "exit", "reasons")},
            "usage": {k: v for k, v in receipt["usage"].items() if k != "cache"}}


def prepare(f, side, author, receipt, word):
    tag = side + "." + receipt["status"]
    folder = export(f, tag, author, receipt, word)
    if receipt["status"] == "verified":
        substitute(f, tag, author, receipt, folder)
    recovery = recover(f, tag + ".author_recovery", author, receipt)
    rows = f.run(tag + ".claims", author, receipt["status"], ["explain", receipt["task"]])
    require(rows[-1]["receipt"] == receipt and patch(rows) == diff(word), "Original receipt changed")
    return folder, tree(folder), recovery, claims(rows)


def history(f, side, reader, receipt, word, prepared):
    task, grade = receipt["task"], receipt["status"]
    tag, verified = side + "." + grade, grade == "verified"
    folder, saved, older, original = prepared
    newer = recover(f, tag + ".reader_recovery", reader, receipt)
    require(older == newer, "History changed between readers")
    for cmd in ("review", "explain"):
        events = f.run(tag + "." + cmd, reader, "stale" if verified else "partial", [cmd, task])
        actual = events[-1]["receipt"]
        require(patch(events) == diff(word) and view(actual) == view(receipt)
                and matches(actual["obligations"], current=0) and actual["reasons"][:-1] == receipt["reasons"]
                and actual["reasons"][-1]["status"] == "stale", tag + " lost history or freshened evidence")
        if cmd == "explain":
            historical_claims(original, claims(events), verified)
    denied = f.root / (tag + ".denied")
    f.run(tag + ".deny_export", reader, "stale", ["export", task, "--out", denied, "--unverified"])
    f.run(tag + ".deny_inspect", reader, "stale",
          ["verify-export", task, "--dir", folder, "--expected-seal", f.exports[tag]["seal"]])
    require(not denied.exists() and tree(folder) == saved, "Stale export mutated a package")
    return folder


def question(f, tag, binary, ask, turns):
    f.run(tag + ".missing_grant", binary, "blocked", ask)
    other = shutil.copytree(f.project, f.root / (tag + ".other"))
    before = tree(other)
    f.run(tag + ".wrong_root", binary, "blocked", [*ask, "--read", "names.ts", "--base", other])
    require(tree(other) == before, "Different project with identical bytes changed")
    rows = f.run(tag + ".read", binary, "answered", [*ask, "--read", "names.ts"],
                 [READ, dict(op="finish", answer="Line one.", refs=["s1"])], append=True)
    answer = rows[-1]["receipt"]
    sid = turns[0]["session"]["id"]
    require(matches(rows[0]["session"], id=sid, turn=len(turns) + 1, prior=turns[-1]["task"],
                    context_restored=False, grants_restored=0)
            and matches(answer["session"], id=sid, turn=len(turns) + 1)
            and matches(answer["usage"], checks=0, edits=0, decisions=2)
            and matches(answer["references"][0], path="names.ts", line=1, to=len(ORIGINAL))
            and matches(answer["scope"][0], editable=False, create=False), "Unexpected resumed access")
    return answer


def recheck(f, tag, binary, scope, folder, original, expected, checked):
    args = ["check", *scope, "--patch", folder / "change.patch", "--expected-revision"]
    if tag == "forward.verified":
        mismatch = f.run("wrong_revision", binary, "stale", [*args, "f" * 64], append=True)[-1]["receipt"]
        require(matches(mismatch, candidate=None, patch_bytes=0, before=None, after=None)
                and matches(mismatch["usage"], checks=0, decisions=0, edits=0), "Revision guard ran checks")
    saved = tree(folder)
    r = f.run(tag + ".recheck", binary, expected, [*args, original["candidate"]], append=True)[-1]["receipt"]
    check_receipt(r, b"Gray" if expected == "verified" else b"Silver", 2, 0, 1)
    require(r["checker"] != original["checker"] and r["contract"] != original["contract"]
            and r.get("session") is None and tree(folder) == saved, "Historical grade reused or export modified")
    if checked:
        require(matches(r, checker=checked["checker"], contract=checked["contract"]), "Checker identity drift")
    return r


def damage(f, original, turns, ask):
    sid = turns[0]["session"]["id"]
    first, latest = turns[0]["task"], turns[-1]["task"]
    f.state = shutil.copytree(original, f.root / "torn")
    path = f.state / (first + ".bolt")
    path.write_bytes(path.read_bytes()[:-1])
    audit_session(f, "torn.latest_only", f.new, turns, latest_only=True)
    for name, binary in (("old", f.old), ("new", f.new)):
        f.run("torn." + name + ".audit", binary, "unresolved", ["session", sid, "--audit"])
        row = f.run("torn." + name + ".recover", binary, "unresolved", ["recover", first])[-1]["result"]
        require(matches(row, task=first, recorded=None, state="truncated", **INERT), "Torn task upgraded")
    f.state = shutil.copytree(original, f.root / "swapped")
    # Both journals have the same accepted diff, but a different task binding.
    (f.state / (latest + ".bolt")).write_bytes((f.state / (turns[1]["task"] + ".bolt")).read_bytes())
    for name, binary in (("old", f.old), ("new", f.new)):
        f.run("swapped." + name + ".audit", binary, "unresolved", ["session", sid, "--audit"])
        f.run("swapped." + name + ".resume", binary, "unresolved", [*ask, "--read", "names.ts"])
    f.state = original


def exercise(f):
    old, new = f.old, f.new
    sid = f.run("create", old, "answered", ["session", "new"])[-1]["result"]["session"]
    scope = ["--file", "names.ts", "--contract", f.cases]
    fix = ["fix", "Use Gray", "--provider", "session", *scope, "--session", sid]
    partial = ["run", "Try Silver", "--provider", "session", "--file", "names.ts", "--session", sid]
    ask = ["ask", "Which line?", "--provider", "session", "--session", sid]
    silver = [*edit("r0", "Grey", "Silver"), dict(op="finish", answer="Unchecked.", refs=[])]
    wrong = f.run("reject", old, "failed", [*fix, "--max-edits", "1"],
                  edit("r0", "Grey", "Red"), append=True)[-1]["receipt"]
    check_receipt(wrong, b"Red", 2, 2, 1)
    repair = f.run("repair", old, "verified", [*fix, "--from", wrong["task"]],
                   edit("r1", "Red", "Gray"), append=True)[-1]["receipt"]
    check_receipt(repair, b"Gray", 3, 2, 2)
    require(matches(repair["parent"], task=wrong["task"], revision=wrong["candidate"], status="failed"),
            "Unexpected repair lineage")
    weak = f.run("ungraded", old, "partial", partial, silver, append=True)[-1]["receipt"]
    check_receipt(weak, b"Silver", 0, 3, 1)
    turns = [wrong, repair, weak]
    accepted_before = prepare(f, "forward", old, repair, b"Gray")
    partial_before = prepare(f, "forward", old, weak, b"Silver")
    require(audit_session(f, "old_audit", old, turns) == audit_session(f, "forward_audit", new, turns),
            "Old checkpoint diverged")
    good = history(f, "forward", new, repair, b"Gray", accepted_before)
    proposal = history(f, "forward", new, weak, b"Silver", partial_before)
    f.run("deny_candidate", new, "stale", ["check", *scope, "--candidate", repair["task"]])
    f.run("deny_from", new, "blocked", [*fix, "--from", wrong["task"]])
    checked = recheck(f, "forward.verified", new, scope, good, repair, "verified", None)
    recheck(f, "forward.partial", new, scope, proposal, weak, "failed", checked)
    turns.append(question(f, "forward", new, ask, turns))
    draft = f.run("new_ungraded", new, "partial", partial, silver, append=True)[-1]["receipt"]
    check_receipt(draft, b"Silver", 0, 3, 1)
    fresh = f.run("new_fix", new, "verified", fix, edit("r0", "Grey", "Gray"), append=True)[-1]["receipt"]
    check_receipt(fresh, b"Gray", 2, 2, 1)
    turns.extend([draft, fresh])
    require(checked["contract"] == fresh["contract"] and fresh["checker"] == checked["checker"]
            and all(matches(t, checker=(repair if i <= 3 else fresh)["checker"], session=dict(id=sid, turn=i))
                    for i, t in enumerate(turns, 1)), "Unexpected checker or mixed session order")
    mixed = audit_session(f, "mixed_audit", new, turns)
    original, before = f.state, tree(f.state)

    # Downgrading a live installation is outside the contract. Only this
    # disposable copy receives the extra turn from the older executable.
    f.state = shutil.copytree(original, f.root / "rollback")
    accepted_before = prepare(f, "rollback", new, fresh, b"Gray")
    partial_before = prepare(f, "rollback", new, draft, b"Silver")
    require(audit_session(f, "rollback_audit", old, turns) == mixed, "Mixed audit differed")
    accepted = history(f, "rollback", old, fresh, b"Gray", accepted_before)
    unchecked = history(f, "rollback", old, draft, b"Silver", partial_before)
    recheck(f, "rollback.verified", old, scope, accepted, fresh, "verified", repair)
    recheck(f, "rollback.partial", old, scope, unchecked, draft, "failed", repair)
    rollback = [*turns, question(f, "rollback", old, ask, turns)]
    require(audit_session(f, "rollback_append", old, rollback) ==
            audit_session(f, "roundtrip", new, rollback), "Checkpoint after rollback diverged")
    damage(f, original, turns, ask)
    require(tree(original) == before and sha(old) == OLD and sha(new) == f.binary,
            "Original history or executable changed")
    return repair, fresh


def expected_outcomes():
    rows = dict.fromkeys("create old_audit forward_audit mixed_audit rollback_audit rollback_append "
                         "roundtrip torn.latest_only".split(), "answered")
    rows.update(reject="failed", repair="verified", ungraded="partial", deny_candidate="stale",
                deny_from="blocked", wrong_revision="stale", new_ungraded="partial", new_fix="verified")
    for version in ("old", "new"):
        for case in ("torn.{}.audit", "torn.{}.recover", "swapped.{}.audit", "swapped.{}.resume"):
            rows[case.format(version)] = "unresolved"
    for direction in ("forward.", "rollback."):
        rows[direction + "missing_grant"] = rows[direction + "wrong_root"] = "blocked"
        rows[direction + "read"] = "answered"
        for grade, view_status, regrade, denial in (("verified", "stale", "verified", "resealed"),
                                                    ("partial", "partial", "failed", "require_opt_in")):
            tag = direction + grade + "."
            for name in ("export", "inspect", "author_recovery", "reader_recovery"):
                rows[tag + name] = "answered"
            rows[tag + denial] = rows[tag + "wrong_seal"] = "blocked"
            rows[tag + "deny_export"] = rows[tag + "deny_inspect"] = "stale"
            rows[tag + "review"] = rows[tag + "explain"] = view_status
            rows[tag + "claims"] = grade
            rows[tag + "recheck"] = regrade
    return rows


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def report(binary_sha, size, builds, old, fresh, exports, outcomes):
    """Rebuild the public summary from checked, synthetic observations only."""
    revision, prior = historical()
    manifest_data = contents(builds) if builds is not None else None
    require(HEX.fullmatch(binary_sha) and binary_sha not in (OLD, prior["alpha9_sha256"])
            and type(size) is int and 0 < size <= 192 * SIZE, "Invalid current executable identity")
    current_revision = build(manifest_data, size, binary_sha) if manifest_data is not None else None
    require(old["checker"] == prior["alpha8_checker"] and HEX.fullmatch(fresh["checker"])
            and fresh["checker"] not in (prior["alpha8_checker"], prior["alpha9_checker"])
            and old["contract"] == contract_id(old["checker"]) and fresh["contract"] == contract_id(fresh["checker"])
            and old["contract"] != fresh["contract"] and digest(diff(b"Gray")) == prior["patch_sha256"],
            "Checker or contract pin mismatch")
    require(outcomes == expected_outcomes(), "Unexpected or missing upgrade outcome")
    expected = {}
    for side in ("forward.", "rollback."):
        for grade, word in (("verified", b"Gray"), ("partial", b"Silver")):
            tag = side + grade
            row = exports[tag]
            expected[tag] = dict(status=grade, base_sha256=digest(pretty([manifest(ORIGINAL)])),
                                 patch_sha256=digest(diff(word)), receipt_sha256=row["receipt_sha256"],
                                 seal=row["seal"], **expect_patch(word))
    require(canonical(expected) == canonical(exports)
            and all(HEX.fullmatch(row[k]) for row in exports.values() for k in ("seal", "receipt_sha256"))
            and len({row["seal"] for row in exports.values()}) == 4
            and len({row["receipt_sha256"] for row in exports.values()}) == 4, "Inconsistent export evidence")
    data = dict(schema="bolt.upgrade/1", platform=LINUX, route="scripted-session", alpha10_version=CURRENT,
                driver_sha256=sha(Path(__file__)), helper_sha256=sha(Path(__file__).with_name("check_cross_journal.py")),
                alpha8_revision=revision, alpha8_builds_sha256=PRIOR_SHA, alpha8_archive_sha256=ARCHIVE_SHA,
                alpha8_sha256=OLD, alpha8_checker=old["checker"], alpha8_contract=old["contract"],
                alpha10_revision=current_revision, alpha10_builds_sha256=digest(manifest_data) if manifest_data else None,
                alpha10_bytes=size, alpha10_sha256=binary_sha, alpha10_checker=fresh["checker"],
                alpha10_contract=fresh["contract"], release_manifest_checked=manifest_data is not None,
                original_journals_unchanged=True, checkout_unchanged=True, grants_restored=0, effects_replayed=0,
                verified_claims_made_stale_per_direction=6, mixed_turns=6, rollback_copy_turns=7,
                outcomes=outcomes, exports=exports)
    return dict(data, capture_sha256=digest(canonical(data)))


def audit(path, builds):
    saved = parse(contents(path))
    previous = dict(checker=saved["alpha8_checker"], contract=saved["alpha8_contract"])
    current = dict(checker=saved["alpha10_checker"], contract=saved["alpha10_contract"])
    expected = report(saved["alpha10_sha256"], saved["alpha10_bytes"], builds, previous, current,
                      saved["exports"], saved["outcomes"])
    require(canonical(saved) == canonical(expected), "Report, driver or manifest changed")
    return expected


def capture(binary, builds, archive=ARCHIVE):
    with tempfile.TemporaryDirectory(prefix="bolt-upgrade-") as directory:
        f = Fixture(Path(directory).resolve(), archive, binary, builds)
        old, fresh = exercise(f)
        return report(f.binary, f.new.stat().st_size, builds, old, fresh, f.exports, f.results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="operation", required=True)
    run = subs.add_parser("run", help="Run synthetic tasks in fresh temporary state")
    run.add_argument("binary", type=Path, help="Trusted alpha.10 Linux executable")
    run.add_argument("--archive", type=Path, default=ARCHIVE, help="Pinned alpha.8 Linux x86-64 .tar.gz")
    run.add_argument("--out", type=Path, help="Write the report to a new file")
    check = subs.add_parser("audit", help="Check recorded results offline without executing a binary")
    check.add_argument("report", type=Path)
    for action in (run, check):
        pin = action.add_mutually_exclusive_group(required=True)
        pin.add_argument("--builds", type=Path, help="Reviewed alpha.10 builds.jsonl")
        pin.add_argument("--development", action="store_true", help="Development binary without a build pin")
    args = parser.parse_args()
    if args.operation == "audit":
        result = audit(args.report, args.builds)
    else:
        if args.out is not None and os.path.lexists(args.out):
            parser.error("Choose a new report destination")
        result = capture(args.binary, args.builds, args.archive)
        data = json.dumps(result, sort_keys=True, indent=2)
        if args.out is None:
            print(data)
            return
        with args.out.open("x", encoding="utf-8") as out:
            print(data, file=out)
        audit(args.out, args.builds)
    print(json.dumps(dict(command=args.operation, outcomes=len(result["outcomes"]), exports=len(result["exports"]),
                          release_manifest_checked=result["release_manifest_checked"],
                          alpha10_sha256=result["alpha10_sha256"]), sort_keys=True))


if __name__ == "__main__":
    main()
