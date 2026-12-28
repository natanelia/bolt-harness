#!/usr/bin/env python3
"""Check Bolt Local 0.3.0 against its recorded Linux app installation and optional archive."""
import argparse
import json
from pathlib import Path

import check_downloads11 as downloads
from release_bundle import exact, parse, read, require, sha, snapshot

NOTES = downloads.NOTES / "local"
REPORTS = {
    "audit": "0eac0c7cd9b032892f8adb905010b47211c6bc63663626847b0897f1805be741",
    "fixture": "9fc5e2e4c53427afd825951343c9d227488b62a9582d06a6f778fdd1f84936f1",
    "idle": "c292846c3b8b7624ed00dd56c52ee7a584d90928d1ab1ab1ad194e54f839be31",
    "infer": "0daee928230f6667150fa6de456f79a738ebf54359d50b31a902f367f5bc6c67",
}


def capture(folder, name):
    raw = read(folder / (name + ".json"), 8192)
    require(sha(raw) == REPORTS[name], "Changed local " + name + " report")
    return parse(raw)


def check_bytes(archive, record):
    # Hash bounded bytes only. Even a valid receipt must never cause an install.
    before = snapshot(archive)
    require(archive.name == record["file"] and before[-1] == record["bytes"], "Unexpected archive name or length")
    require(sha(read(archive, record["bytes"])) == record["sha256"], "Different local archive")
    require(snapshot(archive) == before, "Local archive changed while reading")


def audit(archive=None, *, folder=NOTES):
    release = downloads.gate.records()
    _, _, app = downloads.receipts(downloads.NOTES, release)
    record = capture(folder, "audit")
    require(record["app_sha256"] == app["sha256"] and record["terminal"] == release.linux["sha256"],
            "Companion and app releases disagree")
    for name in ("fixture", "idle", "infer"):
        run = capture(folder, name)
        exact({k: run[k] for k in record}, record, name + " bundle")
        restart = run["restart"]
        pins = restart["pins"]
        require(pins["bh"] == record["terminal"] and pins["bh-local"] == record["launcher"]
                and run["fixture"] is (name == "fixture") and restart["inference"] is (name == "infer")
                and restart["runs"][1]["answered"] is (name != "idle")
                and run["unchanged"] and restart["unchanged"], "Inconsistent local " + name + " restart")
        if name != "fixture":
            welcome = run["welcome"]
            require(welcome["model"] == restart["model"] and welcome["weights_bytes"] == restart["bytes"]
                    and welcome["question"] is (name == "infer")
                    and (name == "idle" or welcome["interpreter_stopped"])
                    and welcome["inactive_until_request"] and welcome["profile_unchanged"]
                    and welcome["source_unchanged"], "Inconsistent local " + name + " setup")
    if archive is not None:
        check_bytes(archive, record)
    return dict(schema="bolt.local-download-replay/1", release=downloads.CUT, app=app["archive"],
                record=record, reports=list(REPORTS), archive_checked=archive is not None,
                programs_executed=False, publisher_authenticated=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Also compare the exact compressed Bolt Local download")
    try:
        print(json.dumps(audit(parser.parse_args().archive), sort_keys=True))
    except (KeyError, OSError, ValueError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
