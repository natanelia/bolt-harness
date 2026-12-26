#!/usr/bin/env python3
"""Extra Linux parity controls for a large selected directory. Only generated temporary bytes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import tempfile

CONTROL = "ebd4969983dbe97f950e5fa88b96e35671a4c417b6f7290eb1f7d41b236260f8"
COUNT = 2050
HITS = [13, 1022, 1023, 1024, 1035, 1252, 1478, 1631, 1728, 1740, 1991, 2033, 2049]
HIDDEN = "withheld_diagnostic"


def require(ok, why):
    if not ok:
        raise ValueError(why)


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def name(n):
    return f"p{n:04}.ts"


def body(n):
    line = f"// visible_marker {n}" if n in HITS else f"// item {n}"
    return ("// α\r\n" + line + "\n").encode()


def expected():
    hits = [dict(path=name(n), byte=len("// α\r\n// ".encode()), line=2, excerpt=f"visible_marker {n}")
            for n in HITS[:8]]
    return [dict(query="visible_marker", matches=len(HITS), truncated=True, hits=hits),
            dict(query="new_marker", matches=0, truncated=False, hits=[])]


def capture(binary, base):
    project = base / "work"
    project.mkdir()
    state = base / "state"
    env = dict(PATH="", HOME=str(base), TMPDIR=str(base), LANG="C", LC_ALL="C", NO_COLOR="1")
    for n in range(COUNT):
        (project / name(n)).write_bytes(body(n))
    log = {}

    def check(label, status="answered", pin=None, pattern=None):
        code = {"answered": 0, "blocked": 2, "stale": 5}[status]
        args = ["--json", "--no-history", "--state", state, "search", "--context", "."]
        if pin:
            args += ["--expected-revision", pin]
        if pattern:
            args += ["--glob", pattern]
        replies = []
        for arm, path in binary.items():
            p = subprocess.run([path, *args, "visible_marker", "new_marker"], env=env,
                               cwd=project, stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
            require(p.returncode == code and not p.stderr and HIDDEN.encode() not in p.stdout,
                    f"{label} {arm} unexpected output or exit {p.returncode}")
            r = json.loads(p.stdout)
            require(r["schema"] == "bolt.event/1" and r["event"] == "terminal"
                    and (r["seq"], r["exit"], r["status"]) == (1, code, status)
                    and not state.exists(), f"{label} {arm} terminal")
            if code:
                require("result" not in r, f"{label} {arm} exposed rejected content")
                continue
            result = r["result"]
            require(result.pop("observed_us") > 0 and result.pop("recheck_us") > 0
                    and result["results"] == expected() and result["files"] == COUNT
                    and result["host_changes"] is False and result["model_calls"] == 0
                    and re.fullmatch("[a-f0-9]{64}", result["revision"])
                    and (pin is None or result["revision"] == pin), f"{label} {arm} answer")
            replies.append(result)
        require(not replies or replies[0] == replies[1], f"{label} revisions or outputs disagree")
        log[label] = status
        return replies[0]["revision"] if replies else None

    pin = check("ordered_counts")
    check("pinned", pin=pin)
    late = project / name(1400)
    raw = late.read_bytes()
    late.write_bytes(b"// NO HIT\n")
    check("changed_non_hit", "stale", pin)
    late.write_bytes(raw)
    check("restored_bytes", pin=pin)

    added = project / "z.ts"
    added.write_text(f"// new_marker {HIDDEN}\n")
    check("added_caller", "stale", pin)
    added.unlink()
    backup = base / "kept-original"
    late.rename(backup)
    check("removed_non_hit", "stale", pin)
    late.write_bytes(raw)
    check("identical_replacement", "stale", pin)
    backup.replace(late)
    late.chmod(0o700)
    check("changed_mode", "stale", pin)
    late.chmod(0o600)
    check("restored_identity", pin=pin)

    for key, data in [("invalid_utf8", b"\xff"), ("terminal_control", b"\x1b")]:
        late.write_bytes(data)
        check(key, "blocked")
    late.write_bytes(raw)
    late.rename(backup)
    late.symlink_to(backup)
    check("linked_leaf", "blocked")
    late.unlink()
    late.hardlink_to(backup)
    check("multiple_links", "blocked")
    late.unlink()
    backup.rename(late)
    alias = project / "P1400.ts"
    alias.write_bytes(raw)
    check("aliased_names", "blocked")
    alias.unlink()

    for length in [65536, 65537]:
        late.write_bytes(b" " * length)
        check(f"bytes_{length}")
    late.write_bytes(raw)
    other = project / "z.js"
    other.write_bytes(b"// new_marker\n")
    scoped = check("narrowed", pattern="*.ts")
    other.write_bytes(b"\xff")
    check("ignored_invalid_outside_glob", pin=scoped, pattern="*.ts")
    other.unlink()
    check("final", pin=pin)
    require(sorted(p.name for p in project.iterdir()) == [name(i) for i in range(COUNT)]
            and all((project / name(i)).read_bytes() == body(i) for i in range(COUNT)),
            "Unexpected postimage")
    return log


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("control", type=Path)
    p.add_argument("candidate", type=Path)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    require(platform.system() == "Linux" and platform.machine() == "x86_64"
            and "BOLT_MANAGED_POLICY" not in os.environ, "Use an isolated, unmanaged Linux fixture")
    paths = dict(control=args.control.resolve(strict=True), candidate=args.candidate.resolve(strict=True))
    hashes = {arm: sha(path) for arm, path in paths.items()}
    require(hashes["control"] == CONTROL != hashes["candidate"], "Unexpected control or same build")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="bolt-window-check-") as d:
        cases = capture(paths, Path(d).resolve())
    require(hashes == {arm: sha(path) for arm, path in paths.items()}, "Changed binaries")
    report = dict(schema="bolt.directory-pair-checks/1", binary=hashes, cases=cases,
                  driver=sha(Path(__file__)), files=COUNT, affinity=sorted(os.sched_getaffinity(0)),
                  host="Linux x86-64", provider=False)
    if args.out:
        with args.out.open("x") as f:
            json.dump(report, f, indent=2, sort_keys=True)
            f.write("\n")
    print(f"{len(cases)} cases matched on both builds.")


if __name__ == "__main__":
    main()
