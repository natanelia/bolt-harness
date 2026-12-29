#!/usr/bin/env python3
"""Run the Linux portable download in a fresh offline home after matching the complete release."""
import argparse
import time
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve()
TARGET = "linux-x86_64"
EXAMPLE = "examples/checkout/shop/pricing.py"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


@contextmanager
def terminal(relative=".", args=(), env=None):
    """Run the unsigned app without an account, project state or checkout."""
    import pty
    import termios
    import check_statusline as tty

    master, slave = pty.openpty()
    try:
        termios.tcsetwinsize(slave, (26, 96))
        saved = termios.tcgetattr(slave)
        with subprocess.Popen([Path.cwd() / "nymcode", *args], cwd=relative, env=env,
                              stdin=slave, stdout=slave, stderr=slave) as process:
            try:
                chat = tty.Chat(master, process, False)
                chat.prompt(b"", None)
                yield chat
                os.write(master, b"/exit\r")
                require(process.wait(timeout=5) == 0 and termios.tcgetattr(slave) == saved,
                        "Terminal state not restored")
            finally:
                if process.poll() is None:
                    process.kill()
    finally:
        os.close(master)
        os.close(slave)


def select_permission(chat, key, label):
    # This terminal only receives one explicitly typed letter and Enter.
    # Wait for the reader between them. A paste must never authorize a choice.
    screen = chat.step(b"/permissions\r", b"then Enter")
    require(b"[s] Sandboxed" in screen and b"[r] Read only" in screen, "Missing permission choice")
    counter = Path("/proc", str(chat.child.pid), "io")

    def consumed():
        return int(dict(line.split(":", 1) for line in counter.read_text().splitlines())["rchar"])

    before = consumed()
    require(os.write(chat.fd, key) == 1, "Permission letter missing")
    deadline = time.monotonic() + 3
    while consumed() == before:
        require(time.monotonic() < deadline, "The controller stopped reading")
        time.sleep(.002)
    require(os.write(chat.fd, b"\r") == 1, "Confirmation missing")
    require(label in chat.prompt(b"", None)[-1], "Access missing from status line")


def inspect_prompt():
    """Use the documented starter steps in a real interactive terminal."""
    import check_statusline as tty

    with terminal() as chat:
        chat.prompt("/read " + EXAMPLE, None)
        reply = chat.step(("/view " + EXAMPLE + "\r").encode(), tty.START)
        require(reply.count(b"def invoice_total(items, voucher_cents)") == 1,
                "Starter example unavailable " + str(tty.lines(reply)[-12:]))
        chat.prompt("/permissions", None, "Sign in to ChatGPT")
        chat.step(b"?", b"quick guide")
        chat.step(b"\x1b", b"shortcuts")
    return dict(access="one selected file", observed=EXAMPLE, help=True, restored=True)


def across_folders():
    """A bound local destination that must receive no connection."""
    import secrets
    import select
    import socket

    with tempfile.TemporaryDirectory() as tmp, socket.socket(socket.AF_UNIX) as listener:
        path = Path(tmp) / "closed.sock"
        listener.bind(str(path))
        path.chmod(0o600)
        listener.listen(1)
        profile = Path(tmp) / "profile.json"
        profile.write_text(json.dumps(dict(schema="bolt.local/1", socket=str(path),
                                           model_sha256="a" * 64, memory_mib=128)))
        profile.chmod(0o600)
        env = dict(os.environ, NYMCODE_LOCAL_SECRET=secrets.token_hex(32))
        result = cross_session(("chat", "--provider", "local", "--local-profile", str(profile)), env)
        require(not select.select([listener], [], [], 0)[0], "Unexpected model connection")
        return dict(result, model_connected=False)


def cross_session(args, env):
    """Compare the same local preview across choices and a clean restart."""
    import check_statusline as tty

    base = "examples/checkout/shop"
    sibling = "../tests/test_checkout.py"
    command = ("/view " + sibling + ":7-9\r").encode()
    witness = b"test_voucher_cannot_pay_shipping"

    def blocked(chat, why):
        out = chat.step(command, tty.START)
        body = tty.lines(out.partition(tty.START)[0])
        require(body[0] == command.decode().strip() and len(body) == 2
                and body[1].startswith("Blocked " + why) and witness not in out,
                "Unexpected response to a sibling path outside the grant")
        return body[1]

    with terminal(base, args, env) as chat:
        select_permission(chat, b"s", "Sandboxed")
        draft = b"Read @../tests/"
        menu = chat.step(draft + b"\t", b"Tab fill")
        require(b"test_checkout.py" in menu and witness not in menu, "Unexpected neighboring folder menu")
        filled = chat.step(b"\t", b"test_checkout.py")
        require(witness not in filled and tty.START not in filled, "Tab submitted the draft")
        chat.step(b"\x15", b"Ask NymCode")
        found = chat.step(b"/find @../tests test_voucher\r", tty.START)
        require(witness in found and b"test_checkout.py:7" in found,
                "Sibling folder search did not find the test " + str(tty.lines(found.partition(tty.START)[0])[-6:]))
        out = chat.step(command, tty.START)
        require(out.count(witness) == 1 and b"550" in out and b"test_free_shipping" not in out,
                "Sibling line selection unavailable " + str(tty.lines(out)[-9:]))
        select_permission(chat, b"r", "Read only")
        # Read only disables this picker. Observe both the repaint and a
        # subsequent clear instead of waiting for a Sandboxed-only message.
        denied = chat.step(draft + b"\t", draft)
        denied += chat.step(b"\x15", b"Ask NymCode")
        require(b"test_checkout.py" not in denied and b"Tab fill" not in denied,
                "File names disclosed after downgrade")
        down = blocked(chat, "Choose an eligible source path inside this project.")
        select_permission(chat, b"s", "Sandboxed")
    with terminal(base, args, env) as chat:
        restart = blocked(chat, "No source files selected.")
    return dict(root=base, sibling=sibling, picker="filled then cleared", denied_names=True,
                found="test_checkout.py:7", lines=[7, 9], denied=down, restart=restart)


