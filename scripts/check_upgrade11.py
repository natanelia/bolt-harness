#!/usr/bin/env python3
"""Run and audit an offline Linux alpha.10 app to alpha.11 history upgrade."""
import argparse
import io
import json
import os
from pathlib import Path
import platform
import re
import secrets
import select
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

import check_upgrade10 as history
from check_cross_journal import ORIGINAL, edit, matches, patch, require, sha
from check_upgrade10 import LINUX, SIZE, canonical, contents, digest, framed, parse, stamp, tree

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "evidence/alpha11/upgrade/report.json"
BUILDS = ROOT / "evidence/alpha11/platforms/builds.jsonl"
PREFIX = "Bolt-5.0.0-alpha.10-preview-app-linux-x86_64"
ARCHIVE = ROOT / "website/downloads" / (PREFIX + ".tar.gz")
ARCHIVE_SHA = "291f83f69c2d5ba7f02a08bb43bdcaf7faac68e5c8feda4f2bcb1e0a100ddc06"
BUILDS_SHA = "ad3715b796c1fcc58e5d1ec1b581dc83785ff2f629edfd1ac86f65b3fee895d6"
HISTORY_SHA = "c5fc13817c9ce6069dc47b317994710d5cde9cb834bb240618e70b8c3e01f80f"
VERSION = "5.0.0-alpha.11"
DRIVERS = ("check_upgrade11", "check_upgrade10", "check_cross_journal", "check_sandbox",
           "check_conversation", "check_statusline", "check_chat_export", "bench_more")
ID = re.compile(r"[0-9a-f]{32}")
STALE = dict(status="stale", reason="The build or seven-day evidence window changed.")


def exact(actual, expected, label):
    require(canonical(actual) == canonical(expected), "Changed " + label)


def prior():
    base = ROOT / "evidence/alpha10"
    rows, saved = contents(base / "platforms/builds.jsonl"), contents(base / "offline/upgrade.json")
    require(digest(rows) == BUILDS_SHA and digest(saved) == HISTORY_SHA, "Changed alpha.10 evidence")
    r = parse(saved)
    revision = history.build(rows, r["alpha10_bytes"], r["alpha10_sha256"])
    require(matches(r, alpha10_version=history.CURRENT, alpha10_revision=revision, alpha10_builds_sha256=BUILDS_SHA,
                    alpha10_contract=history.contract_id(r["alpha10_checker"])), "Wrong alpha.10 revision")
    return {k: v for k, v in r.items() if k.startswith("alpha10_")}


def release(builds):
    # The platform gate also calls this module. Import pins lazily and derive
    # the expected checker from the archived source, even on a later checkout.
    import check_release11 as pins
    import package

    data = contents(builds)
    header, *rows = [parse(line) for line in data.splitlines()]
    linux, = [r for r in rows if r["label"] == LINUX]
    revision = history.build(data, linux["bytes"], pins.EXECUTABLE)
    pins.core.platform.check_row(linux)
    raw = contents(pins.LAB / "inputs.json.gz", 2 * SIZE)
    require(pins.VERSION == VERSION and revision == pins.CONTROLLER and digest(raw) == pins.INPUTS,
            "Wrong alpha.11 release or controller archive")
    saved = pins.core.decode_inputs(raw)
    source = {k: v.encode() for k, v in saved["source"].items()}
    require(saved["controller"] == revision and package.package_version(source) == VERSION,
            "Wrong archived controller")
    image, = re.findall(rb'const CHECKPOINT_IMAGE: &str =\s*"(sha256:[a-f0-9]{64})";', source["src/guest.rs"])
    identity, checker = package.check_fingerprint(source, image.decode(), True)
    # Only the header and Linux row participate in this single-host test.
    return dict(alpha11_revision=revision, alpha11_version=VERSION, alpha11_bytes=linux["bytes"],
                alpha11_sha256=pins.EXECUTABLE, alpha11_checker=checker, alpha11_checker_source=identity,
                alpha11_contract=history.contract_id(checker), alpha11_inputs_sha256=pins.INPUTS,
                alpha11_linux_build_sha256=digest(canonical([header, linux])))


