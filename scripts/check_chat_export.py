#!/usr/bin/env python3
"""Exercise interactive export and its rejection paths in a local Unix PTY."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from bench_more import read_chars
from check_chat import PLAIN, PROMPT, receive, terminal
from compare import require, sha, terminal as events

QUESTION = b"Pasting is disabled."


def exercise(exe, root):
    project, state = root / "project", root / "tasks"
    project.mkdir()
    original = b"export const label = 'Grey';\nexport const saved = 42;\n"
    source = project / "view.ts"
    source.write_bytes(original)
    plan = root / "cases.json"
    plan.write_text(json.dumps(dict(kind="text", cases=[
        dict(name=name, literal=name, path="view.ts", before=a, after=b)
        for name, a, b in [("Grey", 1, 0), ("Gray", 0, 1), ("saved", 1, 1)]
    ])))
    checks = []

    def run(args, payload=b"", status="verified"):
        proc = subprocess.run([exe, "--state", state, "--json", *args], cwd=project,
                              env=dict(PATH="", HOME=str(root)), input=payload,
                              capture_output=True, timeout=10)
        final = events(proc.stdout)[-1]
        require(final["status"] == status and final["exit"] == proc.returncode and not proc.stderr,
                (args[0], final.get("reason"), proc.returncode))
        return final

    def repair(color, status):
        action = dict(op="change", base="r0", edits=[dict(span="s1", old="Grey", new=color)])
        return run(["fix", "Correct label", "--provider", "session", "--contract", plan,
                    "--max-edits", "1", "--file", "view.ts", "--focus", "view.ts"],
                   (json.dumps(action)+"\n").encode(), status)["receipt"]

    wrong, good = repair("Blue", "failed"), repair("Gray", "verified")
    journal = state / (good["task"] + ".bolt")
    before = sha(journal)
    tokens = set()
    parent = root / "external path"
    parent.mkdir()

    def trial(plain):
        prompt = PLAIN if plain else PROMPT
        options = ["chat", "--state", state]
        if plain:
            options.append("-p")
        with terminal(exe, root, options) as (proc, fd, _):
            receive(fd, prompt)

            def expect(want, marker=prompt):
                data = receive(fd, marker, 10)
                require(want in data, (want, data[-290:]))
                return data

            def submit(command):
                os.write(fd, os.fsencode(command)+b"\r")

            def challenge(directory):
                submit("/export "+str(directory))
                screen = expect(b"Confirm", QUESTION)
                code, = re.findall(rb"Type ([0-9a-f]{8}) and press Enter", screen)
                seal, = re.findall(rb"Package +([0-9a-f]{64})", screen)
                require(str(directory).encode() in screen and b"Grey" in screen and b"Gray" in screen
                        and good["candidate"].encode() in screen and good["task"].encode() in screen
                        and b"checkout untouched" in screen and code not in tokens and not directory.exists(),
                        "Incomplete preview, early write or challenge reuse")
                tokens.add(code)
                return code, seal.decode()

            def type_code(code):
                # Wait for the previous key to reach the controller. A
                # sleep alone can batch two writes on an overloaded host.
                counter = Path("/proc", str(proc.pid), "io").exists()
                for c in code + b"\r":
                    before = read_chars(proc) if counter else None
                    os.write(fd, bytes([c]))
                    if counter:
                        deadline = time.monotonic()+3
                        while read_chars(proc) == before:
                            require(time.monotonic() < deadline, "Confirmation stopped reading")
                            time.sleep(.002)
                    else:
                        time.sleep(.12)

            target = parent / ("plain" if plain else "editor")
            if plain:
                submit("/export "+str(target))
                expect(b"Select a full task ID")
                submit("/review "+wrong["task"])
                expect(b"Required assertion failed")
                submit("/export "+str(target))
                expect(b"Select a verified patch")
                require(not target.exists(), "Unverified export")
                checks.append("requires_current_verified")
            submit("/review "+good["task"])
            expect(b"Verified for this contract")
            submit("/export "+str(project / "denied"))
            expect(b"outside the selected source tree")
            require(not (project / "denied").exists(), "Export entered the checkout")
            checks.append("no_host_write")
            for name, value in [("wrong", lambda c:b"q\r"), ("paste", lambda c:c+b"\r"),
                                ("bracketed", lambda c:b"\x1b[200~"+c+b"\x1b[201~\r"),
                                ("interrupt", lambda c:b"\x03")]:
                code, _ = challenge(target)
                os.write(fd, value(code))
                expect(b"Export cancelled")
                require(not target.exists(), "Rejected input wrote files")
                checks.append(name)
            for name, first, rest in [
                    ("late_suffix", b"wrong", b"/exit\r"),
                    ("split_paste", b"\x1b[20", b"0~\r/exit\r\n\x1b[201~\r")]:
                challenge(target)
                os.write(fd, first)
                receive(fd, b"to return to chat.")
                os.write(fd, rest)
                expect(b"Export cancelled")
                submit("/show")
                expect(b"No files selected")
                require(not target.exists(), "Confirmation suffix reached the editor")
                checks.append(name)
            code, _ = challenge(target)
            os.write(fd, b"q")
            receive(fd, b"to return to chat.")
            type_code(code)
            expect(b"Export cancelled")
            require(not target.exists(), "A valid suffix repaired a rejected code")
            checks.append("no_recovery")
            if plain:
                code, _ = challenge(target)
                source.write_bytes(original+b"// in progress\n")
                type_code(code)
                expect(b"Stale evidence")
                require(not target.exists() and source.read_bytes() == original+b"// in progress\n",
                        "Lost developer work")
                source.write_bytes(original)
                checks.append("source_changed")
                code, _ = challenge(target)
                moved = root / "moved"
                parent.rename(moved)
                parent.mkdir()
                type_code(code)
                expect(b"Stale evidence")
                require(not target.exists() and not (moved/target.name).exists(), "Parent swap")
                checks.append("parent_moved")
                conflict = parent / "occupied"
                code, _ = challenge(conflict)
                conflict.mkdir()
                (conflict/"work").write_bytes(b"retain me")
                type_code(code)
                expect(b"fresh private directory")
                require(list(conflict.iterdir()) == [conflict/"work"]
                        and (conflict/"work").read_bytes() == b"retain me", "Lost existing destination")
                checks.append("destination_created")
                code, _ = challenge(target)
                run(["review", good["task"], "--record", "accept", "--revision", good["candidate"],
                     "--review-ms", "1"])
                type_code(code)
                expect(b"review changed")
                require(not target.exists(), "Changed review accepted")
                checks.append("review_changed")
            code, seal = challenge(target)
            type_code(code)
            screen = expect(b"Exported verified patch and inverse")
            require(seal.encode() in screen, "Wrong package digest")
            verify = run(["verify-export", good["task"], "--dir", target, "--expected-seal", seal],
                         status="answered")
            require(verify["result"]["seal"] == seal and (target/"undo.patch").stat().st_size > 0,
                    "Missing or mixed package")
            checks.append("readback")
            submit("/export "+str(target))
            expect(b"new, absent export directory")
            checks.append("no_overwrite")
            submit("/exit")

    trial(True)
    trial(False)
    with terminal(exe, root, ["chat", "-p", "--state", state, "--timeout", "1"]) as (_, fd, _):
        receive(fd, PLAIN)
        os.write(fd, f"/review {good['task']}\r".encode())
        receive(fd, PLAIN)
        os.write(fd, f"/export {parent}/expired\r".encode())
        receive(fd, QUESTION)
        require(b"Budget exhausted" in receive(fd, PLAIN) and not (parent/"expired").exists(),
                "Expired prompt dispatched")
        checks.append("deadline")
        os.write(fd, f"/export {parent}/partial\r".encode())
        challenge = receive(fd, QUESTION)
        part, = re.findall(rb"Type ([0-9a-f]{8}) and press Enter", challenge)
        os.write(fd, part[:1])
        block = receive(fd, b"discard> ")
        require(b"Budget exhausted" in block and not (parent/"partial").exists(),
                "Partial input reached a fresh editor")
        os.write(fd, b"/exit\r")
        receive(fd, PLAIN)
        os.write(fd, b"/exit\r")
        checks.append("deadline_discards_partial_line")
    require(sha(journal) == before and list(project.iterdir()) == [source]
            and source.read_bytes() == original, "Changed project or original receipt")
    return dict(binary=sha(exe), checks=checks, unique_prompts=len(tokens),
                checkout_unchanged=True, journal_unchanged=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("binary", type=Path)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="bh-export-") as tmp:
        result = exercise(args.binary.resolve(strict=True), Path(tmp))
    if args.out:
        with args.out.open("x") as f:
            print(json.dumps(result, indent=2), file=f)
    print(f"Passed {len(result['checks'])} plain and interactive export checks")


if __name__ == "__main__":
    main()
