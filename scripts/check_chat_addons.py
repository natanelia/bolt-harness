#!/usr/bin/env python3
"""Exercise add-on selection in a real NymCode terminal. No provider or model requests."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import pty
import subprocess
import tempfile
import time

from check_chat import PROMPT, receive, terminal
from check_evidence import digest, require

PACK = Path(__file__).resolve().parents[1] / "examples/addons/source.json"
SKILL = (b"---\nname: review-pricing\ndescription: PrivateDescription\n---\n"
         b"Review the calculation with PrivateAdviceA.\n")
SOURCE = "def fee(): return 518293"
PRIVATE = ("PrivateDescription", "PrivateAdvice", "FixtureSecret", "await tools.search",
           "Return the exact line", "nymcode login")
NONE = "No add-ons selected."
CODE = "Code Mode  read-only subset · eight calls per program · no shell"
DENIED = "Managed policy denied"
STALE = "A selected add-on changed"
RIGHTS = ["skills", "extensions", "code_mode"]


def binding(title, kind, name, body):
    pin = digest(f"nymcode.{kind}/1", body)
    return f"{title}\n{name} · {len(body)} bytes · {pin[:12]}"


def snapshot(home):
    # Include the directories so creating and then deleting private state is visible.
    def identity(path):
        s = path.lstat()
        return s.st_dev, s.st_ino, s.st_mode, s.st_size, s.st_mtime_ns, s.st_ctime_ns

    return {p: identity(p) for p in (home, *home.rglob("*"), PACK)}


@contextmanager
def chat(binary, home, rights, *args, selected=""):
    policy = home / "policy.json"
    rules = dict(schema="bolt.policy/1", version=1, expires_ms=int(time.time()*1000)+300000,
                 projects=[str(home / "project")], require_contract=True, allow=rights,
                 seconds=73, memory_mib=713, max_edits=0, max_decisions=2)
    policy.write_text(json.dumps(rules))

    def issue(command, expected, *, exact=True):
        before = snapshot(home)
        data = (command + "\r").encode()
        require(os.write(fd, data) == len(data), "Short terminal submission")
        output = response().partition("\n")[2]  # Discard the editor's command echo.
        require(output == expected if exact else expected in output,
                f"Unexpected reply to {command.split()[0]}")
        require(snapshot(home) == before, "A local command changed the fixture or state")
        return output

    def response():
        try:
            data = receive(fd, PROMPT).partition(PROMPT)[0].decode()
        except TimeoutError:
            raise TimeoutError("Missing interactive prompt") from None
        require(not any(s in data for s in PRIVATE), "Private content or provider prompt displayed")
        return "\n".join(line.strip() for line in data.split("\r\n")).strip()

    before = snapshot(home)
    with terminal(binary, home, ["chat", "--state", home / "state", *args],
                  NYMCODE_MANAGED_POLICY=str(policy)) as (_, fd, _):
        greeting = response()
        require("73 s" in greeting and "0 edits" in greeting, "Managed settings missing")
        if selected:
            require(selected in greeting, "Missing startup selection")
        else:
            require(all(v not in greeting for v in ("Skills ", "Extensions ", "Code Mode ")),
                    "A new session inherited add-ons")
        require(snapshot(home) == before, "Startup changed files")
        yield issue
        before = snapshot(home)
        os.write(fd, b"/exit\r")
    require(snapshot(home) == before, "Session exit changed files")


def invalid_profiles(binary, home):
    # A rejected alias must not create the requested new session or appear as trusted UI.
    for flags, reason in [
        (["--account", "PrivateFixture@"], b"Choose a NymCode account name"),
        (["--model", "PrivateFixture@"], b"Invalid ChatGPT model ID"),
        (["--provider", "codex", "--account", "private-alias"], b"--account is only for ChatGPT"),
    ]:
        before = snapshot(home)
        master, slave = pty.openpty()
        try:
            result = subprocess.run(
                [binary, "tui", "--state", home / "state", "--session", "new", *flags],
                cwd=home / "project", stdin=slave, stdout=slave, stderr=slave,
                env=dict(HOME=str(home), TERM="dumb", PATH=""), timeout=5)
            os.set_blocking(master, False)
            message = os.read(master, 8192)
            require(result.returncode == 2 and reason in message and flags[-1].encode() not in message,
                    "Invalid profile was accepted or echoed")
            require(snapshot(home) == before, "A rejected profile left session state")
        finally:
            os.close(master)
            os.close(slave)


def exercise(binary, home):
    project = home / "project"
    project.mkdir()
    (project / "fee.py").write_text(SOURCE + "\n")
    (project / "SKILL.md").write_bytes(SKILL)
    invalid_profiles(binary, home)
    skill = home / "external skills/review-pricing/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_bytes(SKILL)
    sensitive = home / "unsafe/SKILL.md"
    sensitive.parent.mkdir()
    sensitive.write_bytes(SKILL + b"api_key=FixtureSecret\n")
    pack = PACK.read_bytes()
    copy = home / "source.json"
    copy.write_bytes(pack)

    advice = binding("Skills     advisory text selected for the provider",
                     "skill", "review-pricing", SKILL)
    tools = binding("Extensions read-only functions over the selection",
                    "extension", "source", pack)
    both = f"{advice}\n{tools}"
    all_three = f"{both}\n{CODE}"
    names = f"{all_three}\nTool       source.definition"
    with chat(binary, home, RIGHTS + ["read"]) as issue:
        issue("/help", "/tools", exact=False)
        issue("/tools", NONE + "\n/skill PATH    /extension PATH    /code-mode on\n"
                        "/mcp shows a launcher-selected tool.")
        issue("/addons", NONE)
        issue("/skill SKILL.md", "outside the selected source tree", exact=False)
        issue(f"/skill {sensitive}", "credential", exact=False)
        issue("/addons", NONE)
        issue(f"/skill {skill}", advice)
        issue("/skills", advice)
        issue(f"/extension {PACK}", both)
        issue("/code-mode on", all_three)
        issue("/tools", names)
        issue("/tools clear", "Unknown command", exact=False)
        issue("/addons", all_three)
        issue("/code-mode off", both)
        issue("/code-mode on", all_three)
        issue("/read fee.py", all_three + "\nread       fee.py", exact=False)
        issue("/tools", names)
        issue("/skills clear", f"{tools}\n{CODE}")
        issue("/extensions clear", CODE)
        issue("/code-mode off", NONE)
        issue("/view fee.py", SOURCE, exact=False)
        issue(f"/skill {skill}", advice)
        issue(f"/extension {PACK}", both)
        issue("/code-mode on", all_three)
        issue("/clear", "Source selection cleared", exact=False)
        issue("/addons", NONE)
        summary = issue("/show", "No files selected", exact=False)
        require("Profile    default · requested model gpt-6.2-sol · login unchecked" in summary,
                "The default profile or requested model is missing")

    absent = "Profile    none · --bare requires --account for ChatGPT"
    with chat(binary, home, RIGHTS + ["read"], "--bare", "--read", "fee.py", selected="no account selected") as issue:
        reply = issue("/show", absent, exact=False)
        require("Profile    default" not in reply, "Bare mode inherited an account")
        issue("/view fee.py", SOURCE, exact=False)

    explicit = "Profile    review-2 · requested model sample-model · login unchecked"
    with chat(binary, home, RIGHTS, "--bare", "--account", "review-2", "--model", "sample-model",
              selected=explicit) as issue:
        issue("/show", explicit, exact=False)
        issue("/addons", NONE)

    # Same names and lengths, different contents. Rejected updates must leave
    # the original pin and every unrelated selection intact.
    with chat(binary, home, RIGHTS, "--skill", skill, selected=advice) as issue:
        skill.write_bytes(SKILL.replace(b"AdviceA", b"AdviceB"))
        issue(f"/extension {copy}", STALE, exact=False)
        issue("/skills", STALE, exact=False)
        skill.write_bytes(SKILL)
        issue("/addons", advice)
        issue(f"/extension {copy}", both)
        issue("/skills clear", tools)
        changed = pack.replace(b"Pass ", b"Send ", 1)
        require(changed != pack, "Update the extension fixture mutation")
        copy.write_bytes(changed)
        issue("/tools", STALE, exact=False)
        issue("/show", STALE, exact=False)
        issue(f"/skill {skill}", STALE, exact=False)
        issue("/code-mode on", STALE, exact=False)
        copy.write_bytes(pack)
        issue("/extensions", tools)
        issue("/code-mode on", f"{tools}\n{CODE}")
        copy.unlink()
        issue("/extensions clear", CODE)
        issue("/addons clear", NONE)

    # Selecting add-ons never conveys read authority, and read authority alone
    # never permits loading an add-on. No policy allows a provider route.
    with chat(binary, home, RIGHTS, "--skill", skill, "--extension", PACK, "--code-mode",
              "--read", "fee.py", selected=all_three) as issue:
        reply = issue("/view fee.py", DENIED, exact=False)
        require("518293" not in reply and "live, rechecked" not in reply, "Unauthorized read")
        issue("/addons", all_three)
        policy = home / "policy.json"
        revoked = dict(json.loads(policy.read_bytes()), version=2, allow=[])
        policy.write_text(json.dumps(revoked))
        issue("/tools", DENIED, exact=False)
        issue("/show", DENIED, exact=False)
        issue("/addons", DENIED, exact=False)
        issue("/addons clear", NONE)

    with chat(binary, home, ["read"], "--read", "fee.py") as issue:
        for command in (f"/skill {skill}", f"/extension {PACK}", "/code-mode on"):
            issue(command, DENIED, exact=False)
        issue("/addons", NONE)
        issue("/view fee.py", SOURCE, exact=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="nymcode-chat-addons-") as folder:
        exercise(args.binary.resolve(strict=True), Path(folder).resolve())
    print("Terminal profiles, add-on selection, pins, clearing and managed permissions passed")


if __name__ == "__main__":
    main()