def inputs(builds):
    paths = [ROOT / "scripts" / (name + ".py") for name in DRIVERS] + [ROOT / "integrations/local/peer.py"]
    return dict(**prior(), **release(builds), alpha10_archive_sha256=ARCHIVE_SHA, alpha10_history_sha256=HISTORY_SHA,
                drivers={str(path.relative_to(ROOT)): digest(contents(path)) for path in paths})


def unpack_prior(archive, target):
    # Never extract a package path, use an installed command, or run a hook.
    data = contents(archive, 20 * SIZE)
    require(digest(data) == ARCHIVE_SHA, "Wrong alpha.10 app archive")
    p = prior()
    selected = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r|gz") as bundle:
        for member in bundle:
            if member.name in (PREFIX + "/BUILD.json", PREFIX + "/bh"):
                key = member.name.split("/")[-1]
                require(key not in selected and member.isfile() and 0 < member.size <= p["alpha10_bytes"],
                        "Unexpected app member")
                with bundle.extractfile(member) as f:
                    selected[key] = f.read()
    meta, body = parse(selected["BUILD.json"]), selected["bh"]
    require(matches(meta, schema="bolt.distribution/1", build_revision=p["alpha10_revision"],
                    version=history.CURRENT, checker=p["alpha10_checker"], checkpoint=True)
            and matches(meta["executables"][LINUX], sha256=p["alpha10_sha256"], bytes=p["alpha10_bytes"])
            and len(body) == p["alpha10_bytes"] and digest(body) == p["alpha10_sha256"], "Wrong alpha.10 app")
    with target.open("xb") as stream:
        stream.write(body)
    require(sha(target) == p["alpha10_sha256"], "Copied app changed")
    target.chmod(0o500)