def inside():
    require(HERE == Path("/test/check_app_install.py") and Path.cwd() == Path("/app")
            and os.environ["HOME"] == "/home/reader", "Use the isolated launcher")
    sys.path.insert(0, str(HERE.parent))
    require(all(not Path(path).exists() for path in ("/var/run/docker.sock", "/run/user", "/usr/bin/codex",
                                                      "/usr/local/bin/codex", "/app/.git", "/app/src", "/app/evidence")),
            "Expected a clean app-only installation")
    prompt = inspect_prompt()
    sandbox = across_folders()
    log = Path("/tmp/installed.json")
    task = subprocess.run(["python3", "-ISB", "scripts/check_install.py", "--out", log],
                          capture_output=True, timeout=90)
    require(task.returncode == 0 and not task.stderr and b"Offline tests passed." in task.stdout,
            "Installed checks failed " + task.stderr.decode(errors="replace")[-380:])
    report = json.loads(log.read_bytes())
    require(report["schema"] == "bolt.install/1" and report["platform"] == TARGET
            and report["host"]["inference"] is False and report["host"]["guest"] is False
            and report["interrupt"]["exit"] == 130, "Wrong app or incomplete self-check")
    return dict(launch=prompt, sandbox=sandbox, installation=report)


def isolated(folder):
    # Keep both harness files outside the read-only app. Isolated Python
    # ignores them when it runs the packaged installation test.
    runtime = Path("/usr/bin/python3").resolve(strict=True)
    args = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session",
            "--cap-drop", "ALL", "--clearenv", "--setenv", "PATH", "/usr/bin",
            "--setenv", "HOME", "/home/reader", "--setenv", "TERM", "xterm-256color",
            "--setenv", "LANG", "C.UTF-8", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
            "--tmpfs", "/home", "--dir", "/home/reader", "--ro-bind", folder, "/app", "--chdir", "/app",
            "--ro-bind", "/usr/lib", "/usr/lib", "--ro-bind", "/usr/lib64", "/usr/lib64",
            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
            "--ro-bind", runtime, "/usr/bin/python3", "--ro-bind", HERE, "/test/" + HERE.name,
            "--ro-bind", HERE.with_name("check_statusline.py"), "/test/check_statusline.py",
            "--", "/usr/bin/python3", "-ISB", "/test/" + HERE.name, "--inside"]
    result = subprocess.run(args, timeout=120, stdout=subprocess.PIPE, check=True)
    return json.loads(result.stdout)


def probe(archive, digest, distribution):
    sys.path.insert(0, str(HERE.parent))
    import package_apps as app
    require(archive.name == app.archive_name(TARGET) and re.fullmatch(r"[a-f0-9]{64}", digest),
            "Choose the trusted Linux x86-64 app archive and full lower-case SHA-256")
    raw = app.release.read(archive, app.LIMIT)
    require(app.sha(raw) == digest, "App archive digest mismatch")
    bundle = app.audited(distribution)
    contents = app.inspect(raw, TARGET, bundle, include=True)
    start = contents["START.md"].decode("utf-8")
    guide = start.split("## Work in your project")[0]
    require(f"guest=NymCode-{app.release.VERSION}-preview-linux-guest.tar.gz" in start
            and "./nymcode --bare doctor --live --probe-guest tests/fixtures/lanes" in start
            and app.GUEST_FIXTURE <= contents.keys(), "Guest instructions or bundled example changed")
    require("/find @../tests test_voucher" in start and "/view ../tests/test_checkout.py:7-9" in start,
            "Sandboxed example changed")
    require(guide.index(f"/read {EXAMPLE}") < guide.index(f"/view {EXAMPLE}") < guide.index("/exit")
            and "/permissions" not in guide and "/login" not in guide, "First-run guide changed")
    with tempfile.TemporaryDirectory(prefix="nymcode-clean-install-", dir="/tmp") as work:
        folder = Path(work).resolve()
        for key, data in contents.items():
            # Path allowlist comes from the full checked package. This root
            # starts empty and no link or special entry is reconstructed.
            require(re.fullmatch(r"[a-zA-Z0-9_./-]{1,512}", key)
                    and all(p not in ("", ".", "..") for p in key.split("/")), "Bad app path")
            path = folder / key
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as output:
                output.write(data)
            path.chmod(0o755 if app.package.executable(key) else 0o644)
        verified = isolated(folder)
    require(verified["installation"]["host"]["binary_sha256"] == bundle.meta["executables"][TARGET]["sha256"]
            and verified["installation"]["checker"] == bundle.meta["checker"]
            and verified["installation"]["build_sha256"] == bundle.common["BUILD.json"],
            "Installed results differ from release")
    return dict(schema="bolt.app-install/2", sha256=digest, archive=archive.name, files=len(contents),
                driver=hashlib.sha256(HERE.read_bytes()).hexdigest(),
                terminal=app.sha(HERE.with_name("check_statusline.py").read_bytes()), **verified)


if __name__ == "__main__":
    if sys.argv[1:] == ["--inside"]:
        print(json.dumps(inside()))
    else:
        cli = argparse.ArgumentParser(description=__doc__)
        cli.add_argument("--distribution", type=Path, required=True)
        cli.add_argument("--app", type=Path, required=True)
        cli.add_argument("--sha256", required=True, help="Independently trusted digest for the specific Linux app")
        options = cli.parse_args()
        print(json.dumps(probe(options.app, options.sha256, options.distribution), indent=2, sort_keys=True))
