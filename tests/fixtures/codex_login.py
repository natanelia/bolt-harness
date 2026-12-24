#!/usr/bin/env python3
"""Terminal fixture for the standalone ChatGPT account flow. No network or credentials."""
import os
from pathlib import Path
import signal
import sys

exe = Path(__file__)
mode = exe.name
args = sys.argv[1:]
audit = exe.with_suffix(".calls")
complete = exe.with_suffix(".complete")
assert Path.cwd().name.startswith("bolt-codex-")
assert not any(k in os.environ for k in ("OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_ACCESS_TOKEN",
                                         "HTTPS_PROXY", "BROWSER", "BOLT_TEST_SENTINEL"))
assert not list(Path.cwd().iterdir())


def record(label):
    with audit.open("a") as log:
        print(label,file=log)


if args==["--version"]:
    record("version")
    print("codex-cli 0.0.0-fixture")
    sys.exit(0)
if args==["login","status"]:
    record("status")
    if mode=="different":
        print("Logged in using an API key - withheld-status-fragment",file=sys.stderr)
    elif mode=="ambiguous":
        print("Logged in using ChatGPT\nNot logged in",file=sys.stderr)
    elif mode=="oversized":
        print("Logged in using ChatGPT\n"+" "*16000,file=sys.stderr)
    elif mode=="already" or complete.exists():
        print("Logged in using ChatGPT",file=sys.stderr)
    else:
        print("Not logged in",file=sys.stderr)
        sys.exit(1)
    sys.exit(0)

assert args[:3]==["login","-c",'forced_login_method="chatgpt"']
assert args[3:]==(["--device-auth"] if mode=="device" else [])
assert sys.stderr.isatty() and sys.stdout.isatty() and not sys.stdin.isatty()
assert not sys.stdin.read(1)
record("device" if mode=="device" else "browser")
print("Synthetic login screen",flush=True)
if mode in ("timeout","cancel"):
    signal.pause()
if mode=="declined":
    sys.exit(1)
if mode in ("browser","device"):
    complete.touch(exist_ok=False)
print("Signed in",flush=True)