class Fixture(history.Fixture):
    """Reuse per-command checkout, journal and JSON stream guards from the earlier gate."""
    def __init__(self, root, archive, binary, builds, pins):
        self.root, self.old, self.new = root, root / "previous", root / "candidate"
        unpack_prior(archive, self.old)
        require(history.candidate(binary, self.new, builds) == pins["alpha11_sha256"]
                and self.new.stat().st_size == pins["alpha11_bytes"], "Wrong alpha.11 executable")
        self.project, self.home, self.cases, self.state = (root / n for n in ("working copy", "home", "checks", "state"))
        self.home.mkdir()
        self.project.mkdir()
        self.env = dict(HOME=str(self.home), XDG_STATE_HOME=str(self.home), TMPDIR=str(root),
                        PATH="", LANG="C.UTF-8", TERM="dumb")
        git = shutil.which("git", path=os.defpath)
        require(git, "System Git is required")

        def vcs(*args):
            env = dict(self.env, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1",
                       GIT_CEILING_DIRECTORIES=str(root), GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
            return subprocess.run([git, "-c", "core.hooksPath=/dev/null", "-c", "core.autocrlf=false", *args],
                                  env=env, cwd=self.project, input=b"", capture_output=True, timeout=8,
                                  check=True).stdout

        vcs("init", "--quiet", "--template=", "--initial-branch=main")
        source = self.project / "names.ts"
        source.write_bytes(b"// committed\n")
        source.chmod(0o644)
        vcs("add", "--", source.name)
        vcs("-c", "user.name=Bolt fixture", "-c", "user.email=test@example.invalid", "commit", "-qm", "Fixture")
        source.write_bytes(b"// staged\n")
        vcs("add", "--", source.name)
        source.write_bytes(ORIGINAL)
        (self.project / "draft.txt").write_bytes(b"untracked\n")
        require(vcs("show", "HEAD:names.ts") == b"// committed\n" and vcs("show", ":names.ts") == b"// staged\n",
                "Invalid Git fixture")
        self.cases.write_bytes(history.CONTRACT)
        self.original = tree(self.project), stamp(self.cases), tree(self.home)
        self.deadline = time.monotonic() + 90
        self.results, self.exports, self.claims = {}, {}, {}
        for exe, version in ((self.old, history.CURRENT), (self.new, VERSION)):
            result = self.invoke(exe, ["--version"])
            require(not result.returncode and not result.stderr and result.stdout == f"bh {version}\n".encode(),
                    "Unexpected binary version")

    def run(self, label, *args, **kwargs):
        rows = super().run(label, *args, **kwargs)
        if label.endswith((".verified.claims", ".verified.explain")):
            self.claims[label] = [row for row in history.claims(rows) if row["origin"] == "operator contract"]
        return rows


def checkpoint(f, audit):
    state = f.state
    name = "session-" + audit["session"] + ".bin"
    require(all(p.stat().st_mode & 0o777 == 0o600 for p in state.iterdir())
            and state.stat().st_mode & 0o777 == 0o700, "History must be private")
    return dict(audit=audit, checkpoint=contents(state / name).hex(),
                journals=[sha(state / (e["task"] + ".bolt")) for e in audit["entries"]])


def sessions(f, pins):
    old, new = f.old, f.new
    sid = f.run("create", old, "answered", ["session", "new"])[-1]["result"]["session"]
    scope = ["--file", "names.ts", "--contract", f.cases]
    fix = ["fix", "Use Gray", "--provider", "session", *scope, "--session", sid]
    partial = ["run", "Try Silver", "--provider", "session", "--file", "names.ts", "--session", sid]
    ask = ["ask", "Which line?", "--provider", "session", "--session", sid]
    silver = [*edit("r0", "Grey", "Silver"), dict(op="finish", answer="Unchecked.", refs=[])]
    receipts, rechecks = {}, {}
    checks = {old: pins["alpha10_checker"], new: pins["alpha11_checker"]}

    def propose(label, exe, status, args, actions, word, checks, edits):
        r = f.run(label, exe, status, args, actions, append=True)[-1]["receipt"]
        history.check_receipt(r, word, checks, len(actions), edits)
        return r

    def exchange(side, writer, reader, verified, draft):
        for r, word, grade in ((verified, b"Gray", "verified"), (draft, b"Silver", "failed")):
            tag = side + "." + r["status"]
            prepared = history.prepare(f, side, writer, r, word)
            folder = history.history(f, side, reader, r, word, prepared)
            receipts[tag] = parse(contents(folder / "receipt.json"))
            checked = history.recheck(f, tag, reader, scope, folder, r, grade, None)
            require(checked["checker"] == checks[reader], "Regrade used the wrong checker")
            rechecks[tag] = {k: checked[k] for k in ("task", "checker", "before", "after", "status")}

    wrong = propose("reject", old, "failed", [*fix, "--max-edits", "1"], edit("r0", "Grey", "Red"), b"Red", 2, 1)
    repair = propose("repair", old, "verified", [*fix, "--from", wrong["task"]], edit("r1", "Red", "Gray"),
                     b"Gray", 3, 2)
    draft = propose("ungraded", old, "partial", partial, silver, b"Silver", 0, 1)
    turns = [wrong, repair, draft]
    first = history.audit_session(f, "old_audit", old, turns)
    saved = [checkpoint(f, first)]
    exact(history.audit_session(f, "forward_audit", new, turns), first, "old checkpoint")
    exchange("forward", old, new, repair, draft)
    f.run("deny_candidate", new, "stale", ["check", *scope, "--candidate", repair["task"]])
    f.run("deny_from", new, "blocked", [*fix, "--from", wrong["task"]])
    turns.append(history.question(f, "forward", new, ask, turns))
    turns.append(propose("new_ungraded", new, "partial", partial, silver, b"Silver", 0, 1))
    turns.append(propose("new_fix", new, "verified", fix, edit("r0", "Grey", "Gray"), b"Gray", 2, 1))
    mixed = history.audit_session(f, "mixed_audit", new, turns)
    saved.append(checkpoint(f, mixed))

    # Only disposable copies see the old writer, torn frame or swapped task.
    original, before = f.state, tree(f.state)
    f.state = shutil.copytree(original, f.root / "rollback")
    exact(history.audit_session(f, "rollback_audit", old, turns), mixed, "mixed checkpoint")
    exchange("rollback", new, old, turns[-1], turns[-2])
    rollback = [*turns, history.question(f, "rollback", old, ask, turns)]
    final = history.audit_session(f, "rollback_append", old, rollback)
    exact(history.audit_session(f, "roundtrip", new, rollback), final, "rollback checkpoint")
    saved.append(checkpoint(f, final))
    require(all(matches(t, checker=checks[new if 4 <= i <= 6 else old], session=dict(id=sid, turn=i))
                for i, t in enumerate(rollback, 1)), "Mixed history order or checker")
    history.damage(f, original, turns, ask)
    require(tree(original) == before, "Original state changed during rollback")
    return dict(checkpoints=saved, receipts=receipts, claims=f.claims, exports=f.exports,
                rechecks=rechecks, outcomes=f.results)


def grade(checker, word=None):
    """Recount all three synthetic literals, including the rejected Silver proposal."""
    body = ORIGINAL if word is None else ORIGINAL.replace(b"Grey", word)
    rows = [dict(id=i, kind="return", value=body.count(literal.encode()), after=[])
            for i, (_, literal, _, _) in enumerate(history.CASES)]
    response = json.dumps(dict(error=None, line=None, rows=rows), separators=(",", ":")).encode()
    failed = word == b"Silver"
    index = 1 if failed else 0
    name, literal, before, after = history.CASES[index]
    example = dict(name=name, input=dict(path="names.ts", literal=literal), before=before, expected=after,
                   actual=rows[index]["value"], arguments_unchanged=True)
    return dict(revision=history.project(body), contract=history.contract_id(checker),
                check="exact literal counts only · no code execution", baseline=word is None,
                passed=2 if failed else 3, total=3, skips=0, failures=[name] if failed else [], example=example,
                observed_digest=framed("bolt.observations/1", response))


def check_history(data, pins):
    # Independently recompute the BHS1 digest from the actual checkpoint bytes.
    # A correct digest alone doesn't ensure that a previously bound turn stayed put.
    exact(data["outcomes"], history.expected_outcomes(), "session command inventory")
    require(len(data["checkpoints"]) == 3, "Missing checkpoint")
    sid = data["checkpoints"][0]["audit"]["session"]
    require(ID.fullmatch(sid), "Invalid session")
    prefix, context, journals = b"", None, []
    for item, count, status in zip(data["checkpoints"], (3, 6, 7), ("partial", "verified", "answered")):
        body = bytes.fromhex(item["checkpoint"])
        tail = body[72:]
        n = count.to_bytes(4, "little")
        key = body[8:40]
        seal = digest(b"bolt.session-list/1BHS1" + sid.encode() + key + tail + n)
        require(body[:8] == b"BHS1" + n and len(tail) == count * 48 and tail.startswith(prefix)
                and body[40:72].hex() == seal and context in (None, key), "Changed session checkpoint")
        ids = [tail[i:i+16].hex() for i in range(0, len(tail), 48)]
        checksums = item["journals"]
        require(len(set(ids)) == len(set(checksums)) == len(checksums) == count
                and all(history.HEX.fullmatch(h) for h in checksums)
                and checksums[:len(journals)] == journals, "Reused or changed journal")
        audit = dict(schema="bolt.session/1", session=sid, turns=count, latest=ids[-1], recorded=status,
                     context_restored=False, journals_checked=count, replay="all", more=False, through=count,
                     entries=[dict(turn=i, task=t) for i, t in enumerate(ids, 1)], **history.INERT)
        exact(item, dict(checkpoint=body.hex(), journals=checksums, audit=audit), "checkpoint audit")
        prefix, context, journals = tail, key, checksums

    # The synthetic public receipts are included so a new audit can reconstruct
    # each seal and match every stale claim to the exact recorded observation.
    claims, exports, rechecks = {}, {}, {}
    used = set(ids)
    for side, version, turn in (("forward", 10, 2), ("rollback", 11, 6)):
        checker = pins[f"alpha{version}_checker"]
        reader = pins["alpha11_checker" if version == 10 else "alpha10_checker"]
        for status, word, position in (("verified", b"Gray", turn), ("partial", b"Silver", 3 if version == 10 else 5)):
            tag = side + "." + status
            r = data["receipts"][tag]
            verified = status == "verified"
            repair = verified and version == 10
            require(matches(r, schema="bolt.receipt/1", task=ids[position-1], checker=checker, status=status,
                            exit=history.STATUS[status], history="journal", host_changes=False, unresolved_effects=[],
                            intent="fix" if verified else "run", runner=None, review="pending")
                    and matches(r["usage"], api_key_calls=0, codex_invocations=0, chatgpt_requests=0, guest_attempts=0)
                    and not {"mcp_requests", "local_requests"}.intersection(r["usage"]),
                    "Unexpected public receipt")
            task = data["rechecks"][tag]["task"]
            require(ID.fullmatch(task) and task not in used, "Reused task during regrade")
            used.add(task)
            rechecks[tag] = dict(task=task, checker=reader, before=grade(reader), after=grade(reader, word),
                                 status="verified" if verified else "failed")
            exact(r["session"], dict(id=sid, turn=position), "receipt session")
            exact(r["scope"], [dict(bytes=len(ORIGINAL), create=False, editable=True, path="names.ts")], "scope")
            if repair:
                require(matches(r["parent"], task=ids[0], status="failed", revision=history.expect_patch(b"Red")["candidate"]),
                        "Missing repair lineage")
            else:
                require(r["parent"] is None, "Unexpected repair lineage")
            history.check_receipt(r, word, 3 if repair else 2 if verified else 0, 2 if verified else 3, 2 if repair else 1)
            base, diff, proof = history.pretty([history.manifest(ORIGINAL)]), history.diff(word), history.pretty(r)
            exports[tag] = dict(status=status, base_sha256=digest(base), patch_sha256=digest(diff),
                                receipt_sha256=digest(proof), seal=framed("bolt.export/1", base, diff, proof),
                                **history.expect_patch(word))
            if verified:
                expected = []
                for phase, field, changed in (("baseline", "before", None), ("candidate", "after", word)):
                    record = grade(checker, changed)
                    exact(r[field], record, "literal count")
                    for i, (name, _, before, after) in enumerate(history.CASES, 1):
                        expected.append(dict(id=f"{phase}.{i}", criterion=name, origin="operator contract",
                                             verifier="host literal count", scope=record["revision"], state="supported",
                                             evidence_refs=[record["observed_digest"]], preserve=before == after,
                                             inputs=[r["contract"], checker, r["base"]]))
                claims[tag + ".claims"] = expected
                claims[tag + ".explain"] = [dict(row, state="stale") for row in expected]
    require(set(data["receipts"]) == set(exports), "Unknown receipt")
    exact(data["exports"], exports, "export proof or completion seal")
    exact(data["claims"], claims, "historical claim evidence")
    exact(data["rechecks"], rechecks, "independent regrade")


PRIVATE = (
    ("folder1/rate.py", "other/rate.py", "RATE = 40\n", "RATE = 60\n", "@@ -1 +1 @@\n-RATE = 40\n+RATE = 60\n"),
    ("project/total.py", "project/total.py", "from folder1.rate import RATE\nprint('result', RATE + 2)\n",
     "from folder1.rate import RATE\nprint('result', RATE + 3)\n",
     "@@ -1,2 +1,2 @@\n from folder1.rate import RATE\n-print('result', RATE + 2)\n+print('result', RATE + 3)\n"),
)


def private_manifest(name, source):
    content = framed("bolt.file/1", source.encode())
    revision = framed("bolt.working/1", name.encode(), b"file", (0o600).to_bytes(4, "big"), content.encode())
    return dict(present=True, path=name, bytes=len(source.encode()), mode=0o600, content=content, revision=revision)


def check_private(row, checker):
    task, root = row["task"], row["root"]
    require(ID.fullmatch(task) and history.HEX.fullmatch(row["journal_sha256"])
            and re.fullmatch("/tmp/bolt-sandbox-[a-z0-9_]{8}", root), "Wrong sandbox fixture")
    changes, diff = [], ""
    for i, (name, path, before, after, hunk) in enumerate(PRIVATE):
        seal = row["review"]["changes"][i]["seal"]
        require(history.HEX.fullmatch(seal), "Invalid sandbox source seal")
        part = f"--- a/{name}\n+++ b/{name}\n" + hunk
        diff += part
        changes.append(dict(path=root + "/" + path, name=name, seal=seal, patch_bytes=len(part),
                            before=private_manifest(name, before), after=private_manifest(name, after)))

    # Keep Rust field order in the typed report. The JSON event itself has sorted keys.
    payload = dict(changes=changes, patch=diff, edits=1, runs=[])
    report = framed("bolt.sandbox.private/1", json.dumps(payload, separators=(",", ":")).encode())
    recovery = row["recovery"]
    base = framed("bolt.project/1", b"[]")
    steps = [dict(kind="start")]
    effects = set()
    for i in range(5):
        effect = recovery["events"][2*i + 1]["effect"]
        require(ID.fullmatch(effect) and effect not in effects, "Reused local effect")
        effects.add(effect)
        steps.extend((dict(kind="intent", operation="local", effect=effect), dict(kind="settled", effect=effect)))
    steps.extend((dict(kind="prepared"), dict(kind="delivery")))
    ledger = dict(schema="bolt.recovery/1", task=task, revision=base, state="complete", recorded="partial",
                  launcher=None, pending=None, more=False, through=len(steps), watermark=len(steps),
                  events=[dict(item, sequence=i, revision=base) for i, item in enumerate(steps, 1)], **history.INERT)
    expected = dict(task=task, root=root, checker=checker, journal_sha256=row["journal_sha256"], recovery=ledger,
                    operations=["inspect", "inspect", "change", "inspect", "finish"], patch=diff,
                    review=dict(changes=changes, digest=report, verified=False),
                    sandboxed=dict(changed_files=2, digest=report, guest_attempts=0, patch_bytes=len(diff),
                                   prior=None, private_edits=1, script_exits=[], verified=False),
                    reader_status="partial", reader_reasons=["partial", "stale"], reader_export="stale",
                    host_changes=False, checks=0, downgrade_view_blocked=True, downgrade_export_blocked=True)
    exact(row, expected, "private draft or recovery ledger")


def sandbox(author, reader):
    # The canned peer speaks over a private Unix socket. Its only operations
    # here are inspect, change and finish. The reader never receives its key.
    import check_sandbox as fixture

    def exercise(root, env):
        project, other, state = root / "project", root / "other", root / "state"
        for _, path, source, _, _ in PRIVATE:
            require((root / path).read_bytes() == source.encode(), "Wrong private input")
            (root / path).chmod(0o600)
        sources = tree(project), tree(other)
        denied = root / "refused"
        with fixture.terminal(author, root, env) as chat:
            fixture.authorize(chat, "s")
            chat.prompt("Adjust both", None, "Two private edits ready.")
            chat.prompt("/review", None, "+RATE = 60")
            fixture.authorize(chat, "r")
            chat.prompt(f"/export {denied}", None, "Choose Sandboxed")
            screen = fixture.lines(chat.step(b"\x15/view ../other/rate.py\r", fixture.START))
            require("Blocked Choose an eligible source path inside this project." in screen
                    and "RATE =" not in str(screen) and not denied.exists(), "Sandbox grant survived downgrade")
        journal, = state.glob("*.bolt")
        task = journal.stem
        require(ID.fullmatch(task) and journal.stat().st_mode & 0o777 == 0o600, "Unexpected private journal")
        before = tree(state)
        copy = shutil.copytree(state, root / "private-copy")
        saved = tree(copy)

        def inspect(exe, store, *args):
            result = subprocess.run([exe, "--state", store, "--json", *args], cwd=project, capture_output=True,
                                    env=dict(HOME=str(root), PATH="", TERM="dumb"), input=b"", timeout=8)
            rows = [parse(line) for line in result.stdout.splitlines()]
            require(not result.stderr and result.stdout.endswith(b"\n") and rows and all(
                matches(e, schema="bolt.event/1", seq=i) and (e["event"] == "terminal") == (i == len(rows))
                for i, e in enumerate(rows, 1)) and result.returncode == history.STATUS[rows[-1]["status"]]
                and matches(rows[-1], exit=result.returncode), "Invalid sandbox replay stream")
            return rows

        original = inspect(author, state, "explain", task)
        replay = inspect(reader, copy, "explain", task)
        receipt = original[-1]["receipt"]
        observed = replay[-1]["receipt"]
        require(matches(receipt, schema="bolt.receipt/1", task=task, provider="local", history="journal",
                        intent="chat", status="partial", exit=5, host_changes=False, contract=None, before=None,
                        after=None, unresolved_effects=[], candidate=None, patch_bytes=0)
                and matches(receipt["local"], fixture=True)
                and matches(receipt["usage"], local_requests=5, decisions=5, checks=0, edits=1, guest_attempts=0,
                            api_key_calls=0, codex_invocations=0, chatgpt_requests=0)
                and matches(original[-1], task=task, status="partial") and matches(replay[-1], task=task, status="partial"),
                "Unexpected private draft")
        exact(observed, dict(receipt, reasons=[*receipt["reasons"], STALE]), "sandbox reader projection")
        require(patch(original) == patch(replay), "Private diff changed")
        review, = [e["data"] for e in replay if e.get("operation") == "sandbox_review"]
        exact([e["data"] for e in original if e.get("operation") == "sandbox_review"], [review], "private review")
        ledger, = inspect(reader, copy, "recover", task)
        exact(inspect(author, state, "recover", task), [ledger], "private history")
        export, = inspect(reader, copy, "export", task, "--out", denied, "--unverified")
        require(matches(ledger, status="answered") and matches(export, task=task, status="stale")
                and not denied.exists() and tree(state) == before and tree(copy) == saved
                and (tree(project), tree(other)) == sources, "Replay touched a private result or source")
        return dict(task=task, root=str(root), checker=receipt["checker"], journal_sha256=sha(journal),
                    recovery=ledger["result"], operations=[r["operation"] for r in fixture.records(root)],
                    patch=patch(replay).decode(), review=review, sandboxed=receipt["sandboxed"],
                    reader_status=observed["status"], reader_reasons=[r["status"] for r in observed["reasons"]],
                    reader_export=export["status"], host_changes=observed["host_changes"],
                    checks=observed["usage"]["checks"], downgrade_view_blocked=True, downgrade_export_blocked=True)

    with tempfile.TemporaryDirectory(prefix="bolt-sandbox-", dir="/tmp") as directory:
        root = Path(directory)
        for _, path, source, _, _ in PRIVATE:
            (root / path).parent.mkdir()
            (root / path).write_bytes(source.encode())
        env = dict(PATH="", HOME=directory, TMPDIR=directory, LANG="C.UTF-8",
                   TERM="xterm-256color", BOLT_LOCAL_SECRET=secrets.token_hex(32))
        args = [sys.executable, "-ISB", fixture.HERE, "--fixture", root / "model"]
        with subprocess.Popen(args, cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as peer:
            try:
                require(select.select([peer.stdout], [], [], 45)[0]
                        and peer.stdout.readline().strip() == os.fsencode(root / "model/profile.json"),
                        "Synthetic peer did not start")
                return exercise(root, env)
            finally:
                peer.terminate()
                peer.wait(timeout=8)


def report(pins, data):
    require(pins["alpha10_checker"] != pins["alpha11_checker"], "Expected different checkers")
    check_history(data, pins)
    drafts = data["sandboxed"]
    require(set(drafts) == {"forward", "rollback"} and drafts["forward"]["task"] != drafts["rollback"]["task"],
            "Expected two independent private drafts")
    check_private(drafts["forward"], pins["alpha10_checker"])
    check_private(drafts["rollback"], pins["alpha11_checker"])
    fields = ("checkpoints", "receipts", "claims", "exports", "outcomes", "rechecks", "sandboxed")
    checked = dict(schema="bolt.upgrade/2", platform=LINUX, **pins, **{k: data[k] for k in fields},
                   route="scripted-session-and-canned-local-peer", inference=False, guest_runs=0,
                   checkout_unchanged=True, original_journals_unchanged=True, grants_restored=0, effects_replayed=0,
                   verified_claims_made_stale_per_direction=6, mixed_turns=6, rollback_copy_turns=7,
                   production_ready=False)
    return dict(checked, capture_sha256=digest(canonical(checked)))


def audit(path=REPORT, builds=None):
    """Verify a capture against trusted release pins without executing either app."""
    try:
        saved = parse(contents(path))
        result = report(inputs(BUILDS if builds is None else builds), saved)
        exact(saved, result, "report, inputs or driver")
        return result
    except (AttributeError, KeyError, IndexError, TypeError, RecursionError) as error:
        raise ValueError("Malformed upgrade evidence") from error


def capture(binary, builds, archive=ARCHIVE):
    require(platform.system() == "Linux" and platform.machine() == "x86_64", "Requires Linux x86-64")
    require("BOLT_MANAGED_POLICY" not in os.environ, "Use a dedicated unmanaged test environment")
    pins = inputs(builds)
    with tempfile.TemporaryDirectory(prefix="bolt-upgrade11-", dir="/tmp") as directory:
        f = Fixture(Path(directory), archive, binary, builds, pins)
        data = sessions(f, pins)
        data["sandboxed"] = dict(forward=sandbox(f.old, f.new), rollback=sandbox(f.new, f.old))
        require(sha(f.old) == pins["alpha10_sha256"] and sha(f.new) == pins["alpha11_sha256"],
                "Executable changed")
    exact(inputs(builds), pins, "capture inputs")
    return report(pins, data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="operation", required=True)
    run = subs.add_parser("run", help="Run in disposable workspaces with no model or project commands")
    run.add_argument("binary", type=Path, help="Pinned Linux x86-64 alpha.11 executable")
    run.add_argument("--archive", type=Path, default=ARCHIVE, help="Pinned alpha.10 Linux x86-64 app")
    run.add_argument("--out", type=Path, required=True, help="New JSON report destination")
    check = subs.add_parser("audit", help="Verify the recorded evidence without running Bolt")
    check.add_argument("report", nargs="?", type=Path, default=REPORT)
    for command in (run, check):
        command.add_argument("--builds", type=Path, default=BUILDS, help="Reviewed alpha.11 builds.jsonl")
    args = parser.parse_args()
    if args.operation == "run":
        if os.path.lexists(args.out):
            parser.error("Choose a new report destination")
        result = capture(args.binary, args.builds, args.archive)
        with args.out.open("x", encoding="utf-8") as output:
            print(json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False), file=output)
        path = args.out
    else:
        path = args.report
    result = audit(path, args.builds)
    print(json.dumps(dict(command=args.operation, capture_sha256=result["capture_sha256"],
                          controller=result["alpha11_revision"], outcomes=len(result["outcomes"]),
                          exports=len(result["exports"]), sandboxed=len(result["sandboxed"])), sort_keys=True))


if __name__ == "__main__":
    main()
