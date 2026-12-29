"""Validate the complete alpha.16 trial sequence and compute the published figures."""
import json
from pathlib import Path
from random import Random
from statistics import median_low

NAMES = {"bolt": "Bolt", "pi": "Pi", "codex": "Codex", "claude": "Claude Code", "agy": "Antigravity"}
VERSIONS = {"bolt": "5.0.0-alpha.16", "codex": "codex-cli 0.172.0-alpha.2",
            "pi": "1.12.0", "claude": "2.1.358 (Claude Code)", "agy": "1.6.4"}
BOLT = "266cc30836faa67862528bc1aa5bb704492bde6a92b868040d95b414c3ae3a17"


def require(valid, message):
    if not valid:
        raise ValueError(message)


def positive(x):
    return type(x) is int and x > 0


def pss(reading):
    require(reading["status"] == "sampled" and reading["swap_pss_kib"] == 0
            and positive(reading["processes"]) and positive(reading["pss_kib"])
            and reading["rss_kib"] >= reading["pss_kib"], "Invalid memory sample")
    return reading["pss_kib"]


def aggregate(raw):
    head, *rows, end = map(json.loads, raw.splitlines())
    require(head["schema"] == "bolt.chats/1" and head["versions"] == VERSIONS
            and head["binaries"]["bolt"]["sha256"] == BOLT and head["cycles"] == 100
            and head["machine"] == "x86_64" and head["seed"] == 949028
            and head["cpu_max"] == "400000 100000" and "8573C" in head["cpu"]
            and len(rows) == 405 and len(end["end_load"]) == 3, "Incomplete or incompatible study")
    values = {key: {arm: [] for arm in NAMES if arm != "agy"} for key in ("ten", "one", "start")}
    rng = Random(head["seed"])
    records = iter(rows)
    for cycle in range(101):
        arms = [arm for arm in NAMES if not cycle or arm != "agy"]
        rng.shuffle(arms)
        for arm in arms:
            row = next(records)
            require(row["cycle"] == cycle and row["arm"] == arm, "Wrong order or duplicate")
            if arm == "agy":
                require(row["status"] == "login" and positive(row["login_ns"]) and "ten" not in row,
                        "Review Antigravity eligibility")
                continue
            require(row["status"] == "editor" and positive(row["prompt_ns"])
                    and row["echo_ns"] > row["prompt_ns"], "Missing editor confirmation")
            if cycle:
                values["start"][arm].append(row["prompt_ns"] / 1e6)
            if cycle % 10 == 0:
                require(len(row["ten"]) == len(row["echoes_ns"]) == 10
                        and row["echoes_ns"][0] == row["echo_ns"]
                        and all(map(positive, row["echoes_ns"])), "Incomplete ten-chat group")
                solo = pss(row["one"])
                ten = sum(map(pss, row["ten"]))
                if cycle:
                    values["one"][arm].append(solo / 1024)
                    values["ten"][arm].append(ten / 1024)
            else:
                require("ten" not in row and "one" not in row, "Extra memory observation")
    return {key: {arm: (median_low(v), min(v), max(v)) for arm, v in by_arm.items()}
            for key, by_arm in values.items()}


if __name__ == "__main__":
    source = Path(__file__).resolve().parents[1] / "evidence/alpha16/chat-trials.jsonl"
    print(json.dumps(aggregate(source.read_bytes()), indent=2))
