#!/usr/bin/env python3
"""Clock Bolt alpha.12 session listing, editable recovery and full audit in one Linux CPU set."""
import argparse
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import stat
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
from bench_session_window import digest, encode, read_report, require, sha
from check_release12 import CONTROLLER, EXECUTABLE, VERSION

# The recorded driver has release-specific module globals. Isolate its copy
# so that the same Python process can verify alpha.10, .11 and .12 together.
BASE = HERE.with_name("bench_recovery10.py")
require(sha(BASE) == "5091f1b605ffcaed2c4a466e482f39df74a79896591193edd20b2c87983c9bdb",
        "Review recovery protocol before changing the driver")
spec = spec_from_file_location("_recovery12", BASE)
driver = module_from_spec(spec)
spec.loader.exec_module(driver)
driver.ui = SimpleNamespace(**{**vars(driver.ui), "VERSION": VERSION})
driver.SCHEMA = "bolt.recovery/12"
driver.BUILD = dict(revision=CONTROLLER, sha256=EXECUTABLE, version="bh " + VERSION)
_protocol = driver.protocol


def protocol(smoke):
    plan = _protocol(smoke)
    plan["tools"][HERE.name] = sha(HERE)
    return plan


driver.protocol = protocol
audit = driver.audit


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary", type=Path, help="Pinned alpha.12 release for capture only")
    p.add_argument("--workers", type=int, help="Parallel setup workers, default 3")
    p.add_argument("--smoke", action="store_true", help="Small setup only, excluded from timing results")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path, help="Capture a new report")
    group.add_argument("--audit", type=Path, help="Validate a report offline")
    opts = p.parse_args()
    try:
        if opts.audit:
            require(opts.binary is None and opts.workers is None, "Offline replay takes no executable or workers")
            require(stat.S_ISREG(opts.audit.lstat().st_mode), "Expected regular report")
            result = audit(read_report(opts.audit), opts.smoke)
        else:
            require(opts.binary and opts.binary.is_file() and sha(opts.binary) == EXECUTABLE,
                    "Capture requires the frozen alpha.12 Linux executable")
            require(not os.path.lexists(opts.out) and opts.out.parent.is_dir(), "Choose a new report path")
            with tempfile.TemporaryDirectory(prefix="bolt-recovery12-", dir="/tmp") as temp:
                report = driver.capture(opts.binary, Path(temp), 3 if opts.workers is None else opts.workers, opts.smoke)
            result = audit(report, opts.smoke)
            raw = encode(dict(report, sha256=digest(report))) + b"\n"
            require(len(raw) <= 2 * 1024 * 1024, "Oversized recovery report")
            with os.fdopen(os.open(opts.out, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600), "wb") as sink:
                require(sink.write(raw) == len(raw), "Incomplete recovery report")
        print(json.dumps(result, sort_keys=True))
    except (OSError, ValueError, TypeError, KeyError, IndexError, RecursionError, OverflowError,
            AssertionError, struct.error, subprocess.SubprocessError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
