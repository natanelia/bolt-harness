#!/usr/bin/env python3
"""Additional checks of a released bh binary on disposable, synthetic inputs.

No paid service or remote repository. The default run needs only a native CLI
and Git. --live adds an actual Linux guest pair for the CRLF working view.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import re
import shutil
import signal
import struct
import subprocess
import tempfile
import zlib

from measure import parse_lines
from report import fingerprint, manifest

ROOT = Path(__file__).resolve().parents[1]
SENTINEL = b"unapproved-contents-589"


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def tree(root):
    result = {}
    for f in sorted(root.rglob("*")):
        info = f.lstat()
        key = f.relative_to(root).as_posix()
        value = (info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns)
        if f.is_symlink():
            value += (os.readlink(f),)
        elif f.is_file():
            value += (hashlib.sha256(f.read_bytes()).hexdigest(),)
        result[key] = value
    return result


class Trial:
    def __init__(self, binary, folder, live):
        self.binary, self.folder, self.live = binary, folder, live
        self.notes = {}
        self.processes = 0

    def check(self, *args, expect=0, state="state", **kwargs):
        cmd = [self.binary, "--json", "--state", state, *args]
        # Only the live run starts a guest. bh owns its deadline and teardown.
        proc = subprocess.run(cmd, cwd=self.folder, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=None if self.live else 15, check=False, **kwargs)
        self.processes += 1
        require(proc.returncode == expect, f"{args[0]} returned {proc.returncode}, expected {expect}")
        require(SENTINEL not in proc.stdout+proc.stderr, "Unexpected data disclosure")
        require(not proc.stderr, "Unexpected process diagnostics")
        event = parse_lines(proc.stdout)
        require(event["schema"] == "bolt.event/1" and event["exit"] == expect, "Inconsistent terminal status")
        require(all(e["schema"] == "bolt.event/1" for e in map(json.loads, proc.stdout.splitlines())), "Schema changed")
        return event

    def git_view(self):
        git = shutil.which("git")
        if not git:
            raise RuntimeError("Install Git to exercise the real index.")
        # Use a clean environment, no system or user config, and no hook templates.
        work = self.folder / "working tree"
        home = self.folder / "git-home"
        home.mkdir()
        work.mkdir()
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "SystemRoot", "PATHEXT", "TMP", "TEMP") if k in os.environ}
        env.update(HOME=str(home), USERPROFILE=str(home), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_TERMINAL_PROMPT="0", GIT_AUTHOR_NAME="Synthetic fixture", GIT_AUTHOR_EMAIL="test@localhost",
                   GIT_COMMITTER_NAME="Synthetic fixture", GIT_COMMITTER_EMAIL="test@localhost",
                   GIT_COMMITTER_DATE="2026-12-20T00:00:00Z", GIT_AUTHOR_DATE="2026-12-20T00:00:00Z")

        def run(*args):
            return subprocess.check_output([git, "-c", "core.autocrlf=false", *args], cwd=work,
                                           env=env, stdin=subprocess.DEVNULL, timeout=15)

        run("init", "--quiet", "--template=", "--initial-branch=main")
        source = work/"graph.py"
        source.write_bytes(b"# committed graph version\n")
        run("add", "graph.py")
        run("commit", "--quiet", "-m", "Initial disposable test fixture")
        source.write_bytes(b"# staged graph version\n")
        run("add", "graph.py")
        old = (ROOT/"examples/python/graph.py").read_bytes().replace(b"\n", b"\r\n")
        source.write_bytes(old)
        if os.name == "posix":
            source.chmod(0o640)
        mode = (source.stat().st_mode & 0o777) if os.name == "posix" else 0o644
        (work/"notes.txt").write_text("untracked edits\n")
        (work/".env").write_bytes(SENTINEL)
        (work/"unused.py").write_text("raise RuntimeError('unapproved source')\n")
        (work/"package.json").write_text('{"scripts":{"test":"exit 1"}}\n')
        require(len({run("show", "HEAD:graph.py"), run("show", ":graph.py"), old}) == 3,
                "Committed, staged and working revisions should differ")
        before = tree(work)
        arguments = ["fix", "--base", work, "--via", "recipe", "--contract", "stale-link"]
        if self.live:
            task = self.check(*arguments)
        else:
            task = self.check(*arguments, "--timeout", "0", expect=3)
        result = task["receipt"]
        require(result["base"] == manifest("graph.py", mode, old), "Did not select exact working bytes and mode")
        require(not result["host_changes"] and not result["unresolved_effects"], "Unexpected effect")
        review = self.check("review", task["task"], expect=task["exit"])
        require(review["receipt"] == result, "Replay drift")
        saved = {"git": run("--version").decode().strip(), "distinct_versions": 3, "eol": "crlf",
                 "manifest_entries": len(before), "mode": oct(mode), "terminal_status": task["status"]}
        if self.live:
            require(task["status"] == "verified" and result["after"]["passed"] == 44
                    and result["after"]["previous_unchanged"], "Live CRLF repair failed")
            require(not result["usage"]["model_calls"], "Unexpected model call")
            self.check("export", task["task"], "--out", "user export")
            patch = self.folder/"user export/change.patch"
            require(patch.read_bytes() == review["patch"].encode(), "Export changed CRLF bytes")
            require(b"\r\n" in patch.read_bytes(), "Line endings changed")
            self.check("review", "--bundle", patch.parent)
            denied = self.check("review", task["task"], "--record", "accept",
                                "--review-ms", "1", "--revision", "f"*64, expect=5)
            require(denied["status"] == "stale", "Mismatched review was accepted")
            require(self.check("review", task["task"])["receipt"]["review"]["decision"] == "pending",
                    "An invalid review was recorded")
            run("apply", "--check", patch)
            self.recovery(task["task"])
            saved.update(checks=result["after"]["passed"], guest_attempts=result["usage"]["guest_attempts"],
                         receipt_digest=result["after"]["digest"], export_roundtrip=True, git_apply_check=True,
                         invalid_human_feedback="denied")
        else:
            self.check("export", task["task"], "--out", "denied", expect=3)
            require(not (self.folder/"denied").exists(), "Incomplete result was exported")
        require(tree(work) == before, "Working, untracked, index, objects or ref state changed")
        saved["preserved"] = ["commit", "index", "refs", "working file", "modes", "timestamps", "untracked files"]
        if os.name == "posix":
            source.chmod(0o600)
            self.check("fix", "--base", "snapshot:"+task["task"], "--timeout", "0", expect=5)
            source.chmod(0o640)
            saved["changed_mode"] = "stale"
        other = work/"replacement.py"
        other.write_bytes(old)
        if os.name == "posix":
            other.chmod(mode)
        other.replace(source)
        self.check("fix", "--base", "snapshot:"+task["task"], "--timeout", "0", expect=5)
        saved["same_bytes_new_file"] = "stale"
        if self.live:
            self.check("export", task["task"], "--out", "stale output", expect=5)
            require(not (self.folder/"stale output").exists(), "Stale output created")
            saved["old_export"] = "denied"
        self.notes["git"] = saved

    def recovery(self, task):
        """Cut a disposable copy of an actual verified journal at every durable prefix."""
        name = task + ".bolt"
        original = self.folder/"state"/name
        raw = original.read_bytes()
        root = self.folder/"recovery"
        root.mkdir(mode=0o700)
        journal = root/name
        offset, previous, frames = 0, bytes(32), []
        kinds = ["started", "intent", "settled", "sealed", "intent", "settled", "prepared", "delivery"]
        for i, kind in enumerate(kinds, 1):
            magic, seq, size, chain = struct.unpack_from("<4sII32s", raw, offset)
            require(magic == b"BH1\0" and seq == i and chain == previous, "Broken frame sequence")
            end = offset + 44 + size + 4
            body = json.loads(raw[offset+44:end-4])
            require(body["kind"] == kind and zlib.crc32(raw[offset:end-4]) == struct.unpack_from("<I", raw, end-4)[0],
                    "Wrong frame or checksum")
            frames.append((offset, end, body))
            previous = hashlib.sha256(raw[offset:end]).digest()
            offset = end
        require(offset == len(raw), "Extra journal bytes")

        attempts = []
        intents = {i: body["effect"] for i, (_, _, body) in enumerate(frames, 1) if body["kind"] == "intent"}

        def inspect(data, fault, frame):
            # Keep only the classification. Never persist journal bodies, paths or effect IDs.
            journal.write_bytes(data)
            good = fault == "intact"
            expected = 0 if good else 6
            result = self.check("review", task, state=root, expect=expected)
            export = self.check("export", task, "--out", "recovery-copy", state=root, expect=expected)
            dest = self.folder/"recovery-copy"
            require(dest.exists() == good, "Recovery export disagrees with the journal")
            require(journal.read_bytes() == data, "Read-only recovery changed the journal")
            require(result["status"] == ("verified" if good else "unresolved"), "Wrong recovered status")
            if good:
                require((dest/"change.patch").read_bytes() == (self.folder/"user export/change.patch").read_bytes(),
                        "Intact replay exported different bytes")
            identified = [i for i, effect in intents.items() if effect in result.get("reason", "")]
            expected_ids = [frame] if fault == "prefix" and frame in intents else []
            require(identified == expected_ids, "Incorrect pending effect identity")
            attempts.append(dict(fault=fault, frame=frame, review=result["exit"], export=export["exit"],
                                 identified=identified[0] if identified else 0))

        for i, (_, end, _) in enumerate(frames, 1):
            if end < len(raw):
                inspect(raw[:end], "prefix", i)
            inspect(raw[:end-1], "torn", i)
            corrupt = bytearray(raw)
            corrupt[end-1] ^= 1
            inspect(corrupt, "checksum", i)
        offset, _, delivery = frames[-1]
        delivery["elapsed_us"] = 0
        bad = json.dumps(delivery, separators=(",", ":")).encode()
        frame = raw[offset:offset+8] + struct.pack("<I", len(bad)) + raw[offset+12:offset+44] + bad
        inspect(raw[:offset] + frame + struct.pack("<I", zlib.crc32(frame)), "inconsistent", 8)
        inspect(raw + raw[offset:], "duplicate", 8)
        inspect(raw, "intact", 8)
        require(original.read_bytes() == raw, "Original receipt was changed")
        self.notes["journal"] = dict(frames=kinds, interrupted_prefixes=7, torn_frames=8, checksum_errors=8,
                                     inconsistent_delivery=1, duplicate_delivery=1, pending_effects_identified=2,
                                     export_denials=25, intact_replay="verified", attempts=attempts)

    def search(self):
        rng = random.Random(20261220)
        directory = self.folder/"scans"
        directory.mkdir()
        path = directory/"source text.py"
        patterns = ["ab", "b", "ab", "a", "ba", "é", "☂", "x"]
        searches, inspected = 0, 0
        seen = 0
        for i in range(100):
            source = "".join(rng.choices("aaabbb !?\t\né☂", k=rng.randint(0, 4096))).encode()
            path.write_bytes(source)
            order = rng.sample(patterns, len(patterns))
            limit = i % 10 + 1
            query = [item for term in order for item in ("--query", term)]
            record = self.check("ask", "--base", directory, "--path", path.name, *query, "--limit", str(limit))
            groups = record["result"]["results"]
            require(len(groups) == len(order), "Result count changed")
            for j, term in enumerate(order):
                group = groups[j]
                wanted = list(re.finditer(re.escape(term.encode()), source))
                require(group["query_index"] == j and len(wanted) == group["matches"], "Match count drift")
                require((len(wanted) > limit) == group["truncated"], "Per-query truncation drift")
                actual = [(hit["offset"], hit["end"], hit["line"]) for hit in group["hits"]]
                expected = [(m.start(), m.end(), 1+source.count(b"\n", 0, m.start())) for m in wanted[:limit]]
                require(actual == expected, "Incorrect UTF-8 byte offsets or line numbers")
                searches += 1
                seen += len(wanted)
            inspected += len(source)
        message = b"A"*(512*1024-20)+b" SECRET="+b"X"*12
        path.write_bytes(message)
        last = self.check("ask", "--base", directory, "--path", path.name, "--query", "A", "--limit", "2")
        require(last["result"]["matches"] == 512*1024-20 and all(
            hit["preview"] == "[preview withheld]" for hit in last["result"]["hits"]), "Preview policy failed")
        path.write_bytes(message+b"X")
        self.check("ask", "--base", directory, "--path", path.name, "--query", "A", expect=3)
        self.notes["batched_search"] = dict(seed=20261220, files=100, independently_compared=searches,
                                            observed_matches=seen, source_bytes=inspected, max_line=512*1024,
                                            over_max="exhausted", max_line_preview="withheld")

    def portable(self):
        original = ROOT/"evidence/acceptance/python-patch"
        bundle = self.folder/"bundle"
        shutil.copytree(original, bundle)
        self.check("review", "--bundle", bundle)
        for name in ["receipt.json", "change.patch", "base.json", "COMPLETE"]:
            path = bundle/name
            data = path.read_bytes()
            path.write_bytes(data[:-1])
            self.check("review", "--bundle", bundle, expect=2)
            path.write_bytes(data)
        changes = [
            ("status", "failed", 2), ("policy", "expired", 5), ("environment/runner", "unavailable", 5),
            ("contract/required", 1, 5), ("after/previous_unchanged", False, 2),
            ("after/witness/output", [], 2), ("after/boundary/output", [], 2), ("before/reproduced", False, 2),
            ("after/skips", 1, 2), ("unresolved_effects", ["unknown"], 2), ("host_changes", ["a"], 2),
            ("candidate/revision", "a"*64, 2),
        ]
        for selector, replacement, code in changes:
            proof = json.loads((original/"receipt.json").read_bytes())
            pointer = proof
            *parts, field = selector.split("/")
            for part in parts:
                pointer = pointer[part]
            pointer[field] = replacement
            (bundle/"receipt.json").write_bytes(json.dumps(proof, separators=(",", ":")).encode())
            signature = fingerprint("bolt.export/1", *((bundle/s).read_bytes()
                                     for s in ("change.patch", "base.json", "receipt.json")))
            (bundle/"COMPLETE").write_text(signature, encoding="ascii")
            self.check("review", "--bundle", bundle, expect=code)
        self.notes["portable_review"] = dict(short_files_denied=4, inconsistent_bundles_denied=len(changes),
                                             fresh_checksum_on_each_inconsistent_bundle=True)

    def short_writes(self):
        if os.name != "posix":
            self.notes["short_write"] = "unsupported"
            return
        import resource
        outcomes = []
        for limit in [0, 1, 44, 128, 1024, 2048]:
            def inject():
                signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
                resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))

            state = "limit-" + str(limit)
            event = self.check("demo", "--timeout", "0", state=state, preexec_fn=inject, expect=6)
            require(event["status"] == "unresolved", "Ambiguous journal failure")
            logs = list((self.folder/state).glob("*.bolt"))
            require(len(logs) == 1 and logs[0].stat().st_size == limit, "Wrong fault location")
            task = logs[0].stem
            self.check("review", task, state=state, expect=6)
            self.check("export", task, "--out", "denied", state=state, expect=6)
            require(not (self.folder/"denied").exists(), "Torn write exported")
            outcomes.append(dict(limit_bytes=limit, exit=event["exit"], replay="unresolved", export="denied"))
        self.notes["short_write"] = outcomes

    def slow_output(self):
        if platform.system() != "Linux":
            self.notes["output_stall"] = "unsupported"
            return
        path = self.folder/"scans/log.md"
        path.write_bytes(b"a. " * 4000)
        args = [self.binary, "--json", "ask", "--base", path.parent, "--path", path.name]
        args += ["--query", "a"] * 8
        with subprocess.Popen(args, cwd=self.folder, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, pipesize=4096) as proc:
            try:
                status = proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise RuntimeError("A stalled output reader prevented bounded shutdown")
            data = proc.stdout.read()
            require(status == 5 and len(data) <= 4096, "Undeliverable answer looked successful")
            self.processes += 1
            try:
                parse_lines(data)
            except (ValueError, json.JSONDecodeError):
                self.notes["output_stall"] = dict(pipe_bytes=4096, received_bytes=len(data), exit=status,
                                                  terminal="missing or incomplete")
            else:
                raise RuntimeError("Expected incomplete output")
        require(not (self.folder/"scans/.bolt").exists(), "Reader persisted state")

    def run(self):
        self.git_view()
        self.search()
        self.portable()
        self.short_writes()
        self.slow_output()
        for f in self.folder.rglob("*.bolt"):
            require(SENTINEL not in f.read_bytes(), "Unapproved file included in journal")
        return dict(schema="bolt.guard-tests/1", host=platform.system(), architecture=platform.machine(),
                    cli_processes=self.processes, live_guest=self.live, results=self.notes,
                    binary_sha256=hashlib.sha256(self.binary.read_bytes()).hexdigest())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary", type=Path, required=True)
    p.add_argument("--live", action="store_true")
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    if args.out and args.out.exists():
        p.error("Select a fresh output file.")
    with tempfile.TemporaryDirectory(prefix="bolt-guards-") as work:
        result = Trial(args.binary.resolve(strict=True), Path(work), args.live).run()
    raw = json.dumps(result, indent=2, sort_keys=True)+"\n"
    if args.out:
        with args.out.open("x") as output:
            output.write(raw)
    print(raw, end="")


if __name__ == "__main__":
    main()
