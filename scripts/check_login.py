#!/usr/bin/env python3
"""Test bh login with offline terminal fixtures and one signed-out, temporary official CLI profile."""
import argparse
import errno
import json
import os
from pathlib import Path
import pty
import select
import shutil
import signal
import subprocess
import tempfile
import time

from compare import ROOT, require, sha
from compare_files import fingerprint
from search_fixtures import clean_env

PEER = ROOT/"tests/fixtures/codex_login.py"
MODES = {
    "browser": (0,["version","status","browser","status"]),
    "device": (0,["version","status","device","status"]),
    "already": (0,["version","status"]),
    "different": (4,["version","status"]),
    "ambiguous": (4,["version","status"]),
    "oversized": (4,["version","status"]),
    "unconfirmed": (4,["version","status","browser","status"]),
    "declined": (4,["version","status","browser"]),
    "cancel": (130,["version","status","browser"]),
    "timeout": (3,["version","status","browser"]),
}


def terminal(args,work,env,cancel):
    master,slave = pty.openpty()
    try:
        p = subprocess.Popen(args,env=env,cwd=work,stdin=slave,stdout=slave,stderr=slave,start_new_session=True)
    except BaseException:
        os.close(master)
        raise
    finally:
        os.close(slave)
    output = bytearray()
    deadline = time.monotonic()+10
    try:
        while True:
            ready,_,_ = select.select([master],[],[],max(0,deadline-time.monotonic()))
            require(ready,"Stalled test terminal")
            try:
                block = os.read(master,4096)
            except OSError as exc:
                if exc.errno==errno.EIO:
                    break
                raise
            if not block:
                break
            output.extend(block)
            require(len(output)<16384,"Unexpected terminal volume")
            if cancel and b"Synthetic login screen" in output:
                p.send_signal(signal.SIGINT)
                cancel = False
        return p.wait(timeout=3),bytes(output)
    finally:
        if p.poll() is None:
            os.killpg(p.pid,signal.SIGKILL)
            p.wait()
        os.close(master)


def check(binary,official,root):
    work,home,profile,private = (root/k for k in ("empty","home","profile","state"))
    for d in (work,home,profile):
        d.mkdir(mode=0o700)
    env = dict(clean_env(home),CODEX_HOME=str(profile),OPENAI_API_KEY="unused",CODEX_API_KEY="unused",
               CODEX_ACCESS_TOKEN="unused",BROWSER="unused",BOLT_TEST_SENTINEL="unused",HTTPS_PROXY="unused")
    steps = {}
    # All interactive tests select the offline fixture explicitly.
    for mode,(code,calls) in MODES.items():
        exe = root/mode
        shutil.copyfile(PEER,exe)
        exe.chmod(0o700)
        cmd = [binary,"--state",private,"login","--codex",exe]
        if mode=="device":
            cmd.append("--device-auth")
        if mode=="timeout":
            cmd.extend(["--timeout","1"])
        actual,out = terminal(cmd,work,env,mode=="cancel")
        trace = exe.with_suffix(".calls").read_text().splitlines()
        require(actual==code and trace==calls and b"withheld-status-fragment" not in out
                and (b"Signed in with ChatGPT through Codex" in out)==(code==0)
                and (b"Synthetic login screen" in out)==("browser" in calls or "device" in calls),
                f"Unexpected sign-in path for {mode} ({actual}, {trace})")
        steps[mode] = dict(exit=actual,calls=trace)
    # Only status and version calls ever reach the real executable. No normal
    # profile, login URL or network request is needed.
    p = subprocess.run([binary,"--json","--state",private,"login","status","--codex",official],
                       env=env,cwd=work,stdin=subprocess.DEVNULL,capture_output=True,timeout=20)
    row, = map(json.loads,p.stdout.splitlines())
    require(not p.stderr and row["event"]=="terminal" and p.returncode==row["exit"]==4
            and row["result"]["login"]=="signed_out" and row["result"]["inference"] is False
            and row["result"]["mcp"] is False and not private.exists() and not list(work.iterdir()),
            "Signed-out status was ambiguous or modified task state")
    return dict(schema="bolt.login/1",binary=sha(binary),codex=fingerprint(official,True)["sha256"],
                script=sha(Path(__file__)),peer=sha(PEER),synthetic=steps,official_status=row["result"],
                live_login=False,inference=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary",type=Path)
    parser.add_argument("--codex",type=Path,default=shutil.which("codex"))
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="bolt-login-test-") as root:
        result = check(args.binary.resolve(strict=True),args.codex.resolve(strict=True),Path(root))
    with args.out.open("x",encoding="utf-8") as out:
        out.write(json.dumps(result,sort_keys=True,indent=2)+"\n")
    print(len(MODES),"offline terminal cases passed. Empty official profile confirmed signed out.")


if __name__=="__main__":
    main()
