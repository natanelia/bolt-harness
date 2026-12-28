#!/usr/bin/env python3
"""Verify that the Linux release refuses a real sandbox command when the guest is absent."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import check_sandbox as case
from check_sandbox import require


def isolated(binary):
    """An outer offline environment for the test only. No host Docker runtime or developer checkout inside."""
    # Use the same test namespace pattern as the offline CLI trials. The
    # only writable files are the temporary root and a disposable /tmp.
    runtime = Path("/usr/bin/python3").resolve(strict=True)
    args = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session",
            "--cap-drop", "ALL", "--clearenv", "--setenv", "PATH", os.defpath,
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--chdir", "/tmp",
            "--ro-bind", "/usr/lib", "/usr/lib", "--ro-bind", "/usr/lib64", "/usr/lib64",
            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
            "--ro-bind", runtime, "/usr/bin/python3",
            "--ro-bind", HERE.parent, "/suite/scripts",
            "--ro-bind", HERE.parents[1] / "integrations/local/peer.py", "/suite/integrations/local/peer.py",
            "--ro-bind", binary, "/suite/bh", "--", "/usr/bin/python3", "-ISB",
            "/suite/scripts/" + HERE.name, "--inside"]
    child = subprocess.run(args, timeout=30, stdout=subprocess.PIPE, check=True)
    return json.loads(child.stdout)


def check(binary, root, env, guest):
    require(not guest and not any(Path(name).exists() for name in (
        "/usr/local/bin/docker", "/usr/bin/docker", "/var/run/docker.sock",
        f"/run/user/{os.geteuid()}/docker.sock")), "Cannot prove runner absence")
    project = root / "project"
    test = project / "would_run.py"
    marker = test.with_suffix(".ran")
    source = 'from pathlib import Path\nPath(__file__).with_suffix(".ran").touch()\n'
    test.write_text(source)
    # Positive control runs only the trusted marker in our temporary namespace.
    # Its system Python is genuinely available to a process with this environment.
    subprocess.run(["python3", test.name], cwd=project, env=env, check=True, timeout=5)
    require(marker.is_file(), "Could not observe local execution")
    marker.unlink()

    with case.terminal(binary, root, env) as chat:
        case.authorize(chat, "s")
        frame = chat.step(b"\x15Missing runner\r", case.START).rpartition(case.START)[-1]
        require(b"Missing runner" in frame, "Blocked request was not left editable")
        log, = (root / "state").glob("*.bolt")
        status, receipt, _ = case.receipt(binary, root, log.stem)
        rows = case.records(root)
        operations = [row["operation"] for row in rows]
        report = receipt["sandboxed"]
        require(operations == ["inspect", "run"] and status == receipt["exit"] == 2
                and "no host fallback" in str(receipt["reasons"])
                and not receipt["unresolved_effects"] and receipt["host_changes"] is False
                and not receipt.get("host_commands") and not receipt["usage"]["checks"]
                and report["verified"] is False and not report["guest_attempts"] and not report["script_exits"]
                and test.read_text() == source and not marker.exists(),
                f"Missing isolation was mishandled: {status} {operations} {receipt['reasons']} {report}")
        # The same session must still be able to read a permitted file. The
        # failed action cannot grant more access, auto-retry or strand the UI.
        chat.prompt("\x15/view ../other/rate.py", None, "RATE = 40")
        require(case.records(root) == rows and not marker.exists(), "A local view retried the denied command")
        return dict(checker=receipt["checker"], guest=False,
                    absence=dict(operations=operations, exit=status, local_control=True, source_unchanged=True,
                                 draft_retained=True, fallback=False, verified=report["verified"], attempts=report["guest_attempts"],
                                 script_exits=report["script_exits"], recovered=True))


def main():
    if sys.argv[1:] == ["--inside"]:
        require(HERE == Path("/suite/scripts") / HERE.name, "Use the isolated launcher")
        evidence = case.run(Path("/suite/bh"), False, check=check)
    else:
        args = argparse.ArgumentParser(description=__doc__)
        args.add_argument("binary", type=Path, help="Trusted Linux x86-64 release binary")
        target = args.parse_args().binary.resolve(strict=True)
        binary, fixture, driver = map(case.sha, (target, case.HERE, HERE))
        evidence = isolated(target)
        require(evidence["binary"] == binary == case.sha(target)
                and evidence["driver"] == fixture == case.sha(case.HERE)
                and driver == case.sha(HERE), "Capture inputs changed")
        evidence.update(schema="bolt.sandbox-absence/1", fixture=fixture, driver=driver)
    print(json.dumps(evidence, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
