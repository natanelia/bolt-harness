#!/usr/bin/env python3
"""Exercise local sign-in status, cancellations and denials in a fresh PTY.

Run from an extracted source tree. No login is approved. Each child has a
temporary empty home, no browser environment or inherited account settings.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_chat import PLAIN, receive, terminal


def require(value, message):
    if not value:
        raise ValueError(message)


def check(binary):
    with tempfile.TemporaryDirectory(prefix="nymcode-chat-login-") as tmp:
        home = Path(tmp).resolve()
        project = home / "project"
        project.mkdir()
        other = home / "other"
        other.mkdir()
        policy = home / "managed.json"
        policy.write_text(json.dumps(dict(
            schema="bolt.policy/1", version=1, projects=[str(project)], allow=["read"],
            seconds=120, memory_mib=1024, max_edits=1, max_decisions=1,
            require_contract=True, expires_ms=int(time.time() * 1000) + 120000,
        )))
        cases = []

        def clean(output):
            require(not any(s in output for s in (
                b"auth.openai.com", b"client_id=", b"redirect_uri=", b"code_challenge=",
                b"access_token", b"refresh_token", b"Create a local NymCode passphrase",
                b"Waiting for your browser", b"Continue with ChatGPT",
            )), "Unexpected sign-in output")
            require(set(home.iterdir()) == {project, other, policy}
                    and not list(project.iterdir()) and not list(other.iterdir()),
                    "Status or cancellation wrote local files")
            return output

        def scenario(name, args, commands, **env):
            with terminal(binary, home, ["chat", "--print", *args], **env) as (_, fd, _):
                clean(receive(fd, PLAIN))
                for line, expected in commands:
                    os.write(fd, line + b"\r")
                    data = clean(receive(fd, PLAIN))
                    require(expected in data and b"Confirm     Type" not in data
                            and b"Local preview" not in data and b"One request" not in data,
                            f"Unexpected response in {name}")
                os.write(fd, b"/exit\r")
                cases.append(name)

        scenario("signed_out_goal", ["--account", "work"], [
            (b"Where is the label defined?", b"Sign in to ChatGPT for profile work with /login"),
            (b"/login status", "work · Signed out. Use /login".encode()),
        ])
        scenario("status", [], [
            (b"/login status", "default · Signed out. Use /login".encode()),
            (b"/login switch", b"Use /login or /login status"),
            (b"/login status extra", b"Use /login or /login status"),
        ])
        scenario("explicit_profile", ["--bare", "--account", "work"], [
            (b"/login status", "work · Signed out. Use /login".encode()),
        ])
        for name, args, reason, env in (
            ("bare", ["--bare"], b"explicit --account", {}),
            ("ci", [], b"disabled in CI", {"CI": "1"}),
            ("other_provider", ["--provider", "codex"], b"another provider", {}),
            ("vault_under_base", ["--base", str(home)], b"outside the project", {}),
            ("missing_right", [], b"Managed policy denied", {"NYMCODE_MANAGED_POLICY": str(policy)}),
            ("other_project", ["--base", str(other)], b"Managed policy denied",
             {"NYMCODE_MANAGED_POLICY": str(policy)}),
        ):
            scenario(name, args, [(b"/login status", reason), (b"/login chatgpt", reason)], **env)

        # Looking at cache data, clearing a preference or being refused
        # cannot unlock a vault, prompt a login or write a new grant.
        scenario("cache_local", ["--account", "work"], [
            (b"/cache", b"hits"),
            (b"/cache prefix", b"Choose /permissions"),
            (b"/cache auto", b"ChatGPT project chat"),
            (b"/cache forever", b"Use /cache"),
        ])
        scenario("cache_unknown_model", ["--model","another-model"], [
            (b"/cache prefix", b"no ChatGPT prefix controls"),
        ])

        # An explicit /login chatgpt still cannot dispatch from a paste or mismatch.
        # No valid challenge is ever submitted and no real profile is used.
        with terminal(binary, home, ["chat", "--print", "--account", "work"]) as (_, fd, _):
            clean(receive(fd, PLAIN))
            for command, key in ((b"/login chatgpt", b"x\r"),
                                 (b"/login chatgpt", b"\x1b[200~invalid\r\x1b[201~\r"),
                                 (b"/openai", b"x\r"), (b"/login openai", b"x\r"),
                                 (b"/login /openai", b"x\r")):
                os.write(fd, command + b"\r")
                data = clean(receive(fd, b"Pasting is disabled."))
                require(b"Sign in to ChatGPT" in data and b"NymCode profile work" in data
                        and re.search(rb"Type [0-9a-f]{8} and press Enter", data),
                        "Sign-in lacks a fresh confirmation bound to the profile")
                os.write(fd, key)
                require(b"Sign-in cancelled" in clean(receive(fd, PLAIN)),
                        "Rejected input did not return to chat")
            os.write(fd, b"/login status\r")
            require("work · Signed out".encode() in clean(receive(fd, PLAIN)),
                    "Cancellation changed the selected profile")
            os.write(fd, b"/exit\r")
            cases.extend(("mismatch", "paste", "openai_shortcut", "login_openai", "login_slash_openai"))
        clean(b"")
        return cases


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    print(json.dumps({"scenarios": check(args.binary.resolve(strict=True)), "logins_approved": 0}))
