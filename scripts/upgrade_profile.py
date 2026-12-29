"""Reusable bindings for a previous Linux app and a new checkpoint controller.

Keep profile selection in the release-specific caller. Only capture unpacks
the pinned app, copies an executable or starts any subprocess.
"""
from dataclasses import dataclass
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import time

import audit_platforms
import check_upgrade10 as history
import check_upgrade11 as prior
import package
import release_bundle
from check_cross_journal import ORIGINAL, matches, require, sha
from check_upgrade10 import LINUX, SIZE, canonical, contents, digest, parse, stamp, tree


@dataclass(frozen=True)
class Controller:
    version: str
    revision: str
    executable: str
    archive: str
    folder: Path

    @classmethod
    def pinned(cls, release):
        return cls(release.VERSION, release.CONTROLLER, release.EXECUTABLE, release.INPUTS, release.LAB)

    def read(self, builds):
        """Reconstruct the checker without trusting paths or metadata supplied by a trial."""
        data = contents(builds)
        header, *rows = [parse(line) for line in data.splitlines()]
        linux, = [row for row in rows if row["label"] == LINUX]
        revision = history.build(data, linux["bytes"], self.executable)
        audit_platforms.check_row(linux)
        raw = contents(self.folder / "inputs.json.gz", 2 * SIZE)
        require(revision == self.revision and digest(raw) == self.archive,
                "Build or source archive differs from " + self.version)
        saved = release_bundle.decode_inputs(raw)
        source = {k: v.encode() for k, v in saved["source"].items()}
        require(saved["controller"] == revision and package.package_version(source) == self.version,
                "Wrong archived controller")
        image, = re.findall(rb'const CHECKPOINT_IMAGE: &str =\s*"(sha256:[a-f0-9]{64})";', source["src/guest.rs"])
        identity, checker = package.check_fingerprint(source, image.decode(), True)
        # The upgrade can start as soon as the Linux build completes.
        # Later platform rows are checked separately by the release reader.
        return dict(version=self.version, revision=revision, bytes=linux["bytes"], sha256=self.executable,
                    inputs_sha256=self.archive, checker=checker, checker_source=identity,
                    contract=history.contract_id(checker), linux_build_sha256=digest(canonical([header, linux])))


def prefixed(label, record):
    return {label + "_" + name: value for name, value in record.items()}


def unpack_app(archive, expected, target, record):
    """Read only two regular files from a pinned package, never extract its paths."""
    data = contents(archive, 20 * SIZE)
    require(digest(data) == expected, "Wrong previous app archive")
    prefix = "Bolt-" + record["version"] + "-preview-app-linux-x86_64/"
    selected = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r|gz") as bundle:
        for member in bundle:
            if member.name in (prefix + "BUILD.json", prefix + "bh"):
                key = member.name[len(prefix):]
                require(key not in selected and member.isfile() and 0 < member.size <= record["bytes"],
                        "Unexpected app member")
                with bundle.extractfile(member) as f:
                    selected[key] = f.read()
    require(set(selected) == {"BUILD.json", "bh"}, "Missing app executable or build metadata")
    meta, body = parse(selected["BUILD.json"]), selected["bh"]
    require(matches(meta, schema="bolt.distribution/1", build_revision=record["revision"],
                    version=record["version"], checker=record["checker"], checkpoint=True)
            and matches(meta["executables"][LINUX], sha256=record["sha256"], bytes=record["bytes"])
            and len(body) == record["bytes"] and digest(body) == record["sha256"], "Wrong previous app")
    with target.open("xb") as stream:
        stream.write(body)
    require(sha(target) == record["sha256"], "Copied previous app changed")
    target.chmod(0o500)


