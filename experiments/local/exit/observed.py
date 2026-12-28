#!/usr/bin/env python3
"""Run the same interruption comparison with failure-only diagnostics."""
import json
import os
from pathlib import Path
import re
import select
import sys
import termios
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import equal

base = equal.close
original = base.read_until


def markers(data):
    """No user text, paths, credentials or terminal escape sequences are retained."""
    return dict(size=len(data), cancelled=base.READY in data, editor=bool(base.session.AT_INPUT.search(data)),
                editor_anywhere=bool(re.search(rb"\x1b\[\d+A\r\x1b\[\d+C", data)),
                prompt=data.count(base.session.START), blocked=b"Blocked" in data,
                partial=b"Incomplete evidence" in data, failed=b"Failed" in data)


def on_failure(fd, data):
    report = dict(schema="bolt.local-exit-observation/1", original=markers(data))
    try:
        terminal = termios.tcgetattr(fd)[3]
        report.update(signals=bool(terminal & termios.ISIG), canonical=bool(terminal & termios.ICANON))
        # Only diagnose a sample the comparison has already failed. Never
        # return success or repeat a command, even if rendering catches up.
        extra = bytearray()
        deadline = time.monotonic() + 4
        while len(extra) < 65536:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([fd], [], [], left)[0]:
                break
            part = os.read(fd, 4096)
            if not part:
                break
            extra.extend(part)
            if base.session.AT_INPUT.search(extra):
                break
        report["late"] = markers(extra)
    except (OSError, termios.error):
        report["unavailable"] = True
    return report


def observed(fd, marker, seconds=4):
    try:
        return original(fd, marker, seconds)
    except (AssertionError, OSError) as exc:
        where = exc.__traceback__
        while where and where.tb_frame.f_code is not original.__code__:
            where = where.tb_next
        if where and "buf" in where.tb_frame.f_locals:
            print(json.dumps(on_failure(fd, where.tb_frame.f_locals["buf"]), sort_keys=True),
                  file=sys.stderr, flush=True)
        raise


def main():
    base.require(base.digest(base.HERE) == equal.METHOD, "Method changed")
    base.ARMS = equal.BUILDS
    base.driver = lambda: {**equal.methods(), str(HERE.relative_to(base.ROOT)): base.digest(HERE)}
    base.watched = equal.live_handles
    base.read_until = observed
    base.audit = equal.results
    base.main()


if __name__ == "__main__":
    main()
