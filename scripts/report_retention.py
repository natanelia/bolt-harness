#!/usr/bin/env python3
"""Replay the paced Linux retention captures. No controller is launched."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import stat

import check_churn
from compare import require


ROOT = Path(__file__).resolve().parents[1] / "evidence"
# Hash the original header and warm row together. This binds each run to its
# executable, driver, host, workload, source, ten baselines and three replies.
PROFILES = (
    ("Rust 7742182", "development/retention-rust-7742182-18h.jsonl", 216,
     "052323f666d86174bc7fdf58b6f7bb01c5bc813fa562ae35e823a6b3e015e105"),
    ("Alpha.7", "alpha7/terminal/soak.jsonl", 204,
     "2c6c9e57cd382da0257a5b1d7ea7c56a2bea97285285114715f58553b0e0e88f"),
    ("Alpha.8", "alpha8/terminal/soak.jsonl", 168,
     "297b44778b9f2149168fbd7dc39f2a86c3aa45a8fff78cdcaf037d60a9725bd2"),
)
ALPHA9 = ("Alpha.9", "alpha9/terminal/soak.jsonl", 252,
          "be8bc8e9e8c2ebb615dbfd9b2d0702838b5cbec70c4d8e891cb2be3a6e679830")
LIMIT = 1 << 20
NOTES = (
    "Ten independent Linux terminal controllers read a warm 4 MiB file. After five warm-ups, "
    "each round requests three distinct 12 KiB pages per controller at five-minute intervals.",
    "Round time spans submission through the last prompt across all ten terminals. "
    "Pacing and memory sampling are outside this interval. Percentiles use nearest rank.",
    "PSS totals sum the ten processes at a prompt. Anonymous and file-backed deltas compare "
    "the last prompt with warm-up. The separate final sample supplies total PSS and per-process growth.",
    "The final guard requires less than 2,048 KiB growth per process and no extra descriptors or "
    "threads. A complete record can fail this guard. Prompt sampling can miss transient peaks.",
    "File-backed PSS varies with sharing. Cgroup counters include other activity. These overlapping "
    "runs cover different time windows, with no model or guest. They cannot establish a release "
    "speedup, whole-workload memory, absence of leaks or a 48-hour soak.",
)


class Capture:
    """Give both passes the very same bounded bytes, even during --progress."""
    def __init__(self, path):
        require(stat.S_ISREG(path.lstat().st_mode), "Expected a regular retention capture")
        with path.open("rb") as stream:
            self.data = stream.read(LIMIT + 1)
        require(len(self.data) <= LIMIT and self.data.endswith(b"\n"), "Oversize or torn capture")

    def open(self, mode):
        require(mode == "rb", "Read-only replay")
        return BytesIO(self.data)


def unique(pairs):
    fields = dict(pairs)
    require(len(pairs) == len(fields), "Repeated JSON field")
    return fields


def audit(path, profile, *, progress=False):
    label, name, cycles, pin = profile
    capture = Capture(path)
    with capture.open("rb") as rows:
        first, second = rows.readline(), rows.readline()
        require(sha256(first + second).hexdigest() == pin, f"{label} recording identity changed")
        h, warm = json.loads(first), json.loads(second)["warm"]
        require((h["script"], h["interval_ms"], h["cycles"], h["pages"], h["size_mib"], len(warm))
                == (check_churn.PAGED, 300000, cycles, 3, 4, 10), "Wrong paced trial")
        replay = check_churn.audit(capture, progress=progress)
        sample, = replay["samples"]
        last, end = warm, 0
        for line in rows:
            row = json.loads(line, object_pairs_hook=unique)
            if row["event"] == "summary":
                break
            require(all(type(row[k]) is int for k in ("at_ns", "elapsed_ns", "round", "sessions")),
                    "Invalid timing or count")
            last = row["processes"]
            end = row["at_ns"] + row["elapsed_ns"]
    require(sample["total_pages"] == 30 * sample["rounds"], "Incorrect page count")
    complete = replay["complete"]
    guard = None
    if complete:
        require(type(sample["duration_ns"]) is int and sample["rounds"] == cycles,
                "Missing final time or round")
        for i, start in enumerate(warm):
            require(start["Pss"] + sample["pss_growth_kib"][i] > 0
                    and start["fds"] + sample["fds_growth"][i] > 0
                    and start["threads"] + sample["threads_growth"][i] > 0
                    and sample["approx_process_hwm_kib"][i] > 0, "Impossible final counter")
        guard = (max(sample["pss_growth_kib"]) < 2048 and max(sample["fds_growth"]) <= 0
                 and max(sample["threads_growth"]) <= 0)

    def total(phase, key):
        return sum(p[key] for p in phase)

    return dict(build=label, evidence=name, capture_sha256=sha256(capture.data).hexdigest(),
                binary=h["binary"], driver=h["script"], cpu=h["cpu"], kernel=h["kernel"],
                machine=h["machine"], complete=complete, final_guard=guard, **sample,
                last_prompt_end_ns=end, last_prompt_pss_kib=total(last, "Pss"),
                warm_fds=total(warm, "fds"), warm_threads=total(warm, "threads"),
                prompt_anon_delta_kib=total(last, "Pss_Anon") - total(warm, "Pss_Anon"),
                prompt_file_delta_kib=total(last, "Pss_File") - total(warm, "Pss_File"))


def status(rows):
    if any(r["final_guard"] is False for r in rows):
        return 1
    return 0 if all(r["complete"] for r in rows) else 5


def markdown(rows):
    first = rows[0]
    yield "# Paced terminal retention"
    yield ""
    yield f'{first["cpu"]} · Linux {first["kernel"]} · {first["machine"]}'
    yield ""
    yield "| Build | Rounds | Pages | Hours observed | p50 ms | p95 ms | Final guard |"
    yield "| --- | ---: | ---: | ---: | ---: | ---: | --- |"
    for r in rows:
        ns = r.get("duration_ns", r["last_prompt_end_ns"])
        timing = r["latency_ns"]
        times = f'{timing["p50"]/1e6:.3f} | {timing["p95"]/1e6:.3f}' if timing else "— | —"
        verdict = {True: "Passed", False: "Failed", None: "Incomplete"}[r["final_guard"]]
        yield (f'| {r["build"]} | {r["rounds"]}/{r["planned"]} | {r["total_pages"]:,} | '
               f'{ns/3.6e12:.3f} | {times} | {verdict} |')
    yield ""
    yield "## Memory in KiB"
    yield ""
    yield "| Build | Warm PSS | Prompt peak | Last prompt | Δ anonymous | Δ file | Final PSS | Largest final Δ per process |"
    yield "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"
    for r in rows:
        final = f'{r["pss_last_kib"]:,} | {max(r["pss_growth_kib"]):+,}' if r["complete"] else "— | —"
        yield (f'| {r["build"]} | {r["pss_warm_kib"]:,} | {r["prompt_pss_peak_kib"]:,} | '
               f'{r["last_prompt_pss_kib"]:,} | {r["prompt_anon_delta_kib"]:+,} | '
               f'{r["prompt_file_delta_kib"]:+,} | {final} |')
    yield ""
    yield "## Resource use across the ten terminals"
    yield ""
    yield "Counts sum the ten terminals at warm-up and finish. Deltas are the largest increase for any one terminal."
    yield ""
    yield "| Build | FDs | Threads | Prompt Δ PSS KiB | Prompt Δ FDs | Prompt Δ threads | Final Δ FDs | Final Δ threads | Peak swap KiB |"
    yield "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"
    for r in rows:
        fds, threads = r["warm_fds"], r["warm_threads"]
        counts = (f'{fds} → {fds + sum(r["fds_growth"])} | {threads} → {threads + sum(r["threads_growth"])}'
                  if r["complete"] else f"{fds} → — | {threads} → —")
        final = f'{max(r["fds_growth"]):+} | {max(r["threads_growth"]):+}' if r["complete"] else "— | —"
        yield (f'| {r["build"]} | {counts} | {r["largest_prompt_growth_kib"]} | {r["max_fd_delta"]} | '
               f'{r["max_extra_threads"]} | {final} | {r["max_swap_pss_kib"]} |')
    yield ""
    for note in NOTES:
        yield "- " + note


def captures(paths, include_nine):
    profiles = (*PROFILES, ALPHA9) if include_nine else PROFILES
    selected = paths or [ROOT / p[1] for p in profiles]
    require(len(selected) == len(profiles),
            "Supply the captures in order for " + ", ".join(p[0] for p in profiles))
    return zip(selected, profiles, strict=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", type=Path, nargs="*", help="Optional paths in Rust, alpha.7, alpha.8 order, then alpha.9 if selected")
    parser.add_argument("--alpha9", action="store_true", help="Include the 21-hour alpha.9 exercise")
    parser.add_argument("--progress", action="store_true", help="Allow incomplete prefixes with exit 5")
    parser.add_argument("--json", action="store_true", help="Include raw counter vectors and capture hashes")
    args = parser.parse_args()
    try:
        inputs = captures(args.captures, args.alpha9)
        rows = [audit(p, profile, progress=args.progress) for p, profile in inputs]
    except (KeyError, ValueError, TypeError, OSError, StopIteration) as error:
        parser.error(f"Retention replay failed. {error}")
    if args.json:
        print(json.dumps(dict(schema="bolt.paced-retention/1", runs=rows, notes=NOTES), indent=2))
    else:
        print("\n".join(markdown(rows)))
    return status(rows)


if __name__ == "__main__":
    raise SystemExit(main())
