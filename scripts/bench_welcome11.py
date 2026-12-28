#!/usr/bin/env python3
"""Measure the alpha.11 prompt and one local read against the packaged alpha.10 control."""
from hashlib import sha256
from pathlib import Path

import archived10
import bench_welcome10 as old
from check_release11 import EXECUTABLE, VERSION
from compare import require

SCHEMA, CONTINUOUS = "bolt.welcome/7", "bolt.welcome/8"
RELEASES = dict(control=old.VERSION, trial=VERSION)
BINARIES = dict(control=archived10.LINUX, trial=EXECUTABLE)
PROTOCOL = dict(old.PROTOCOL, script=sha256(Path(__file__).read_bytes()).hexdigest(),
                editor=old.SCRIPT_SHA, releases=RELEASES, binaries=BINARIES)
require(old.SCRIPT_SHA == "73226fda1b23342af1b7b89a82b331eed1e531c802a87a7ffcf6dc1e00727f21"
        and len(VERSION) == len(old.VERSION), "Review welcome frame and driver before changing either release")

_driver = old.driver("11")
_record, _take = _driver.record, _driver.take


def expected(revision, release):
    require(release in RELEASES.values(), "Wrong release in welcome sample")
    banner, grant, result = old.expected(revision, old.VERSION)
    marker = ("v" + old.VERSION).encode()
    require(banner.count(marker) == 1, "Expected one version label")
    return banner.replace(marker, ("v" + release).encode()), grant, result


def check_start(greeting, revision):
    for release in RELEASES.values():
        wanted = expected(revision, release)
        if greeting == wanted[0]:
            return release, wanted
    raise ValueError("Unexpected initial editor frame")


def check(row):
    if "schema" in row:
        require(row["schema"] in (SCHEMA, CONTINUOUS) and all(row.get(k) == v for k, v in PROTOCOL.items()),
                "Unexpected welcome protocol, release or driver")
    if "arm" in row:
        require(row["arm"] in RELEASES and row.get("release") == RELEASES[row["arm"]],
                "Release does not match arm")


def record(sink, row):
    if "schema" in row:
        require(row["script"] == old.DRIVER_SHA and row["binaries"] == BINARIES, "Wrong welcome binaries or driver")
        row = dict(row, **PROTOCOL)
    check(row)
    _record(sink, row)


def take(source):
    row = _take(source)
    check(row)
    return row


# An isolated instance keeps both previous readers usable in this Python process.
_driver.SCHEMA, _driver.CONTINUOUS = SCHEMA, CONTINUOUS
_driver.READY, _driver.check_start = old.READY, check_start
_driver.expected, _driver.record, _driver.take = expected, record, take
_driver.__doc__ = __doc__
audit, FORMS = _driver.audit, _driver.FORMS


def summary(path, continuous):
    """Require the full trial and its exact clock form before reporting."""
    from bench_typing10 import distribution
    with path.open("rb") as stream:
        head = take(stream)
    require(head["platform"][2] == "x86_64" and head["cycles"] == 100 and head["copies"] == 8
            and head["schema"] == (CONTINUOUS if continuous else SCHEMA), "Unexpected Linux launch profile")
    groups = audit(path, require_continuous=continuous)
    metric = "elapsed_ns" if continuous else "start_ns"
    samples = {k: distribution(r[metric] for r in groups[k, "trial"]) for k in FORMS}
    return dict(pairs_per_form=head["cycles"], copies=head["copies"], metric=metric, candidate=samples)


if __name__ == "__main__":
    _driver.main()
