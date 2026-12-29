"""Read the Linux companion's setup, restart and real inference evidence without running it."""
import re

from release_bundle import MIB, encode, exact, parse, read, require, sha, snapshot

NAMES = ("audit", "fixture", "idle", "infer")


def load(folder):
    return {name: read(folder / (name + ".json"), 32 * 1024) for name in NAMES}


def fingerprint(records):
    return sha(encode({name: sha(records[name]) for name in NAMES}))


def check_bytes(archive, record):
    # Hash bounded bytes only. Even a valid receipt must never cause an install.
    before = snapshot(archive)
    require(archive.name == record["file"] and before[-1] == record["bytes"], "Unexpected archive name or length")
    require(sha(read(archive, record["bytes"])) == record["sha256"], "Different local archive")
    require(snapshot(archive) == before, "Local archive changed while reading")


def verify(records, pin, filename, install, launch, archive=None):
    require(fingerprint(records) == pin, "Companion evidence differs")
    metadata = parse(records["audit"])
    require(metadata["file"] == filename and re.fullmatch(r"[a-f0-9]{64}", metadata["sha256"])
            and 0 < metadata["bytes"] <= 20 * MIB and metadata["files"] == install["files"] + 3
            and metadata["app_sha256"] == install["sha256"] and metadata["launcher"] == launch["launcher"]
            and metadata["terminal"] == install["installation"]["host"]["binary_sha256"],
            "Unexpected Linux companion")
    pins = None
    for name in NAMES[1:]:
        data = parse(records[name])
        exact({key: data[key] for key in metadata}, metadata, "companion identity")
        fixture = name == "fixture"
        infer = name == "infer"
        answered = name != "idle"
        restart = data["restart"]
        require(data["fixture"] is fixture and data["first_request"] is answered and data["unchanged"] is True
                and data["dependency_notices"] == 30 and data["shutdown"] == ["SIGKILL", "/exit"]
                and restart["schema"] == "bolt.local-restart/1" and restart["unchanged"] is True
                and restart["inference"] is infer and restart["model"] == (None if fixture else launch["model"]),
                "Incomplete local restart")
        if pins is None:
            pins = restart["pins"]
            require(pins["bh"] == metadata["terminal"] and pins["bh-local"] == metadata["launcher"],
                    "Different local programs")
        exact(restart["pins"], pins, "local program and test pins")
        lost, fresh = restart["runs"]
        require(lost["crash"] is True and lost["answered"] is False and fresh["crash"] is False
                and fresh["answered"] is answered and (not answered or fresh["cited"] is True),
                "Wrong local recovery")
        if fixture:
            require("welcome" not in data and restart["bytes"] is None, "Unexpected model in fixture")
            continue
        welcome = data["welcome"]
        require(welcome["schema"] == "bolt.local.welcome/2" and welcome["model"] == launch["model"]
                and welcome["weights_bytes"] == restart["bytes"] > 0 and welcome["question"] is infer
                and welcome["clean_exits"] == 2 and all(welcome[key] is True for key in (
                    "inactive_until_request", "profile_saved", "profile_unchanged", "source_unchanged",
                    "immediate_reopen", "supervised")), "Unexpected saved local profile")
        if infer:
            cancelled = fresh["cancel"]
            require(cancelled["percent"] == 25 and 0 < cancelled["offset"] <= cancelled["partial_rchar"]
                    < restart["bytes"] <= fresh["fresh_rchar"] and welcome["expected_value"] is True
                    and welcome["cited"] is True and welcome["interpreter_stopped"] is True,
                    "Incomplete cancellation or missing answer")
    if archive is not None:
        check_bytes(archive, metadata)
    return dict(file=filename, sha256=metadata["sha256"], archive_checked=archive is not None,
                reports_checked=len(NAMES))
