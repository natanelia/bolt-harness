#!/usr/bin/env python3
"""Compare two alpha.10 layouts using identical, byte-checked Linux terminals."""
from hashlib import sha256
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3] / "scripts"))
import bench_welcome10 as welcome
from compare import require

CONTROL = "486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10"
RELEASE = "5.0.0-alpha.10"
REFERENCE = "73226fda1b23342af1b7b89a82b331eed1e531c802a87a7ffcf6dc1e00727f21"
PROTOCOL = dict(wrapper=sha256(HERE.read_bytes()).hexdigest(), prompt=REFERENCE, script=welcome.DRIVER_SHA,
                tty=welcome.PROTOCOL["tty"], terminal=welcome.TERMINAL_SHA)
require(welcome.SCRIPT_SHA == REFERENCE, "Unexpected terminal reference")

# Use a private driver so that the existing alpha.9/alpha.10 comparison and
# its archives cannot accidentally count this run as a release measurement.
driver = welcome.driver("layout")
driver.__doc__ = __doc__
driver.SCHEMA = "bolt.layout-pair/1"
driver.CONTINUOUS = "bolt.layout-wall/1"
driver.READY = welcome.READY
driver.check_start = welcome.trial_start
emit, read, measure = driver.record, driver.take, driver.measure


def check(hashes):
    require(hashes.get("control") == CONTROL and isinstance(hashes.get("trial"), str)
            and re.fullmatch("[0-9a-f]{64}", hashes["trial"]) and hashes["trial"] != CONTROL,
            "Use the exact alpha.10 Linux control and a different candidate")


def expected(revision, release):
    require(release == RELEASE, "Not the expected controller version")
    return welcome.expected(revision, RELEASE)


def record(sink, row):
    if "schema" in row:
        require(row.get("script") == PROTOCOL["script"], "Driver changed")
        check(row["binaries"])
        row = dict(row, **PROTOCOL)
    emit(sink, row)


def take(stream):
    row = read(stream)
    if "schema" in row:
        require(all(row.get(k) == v for k, v in PROTOCOL.items()), "Driver or terminal has changed")
        check(row["binaries"])
    return row


def capture(executables, *args, **kwargs):
    check({k: driver.digest(v) for k, v in executables.items()})
    return measure(executables, *args, **kwargs)


driver.expected, driver.record, driver.take, driver.measure = expected, record, take, capture

if __name__ == "__main__":
    driver.main()
