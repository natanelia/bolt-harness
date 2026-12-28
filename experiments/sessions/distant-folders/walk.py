#!/usr/bin/env python3
"""One real Bolt terminal, three generated branches and an authenticated offline peer."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import difflib
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import secrets
import select
import socket
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "access-churn"))
from protocol import BINARY, CHECKER, ENVELOPE, ROOT, Witness, case, check, encode, peer
from check_sandbox_session import audit


@dataclass(frozen=True)
class Source:
    alias: str
    name: str
    key: str
    old: int
    new: int
    first: str
    later: str

    def spelling(self, root, *, again=False, folder=False):
        style = self.later if again else self.first
        path = Path(self.name)
        if folder:
            path = path.parent
        address = {"absolute": root/path, "home": Path("~")/Path(*path.parts[1:]),
                   "relative": Path("../..")/path}[style]
        return '@"'+str(address)+'"' if " " in str(address) else "@"+str(address)

    def line(self, edited):
        return f"{self.key} = {self.new if edited else self.old}\n"

    def body(self, edited):
        return "# preserve this header\n"+self.line(edited)+"# preserve this footer\n"

    def diff(self):
        return "".join(difflib.unified_diff(self.body(False).splitlines(True),
                       self.body(True).splitlines(True), "a/"+self.alias, "b/"+self.alias))

    def manifest(self, edited):
        text = self.body(edited).encode()
        content = case.digest("bolt.file/1", text)
        revision = case.digest("bolt.working/1", self.alias.encode(), b"file",
                               (0o600).to_bytes(4, "big"), content.encode())
        return dict(present=True, path=self.alias, bytes=len(text), mode=0o600,
                    content=content, revision=revision)


SOURCES = (
    Source("folder1/rules.py", "archive/north/pricing/src/rules.py", "PRICE", 11, 12, "absolute", "relative"),
    Source("folder2/rules.py", "home/Shared Rules/delivery/src/rules.py", "FEE", 21, 22, "home", "absolute"),
    Source("folder3/rules.py", "services/west/stock/src/rules.py", "STOCK", 31, 32, "relative", "absolute"),
)
PATCH = "".join(src.diff() for src in SOURCES)
PROJECT = "LOCAL = 99\n"
PHASES = ("edit", "follow", "narrow", "fresh")
RESPONSES = dict(edit="Private copies updated.", follow="Draft values are 12, 22 and 32.",
                 narrow="Project value is 99.", fresh="Disk values are 11, 21 and 31.")
OPERATIONS = dict(edit=["change", "finish"], follow=["finish"], narrow=["inspect", "finish"],
                  fresh=["finish"])


def order(phase):
    return SOURCES[::-1] if phase == "follow" else SOURCES


def question(root, phase):
    if phase == "narrow":
        return "What is the project value?"
    lead = dict(edit="Increase each by one", follow="Compare my draft", fresh="Check disk")[phase]
    return lead+" "+" ".join(s.spelling(root, again=phase == "follow")+":2" for s in order(phase))


def narrow(ctx):
    data = json.dumps(ctx)
    check(all(marker not in data for marker in ("../", "Shared Rules", "archive/north", "services/west",
              "folder1", "folder2", "folder3", "Private copies", "Draft values", *(s.key for s in SOURCES))),
          "private context survived downgrade")
    if not ctx["recent"]:
        return case.read("rules.py")
    item, = ctx["recent"]
    check(item["result"]["text"] == PROJECT, "wrong project source")
    return case.reply(RESPONSES["narrow"], item["result"]["span"])


class Script(Witness):
    def serve(self, phase):
        self.phase = phase
        self.operations = []
        for _ in OPERATIONS[phase]:
            with self.listener.accept()[0] as conn:
                check(peer.exchange(conn, self.profile, self.key, None, self), "incomplete dispatch")
        check(self.operations == OPERATIONS[phase], "unexpected operation sequence")

    def infer(self, request, checkpoint, pid, profile, key):
        check(self.pid == pid and self.profile == profile and self.key == key, "wrong peer")
        ctx = self.envelope(request)
        phase = self.phase
        edit = phase == "edit"
        access = dict(live=phase != "narrow", host_commands=False, project_edits=False)
        if phase != "narrow":
            access.update(sandboxed=True, private_edits=edit)
            check(ctx["project"] == str(self.root/"apps/project"), "project anchor moved")
        check(ctx["goal"] == question(self.root, phase) and ctx["permissions"] == access
              and ctx["mode"] == ("chat" if edit else "ask") and self.prefix == ENVELOPE,
              "permission or model envelope mismatch")
        action = narrow(ctx) if phase == "narrow" else self.selected(ctx, phase)
        self.operations.append(action["op"])
        self.calls += 1
        return dict(input_tokens=100, output_tokens=4, cached_input_tokens=0, action=action)

    def selected(self, ctx, phase):
        recent = ctx["recent"]
        check(recent[0]["op"] == "inspect", "no developer references")
        if len(recent) == 2:
            check(phase == "edit" and recent[1]["op"] == "change" and ctx["base"] == "r1"
                  and sorted(recent[1]["result"]["changed"]) == [s.alias for s in SOURCES],
                  "incomplete private batch")
            return case.reply(RESPONSES[phase])
        check(len(recent) == 1 and "preserve this" not in json.dumps(ctx), "excess inspection")
        entries = recent[0]["result"]["ranges"]
        spans = []
        changes = []
        for item, src in zip(entries, order(phase), strict=True):
            check(item["path"] == str(self.root/src.name) and item["text"] == src.line(phase == "follow")
                  and item["start"] == item["end"] == 2 and item["span"] not in spans
                  and item["editable"] is (phase == "edit"), "wrong selected line or authority")
            spans.append(item["span"])
            changes.append(dict(span=item["span"], old=str(src.old), new=str(src.new)))
        if phase == "edit":
            return dict(op="change", base=ctx["base"], edits=changes)
        return case.reply(RESPONSES[phase], *spans)


def expected_manifest(root, task, digest, reviewed):
    check(len(reviewed) == len(SOURCES), "unexpected change count")
    ordered = []
    for src, change in zip(SOURCES, reviewed, strict=True):
        check(re.fullmatch("[a-f0-9]{64}", change["seal"]), "invalid reviewed file seal")
        expected = dict(path=str(root/src.name), name=src.alias, seal=change["seal"],
                        patch_bytes=len(src.diff().encode()), before=src.manifest(False), after=src.manifest(True))
        check(encode(change) == encode(expected), "incorrect path, mode, or file identity")
        ordered.append(expected)
    # Serde hashes the private report in Rust declaration order, including the
    # three source seals from the receipt. The exported JSON uses sorted keys.
    report = dict(changes=ordered, patch=PATCH, edits=1, runs=[])
    wire = json.dumps(report, ensure_ascii=False, separators=(",", ":")).encode()
    check(digest == case.digest("bolt.sandbox.private/1", wire), "wrong reviewed report identity")
    return dict(schema="bolt.sandbox.export/1", task=task, verified=False, host_changes=False,
                paths="private copies", changes=reviewed, patch_digest=case.digest("bolt.patch/1", encode(PATCH)),
                report_digest=digest)


def check_package(dest, root, task, digest, reviewed, preview, complete):
    check({f.name for f in dest.iterdir()} == {"COMPLETE", "change.patch", "sandbox.json"}
          and all(not f.is_symlink() and f.is_file() for f in dest.iterdir()), "unexpected export files")
    patch = (dest/"change.patch").read_bytes()
    data = (dest/"sandbox.json").read_bytes()
    seal = case.digest("bolt.sandbox.export/1", patch, data).encode()
    check((dest/"COMPLETE").read_bytes() == seal and seal in preview and seal in complete
          and os.fsencode(dest) in preview, "preview, approval and exported seal differ")
    check(patch == PATCH.encode(), "exported diff changed")
    check(encode(peer.strict_object(data)) == encode(expected_manifest(root, task, digest, reviewed)),
          "export lost reviewed identity or original paths")


def originals(root):
    pinned = []
    for folder in ("archive", "home", "services", "apps/project"):
        for p in sorted((root/folder).rglob("*")):
            info = p.lstat()
            check(not p.is_symlink() and (p.is_file() or p.is_dir()), "unexpected file type")
            pinned.append((p, info.st_ino, info.st_mode, info.st_mtime_ns, info.st_ctime_ns,
                           p.read_bytes() if p.is_file() else None))
    return pinned


def inspect_receipt(result, root, sid, turn, task, phase, draft):
    rc, row, events = result
    edit, sandbox = phase == "edit", phase != "narrow"
    status, code = ("partial", 5) if edit else ("answered", 0)
    expected = dict(schema="bolt.receipt/1", status=status, exit=code, task=task,
                    session=dict(id=sid, turn=turn), provider="local", checker=CHECKER, host_changes=False,
                    unresolved_effects=[], guest_profile=None, runner=None, answer=RESPONSES[phase])
    check(all(encode(row[k]) == encode(v) for k, v in expected.items()) and rc == code
          and not row.get("host_commands") and all(e["task"] == task and e["seq"] == n
              and (e["event"] == "terminal") == (n == len(events)) for n, e in enumerate(events, 1)),
          "unexpected terminal receipt")
    usage = row["usage"]
    calls = len(OPERATIONS[phase])
    check(usage["local_requests"] == usage["reported_turns"] == usage["decisions"] == calls
          and not any(usage[k] for k in ("codex_invocations", "chatgpt_requests", "api_key_calls",
                                         "guest_attempts", "checks", "invalid_actions"))
          and usage["edits"] == int(edit), "wrong accounting or action")
    if sandbox:
        box = row["sandboxed"]
        prior = dict(task=draft[0], digest=draft[1]) if phase == "follow" else None
        check(box["prior"] == prior and box["private_edits"] == int(edit)
              and box["verified"] is False and not box["guest_attempts"] and not box["script_exits"]
              and box["changed_files"] == (3 if edit else 0)
              and box["patch_bytes"] == (len(PATCH) if edit else 0), "wrong private lineage")
    refs = row["references"]
    if edit:
        patch, = [e for e in events if e["event"] == "patch"]
        review, = [e["data"] for e in events if e.get("operation") == "sandbox_review"]
        check(not refs and patch["part"] == PATCH and review["digest"] == box["digest"]
              and review["verified"] is False, "review and receipt disagree")
        expected_manifest(root, task, box["digest"], review["changes"])
        return task, box["digest"], review["changes"]
    if sandbox:
        check(len(refs) == len(SOURCES), "missing references")
        for src in SOURCES:
            ref, = [r for r in refs if r["path"] == str(root/src.name)]
            text = src.line(phase == "follow").encode()
            check(ref["sandboxed"] and ref["line"] == 2 and ref["content"] == case.digest("bolt.span/1", text),
                  "citation bound to wrong source")
    else:
        ref, = refs
        check("sandboxed" not in row and ref["path"] == "rules.py"
              and ref["content"] == case.digest("bolt.span/1", PROJECT.encode()), "project answer escaped")
    return draft


def chat_session(binary, root, env, listener, profile, key):
    apps = root/"apps"
    state = apps/"state"
    original = originals(root)
    turns = []
    observed = []
    sid = draft = None
    with case.terminal(binary, apps, env, "--session", "new") as chat, ThreadPoolExecutor(1) as pool:
        script = Script(root, listener, profile, key, chat.child.pid)

        def unchanged():
            check(originals(root) == original, "original files changed")
            check(not select.select([listener], [], [], 0)[0], "unexpected peer request")
            check({p.stem for p in state.glob("*.bolt")} == set(turns), "unexpected task")

        def submit(line):
            data = chat.step(b"\x15"+line.encode()+b"\r", case.START)
            return "\n".join(case.lines(data.rpartition(case.START)[0]))

        def local(line, *expected, forbidden=()):
            output = submit(line)
            check(expected and all(item in output for item in expected) and not any(item in output for item in forbidden),
                  "wrong local result for "+line.split()[0])
            unchanged()

        def browse(edited):
            for src in SOURCES:
                body = src.line(False).strip()
                hidden = ("preserve this", src.line(True).strip(), PROJECT.strip())
                local("/view "+src.spelling(root)+":2", body, "On disk" if edited else body, forbidden=hidden)
                local("/find "+src.spelling(root, folder=True)+" "+src.key,
                      body, "rules.py:2", "1 match", forbidden=hidden)

        def send(phase):
            nonlocal sid, draft
            query = ("" if phase == "edit" else "/ask ")+question(root, phase)
            pending = pool.submit(script.serve, phase)
            output = submit(query)
            pending.result(timeout=6)
            check(RESPONSES[phase] in output, "missing rendered answer")
            task, = {p.stem for p in state.glob("*.bolt")} - set(turns)
            turns.append(task)
            result = case.receipt(binary, apps, task)
            sid = sid or result[1]["session"]["id"]
            draft = inspect_receipt(result, root, sid, len(turns), task, phase, draft)
            observed.append(dict(phase=phase, operations=script.operations,
                                 status=result[1]["status"], exit=result[0]))
            unchanged()

        case.authorize(chat, "s")
        browse(False)
        local('/find @"~/Shared Rules/delivery/src"FEE', "Use a folder and search term", forbidden=("FEE = ",))
        local('/view @"~/Shared Rules/delivery/src/rules.py:2"', "Use /view", forbidden=("FEE = ",))
        send("edit")
        browse(True)
        send("follow")
        review = [s.alias for s in SOURCES] + ["+"+s.line(True).strip() for s in SOURCES]
        local("/review "+draft[0], *review)
        blocked = (root/SOURCES[0].name).parent/"out"
        local("/export "+str(blocked), "outside")
        check(not blocked.exists(), "export inside an original source folder")
        dest = root/"review"
        local("/review "+draft[0], *review)
        request = b"\x15/export "+os.fsencode(dest)+b"\r"
        check(os.write(chat.fd, request) == len(request), "incomplete export request")
        preview = case.receive(chat.fd, b"Pasting is disabled.")
        code, = re.findall(rb"Type ([0-9a-f]{8}) and press Enter", preview)
        check(b"private diff" in preview and not dest.exists()
              and all(item.encode() in preview for item in review), "unapproved or incomplete export")
        case.type_code(chat.child, chat.fd, code)
        done = chat.step(b"", case.START)
        check(b"Exported private diff" in done, "no completed export")
        check_package(dest, root, *draft, preview, done)
        unchanged()

        case.authorize(chat, "r")
        for src in SOURCES:
            forbidden = (src.line(False).strip(), src.line(True).strip(), "preserve this", PROJECT.strip())
            local("/view "+src.spelling(root)+":2", "Blocked", forbidden=forbidden)
            local("/find "+src.spelling(root, folder=True)+" "+src.key, "Choose Sandboxed", forbidden=forbidden)
        refused = root/"refused"
        local("/export "+str(refused), "Choose Sandboxed")
        check(not refused.exists(), "reused export authorization")
        send("narrow")
        case.authorize(chat, "s")
        send("fresh")
        check(script.calls == sum(map(len, OPERATIONS.values())), "extra dispatch")
    checked = audit(binary, apps, sid, turns)
    check(checked == len(PHASES), "incomplete session audit")
    unchanged()
    return dict(turns=observed, audited=checked, synthetic_requests=script.calls,
                static_envelope=script.prefix, originals_unchanged=True)


def report():
    paths = [HERE/"walk.py", HERE.parent/"access-churn/protocol.py", ROOT/"integrations/local/peer.py",
             *(ROOT/"scripts"/(name+".py") for name in ("check_chat", "check_chat_export",
               "check_conversation", "check_evidence", "check_sandbox", "check_sandbox_session", "check_statusline"))]
    return dict(schema="bolt.distant-folders/1", binary=BINARY, checker=CHECKER, static_envelope=ENVELOPE,
                drivers={str(p.relative_to(ROOT)): case.sha(p) for p in paths},
                host="Linux x86_64", synthetic_peer=True, real_inference=False, sessions=1,
                synthetic_requests=6, audited=4,
                local=dict(views=6, finds=6, malformed_quotes_rejected=2, model_requests=0),
                turns=[dict(phase=k, operations=OPERATIONS[k], status="partial" if k == "edit" else "answered",
                            exit=5 if k == "edit" else 0) for k in PHASES],
                files=[dict(source=s.name, copy=s.alias, first=s.first, follow=s.later,
                            before=s.line(False).strip(), private=s.line(True).strip()) for s in SOURCES],
                access=["Sandboxed", "Read only", "Sandboxed"], private_batches=1, verified=False,
                export=dict(package_seal_checked=True, reviewed_identity_checked=True, original_paths_checked=True,
                            patch_bytes=len(PATCH.encode()), patch_sha256=hashlib.sha256(PATCH.encode()).hexdigest(),
                            source_destination_refused=True, downgrade_refused=True),
                downgrade=dict(views_withheld=3, finds_refused=3, sibling_context=False),
                regrant="disk", originals_unchanged=True, host_commands=0, guest_attempts=0)


def run(binary):
    check(platform.system() == "Linux" and platform.machine() == "x86_64"
          and os.sched_getaffinity(0) == {4} and os.getpriority(os.PRIO_PROCESS, 0) == 10,
          "use taskset -c 4 nice -n 10 on Linux x86-64")
    binary = binary.resolve(strict=True)
    check(case.sha(binary) == BINARY, "wrong alpha.11 executable")
    expected = report()
    os.umask(0o077)
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="bf-") as tmp, socket.socket(socket.AF_UNIX) as listener:
        root = Path(tmp)
        apps = root/"apps"
        (apps/"project").mkdir(parents=True)
        (apps/"project/rules.py").write_text(PROJECT)
        (apps/"model").mkdir()
        for src in SOURCES:
            path = root/src.name
            path.parent.mkdir(parents=True)
            path.write_text(src.body(False))
        key = secrets.token_bytes(32)
        env = dict(HOME=str(root/"home"), XDG_STATE_HOME=str(apps/"preferences"), PATH="", LANG="C.UTF-8", TERM="xterm-256color",
                   BOLT_LOCAL_SECRET=key.hex())
        profile = dict(schema="bolt.local/1", model_sha256=peer.FIXTURE, memory_mib=128,
                       socket=str(apps/"model/peer.sock"), reuse_prefix=True)
        listener.bind(profile["socket"])
        listener.settimeout(5)
        listener.listen(1)
        (apps/"model/profile.json").write_bytes(encode(profile))
        observations = chat_session(binary, root, env, listener, profile, key)
    check(not root.exists() and report() == expected and case.sha(binary) == BINARY, "cleanup or input change")
    result = expected | observations
    check(result == expected and tmp.encode() not in encode(result), "evidence mismatch")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--run", type=Path, metavar="BINARY")
    group.add_argument("--check", type=Path, metavar="REPORT")
    args = parser.parse_args()
    if args.run:
        print(json.dumps(run(args.run), indent=2, sort_keys=True))
    else:
        with args.check.open("rb") as stream:
            data = stream.read(16385)
        check(len(data) <= 16384 and encode(peer.strict_object(data)) == encode(report()), "report mismatch")
        print("Report matches the fixture and driver identities. Live checks require --run.")