def dirty_project(project, env):
    git = shutil.which("git", path=os.defpath)
    require(git, "System Git is required")
    isolated = dict(env, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1",
                    GIT_CEILING_DIRECTORIES=str(project.parent), GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")

    def vcs(*args):
        return subprocess.run([git, "-c", "core.hooksPath=/dev/null", "-c", "core.autocrlf=false", *args],
                              env=isolated, cwd=project, input=b"", capture_output=True, timeout=8,
                              check=True).stdout

    vcs("init", "--quiet", "--template=", "--initial-branch=main")
    source = project / "names.ts"
    source.write_bytes(b"// committed\n")
    source.chmod(0o644)
    vcs("add", "--", source.name)
    vcs("-c", "user.name=Bolt fixture", "-c", "user.email=test@example.invalid", "commit", "-qm", "Fixture")
    source.write_bytes(b"// staged\n")
    vcs("add", "--", source.name)
    source.write_bytes(ORIGINAL)
    (project / "draft.txt").write_bytes(b"untracked\n")
    require(vcs("show", "HEAD:names.ts") == b"// committed\n" and vcs("show", ":names.ts") == b"// staged\n",
            "Invalid Git fixture")


class Fixture(prior.Fixture):
    """Use the original command guards with explicitly supplied old and new builds."""
    def __init__(self, root, archive, archive_digest, binary, builds, previous, current):
        self.root, self.old, self.new = root, root / "previous", root / "candidate"
        unpack_app(archive, archive_digest, self.old, previous)
        require(history.candidate(binary, self.new, builds) == current["sha256"]
                and self.new.stat().st_size == current["bytes"], "Wrong candidate executable")
        self.project, self.home, self.cases, self.state = (root / n for n in ("working copy", "home", "checks", "state"))
        self.home.mkdir()
        self.project.mkdir()
        self.env = dict(HOME=str(self.home), XDG_STATE_HOME=str(self.home), TMPDIR=str(root),
                        PATH="", LANG="C.UTF-8", TERM="dumb")
        dirty_project(self.project, self.env)
        self.cases.write_bytes(history.CONTRACT)
        self.original = tree(self.project), stamp(self.cases), tree(self.home)
        self.deadline = time.monotonic() + 90
        self.results, self.exports, self.claims = {}, {}, {}
        for exe, version in ((self.old, previous["version"]), (self.new, current["version"])):
            result = self.invoke(exe, ["--version"])
            require(not result.returncode and not result.stderr and result.stdout == f"bh {version}\n".encode(),
                    "Unexpected binary version")


def roles(previous, current):
    # The original 78 command inventory uses these names for the two
    # positions. Its replay checks both receipts against the supplied
    # checker digests. Only actual release names appear in the output.
    return dict(alpha10_checker=previous, alpha11_checker=current)


# Use an independent, small public projection for a named terminal session.
# Turns 1 and 3 are private edits. Each restart must return to the disk again.
DELTAS = ("inspect", "inspect", "change", "inspect", "finish")
ON_DISK = ("inspect", "finish")
TURNS = ("partial", "answered", "partial", "answered")
SELECTIONS = ("number", "session-flag")


def session_audit(exe, root, sid):
    state = root / "state"
    before = tree(state)
    p = subprocess.run([exe, "--state", state, "--json", "session", sid, "--audit"],
                       cwd=root / "project", capture_output=True, input=b"", timeout=8,
                       env=dict(HOME=str(root), PATH=""))
    terminal, = history.stream("named session audit", p, "answered", 0)
    require(tree(state) == before, "Session audit changed history")
    return terminal["result"]


def named_chat(previous, current):
    """Exercise the old chat, numbered open, a rollback copy and a final reread."""
    import check_sandbox as case
    from check_cross_journal import patch

    def run(_, root, env, _guest):
        state, denied = root / "state", root / "denied"
        protected = {name: tree(root / name) for name in ("project", "other")}
        turns, crossings, snapshots = [], [], []
        sid = None

        def local(command):
            n = len(case.records(root))
            frame = chat.step(b"\x15" + command.encode() + b"\r", case.START)
            require(len(case.records(root)) == n, "History navigation made a request")
            return "\n".join(case.lines(frame))

        def turn(exe, edit):
            nonlocal sid
            before = set(state.glob("*.bolt"))
            start = len(case.records(root))
            goal = "Adjust both" if edit else "Expect disk"
            chat.prompt(goal, None, "Two private edits ready." if edit else "Disk data.")
            journal, = set(state.glob("*.bolt")) - before
            result, receipt, events = case.receipt(exe, root, journal.stem)
            sid = sid or receipt["session"]["id"]
            require(receipt["session"] == dict(id=sid, turn=len(turns)+1)
                    and receipt["task"] == journal.stem and receipt["exit"] == result
                    and not receipt["unresolved_effects"] and receipt["host_changes"] is False
                    and receipt["sandboxed"]["prior"] is None and not receipt["sandboxed"]["verified"]
                    and matches(receipt["usage"], guest_attempts=0, checks=0, api_key_calls=0,
                                chatgpt_requests=0, codex_invocations=0), "Unexpected saved chat outcome")
            operations = [row["operation"] for row in case.records(root)[start:]]
            require(receipt["usage"]["local_requests"] == len(operations), "Missing local decision")
            body = patch(events) if edit else b""
            require(edit or not any(e["event"] == "patch" for e in events), "Reattached an old draft")
            turns.append(dict(task=journal.stem, checker=receipt["checker"], journal_sha256=sha(journal),
                              operations=operations, status=receipt["status"], exit=result,
                              changed_files=receipt["sandboxed"]["changed_files"], patch_sha256=digest(body)))

        def save(writer, reader):
            audit = session_audit(writer, root, sid)
            prior.exact(session_audit(reader, root, sid), audit, "named session audit after version change")
            entries = [state / (t["task"] + ".bolt") for t in turns]
            checkpoint = state / f"session-{sid}.bin"
            require(all(path.stat().st_mode & 0o777 == 0o600 for path in [*entries, checkpoint])
                    and state.stat().st_mode & 0o777 == 0o700, "Named history must be private")
            snapshots.append(dict(audit=audit, checkpoint=contents(checkpoint).hex(), journals=[sha(p) for p in entries]))

        def resume(reader, selection):
            from_last = turns[-1]
            n = len(case.records(root))
            if selection == "number":
                page = local("/sessions")
                require(re.search(r"(?m)^\s*1\s+" + sid + r"\s+1\s", page), "Missing old session row")
                require(from_last["task"] in local("/session 1") and "No session open" in local("/session"),
                        "An old-session preview changed the current chat")
                require("Opened session " + sid in local("/session open 1"), "Failed to reopen the older session")
            require("+RATE = 60" in local("/review")
                    and "Choose Sandboxed" in local(f"/export {denied}") and not denied.exists(),
                    "Review lost the old edit or enabled export")
            view = local("/view ../other/rate.py")
            require("No source files selected" in view and "RATE =" not in view, "A prior grant returned")
            code, stale, events = case.receipt(reader, root, from_last["task"])
            require(code == stale["exit"] == 5 and stale["host_changes"] is False and
                    stale["session"] == dict(id=sid, turn=len(turns)) and stale["sandboxed"]["verified"] is False,
                    "Upgrade changed a historical decision")
            crossings.append(dict(selection=selection, task=stale["task"], status=stale["status"],
                                  reasons=[e["status"] for e in stale["reasons"]], patch_sha256=digest(patch(events)),
                                  requests=len(case.records(root))-n, export_blocked=True, view_blocked=True))
            case.authorize(chat, "s")
            turn(reader, False)

        with case.terminal(previous, root, env, "--session", "new") as chat:
            case.authorize(chat, "s")
            turn(previous, True)
        save(previous, current)
        with case.terminal(current, root, env) as chat:
            resume(current, "number")
            turn(current, True)
        save(current, previous)

        # The previous writer must never touch the upgraded store. Keep
        # the project inode and path fixed, move the disposable fixture's
        # history aside and give the older reader a distinct private copy.
        saved = state.rename(root / "upgraded")
        before = tree(saved)
        shutil.copytree(saved, state)
        with case.terminal(previous, root, env, "--session", sid) as chat:
            resume(previous, "session-flag")
        save(previous, current)
        require(before == tree(saved) and all(tree(root / n) == t for n, t in protected.items()),
                "Named rollback changed the upgraded store or working source")
        return dict(named_session=dict(id=sid, turns=turns, crossings=crossings, snapshots=snapshots,
                                       local_requests=len(case.records(root)), rollback_copy=True))

    return case.run(previous, False, check=run)["named_session"]


def check_named(data, previous, current):
    # Bind each journal digest and the exact ordered list of session seals at
    # all three frontiers. Whole journal bodies are intentionally omitted.
    sid = data["id"]
    require(prior.ID.fullmatch(sid), "Invalid saved chat")
    tasks = [turn["task"] for turn in data["turns"]]
    journals = [turn["journal_sha256"] for turn in data["turns"]]
    require(len(set(tasks)) == len(set(journals)) == len(tasks) == 4
            and all(prior.ID.fullmatch(t) for t in tasks)
            and all(history.HEX.fullmatch(j) for j in journals), "Repeated or invalid named task")
    patch = "".join(f"--- a/{name}\n+++ b/{name}\n" + hunk for name, _, _, _, hunk in prior.PRIVATE)
    diff = digest(patch.encode())
    turns, snapshots, crossings = [], [], []
    for i, status in enumerate(TURNS):
        edit = status == "partial"
        turns.append(dict(task=tasks[i], checker=previous if i in (0, 3) else current, journal_sha256=journals[i],
                          operations=list(DELTAS if edit else ON_DISK), status=status, exit=history.STATUS[status],
                          changed_files=2 if edit else 0, patch_sha256=diff if edit else digest(b"")))
    for i, selection in zip((0, 2), SELECTIONS, strict=True):
        crossings.append(dict(selection=selection, task=tasks[i], status="partial", reasons=["partial", "stale"],
                              patch_sha256=diff, requests=0, export_blocked=True, view_blocked=True))
    binding, prefix = None, b""
    for n, row in zip((1, 3, 4), data["snapshots"], strict=True):
        raw = bytes.fromhex(row["checkpoint"])
        count = n.to_bytes(4, "little")
        key, tail = raw[8:40], raw[72:]
        seal = digest(b"bolt.session-list/1BHS1" + sid.encode() + key + tail + count)
        require(raw[:8] == b"BHS1" + count and len(tail) == n*48 and tail.startswith(prefix)
                and raw[40:72].hex() == seal and binding in (None, key)
                and [tail[i:i+16].hex() for i in range(0, len(tail), 48)] == tasks[:n],
                "Changed named checkpoint")
        audit = dict(schema="bolt.session/1", session=sid, turns=n, latest=tasks[n-1], recorded=TURNS[n-1],
                     context_restored=False, journals_checked=n, replay="all", more=False, through=n,
                     entries=[dict(turn=i, task=t) for i, t in enumerate(tasks[:n], 1)], **history.INERT)
        snapshots.append(dict(checkpoint=raw.hex(), audit=audit, journals=journals[:n]))
        binding, prefix = key, tail
    prior.exact(data, dict(id=sid, turns=turns, snapshots=snapshots, crossings=crossings, rollback_copy=True,
                           local_requests=sum(len(t["operations"]) for t in turns)), "named session or fresh authority")
