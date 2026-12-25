#!/usr/bin/env python3
"""Audit saved terminal memory samples. Never start Bolt or replay a model request."""
import argparse
import hashlib
import json
from pathlib import Path
import re

from compare import distribution, require, sha


FIRST = "9a11bdc800c732c4aa6780085d9fe96d3771b5b4ce5f40f40075aa67822bdd8d"
PACED = "3abb4c46a9ef4071b1ca64a0744db36b0f5b47f9588d8410dd48decfcaeff71f"
PAGED = "4a9bed5f06e66f05dee1b5c1437ab174ea1fb9b7e1f8a28ef9e98159f408c347"
COUNTERS = ("Rss", "Pss", "Pss_Anon", "Pss_File", "Pss_Shmem", "SwapPss", "fds",
            "threads", "approx_hwm_kib")


def source_hash(mib):
    line = b"    total = price + delivery - voucher  # keep shipping\n"
    page = (line * ((1 << 20)//len(line) + 1))[:1 << 20]
    h = hashlib.sha256()
    for _ in range(mib):
        h.update(page)
    return h.hexdigest()


def processes(rows, n):
    require(len(rows) == n, "Missing process")
    for row in rows:
        require(all(type(row[k]) is int and row[k] >= 0 for k in COUNTERS)
                and 0 < row["Pss"] <= row["Rss"] and row["threads"] > 0 and row["fds"] > 0,
                "Missing or invalid memory sample")


def audit(path, binary=None, progress=False):
    with path.open("rb") as stream:
        rows = iter(map(json.loads, stream))
        header = next(rows)
        paged = header["script"] == PAGED
        modern = paged or header["script"] == PACED
        pages = header.get("pages") if paged else 1
        require(pages in (1,3) and ("pages" in header) == paged, "Wrong page count")
        count, mib = header["cycles"], header["size_mib"]
        interval = header["interval_ms"] if modern else 0
        require(header["schema"] == "bolt.terminal-churn/1" and header["script"] in (FIRST, PACED, PAGED)
                and header["page_bytes"] == 12288 and header["warmups"] == 5
                and 1 <= count <= 1000 and 1 <= mib <= 128 and 0 <= interval <= 3_600_000
                and re.fullmatch("[0-9a-f]{64}", header["binary"]), "Unknown recording profile")
        if binary is not None:
            require(header["binary"] == sha(binary), "Wrong executable")
        expected = source_hash(mib)
        output = []
        for arm in ([True] if interval else [False, True]):
            opening = next(rows, None)
            require(opening and opening["event"] == "warm" and opening["source"] == expected,
                    "Missing warm-up or wrong source")
            digests = opening["reply"] if paged else [opening["reply"]]
            require(isinstance(digests, list) and len(digests) == pages
                    and all(isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v) for v in digests)
                    and len(set(digests)) == pages, "Missing or repeated page")
            n, warm = opening["sessions"], opening["warm"]
            require(2 <= n <= 16 if arm else n == 1, "Different session count")
            processes(warm, n)
            processes(opening["initial"], n)
            baseline = sum(p["Pss"] for p in warm)
            times = []
            peak = baseline
            fd = growth = extra_threads = last_end = swap = 0
            for index in range(1, count + 1):
                event = next(rows, None)
                if event is None and progress and interval:
                    break
                require(event and event["event"] == "prompt" and event["sessions"] == n
                        and event["round"] == index and event["elapsed_ns"] > 0, "Incomplete prompt sequence")
                if paged:
                    require(event["reply"] == digests, "Terminal page changed")
                if modern:
                    require(event["at_ns"] >= max(last_end, interval*1_000_000*index),
                            "Incorrect pacing")
                    last_end = event["at_ns"] + event["elapsed_ns"]
                sample = event["processes"]
                processes(sample, n)
                peak = max(peak, sum(p["Pss"] for p in sample))
                for current, initial in zip(sample, warm, strict=True):
                    growth = max(growth, current["Pss"] - initial["Pss"])
                    fd = max(fd, current["fds"] - initial["fds"])
                    extra_threads = max(extra_threads, current["threads"] - initial["threads"])
                    swap = max(swap, current["SwapPss"])
                times.append(event["elapsed_ns"])
            result = dict(sessions=n, rounds=len(times), planned=count, pss_warm_kib=baseline,
                          prompt_pss_peak_kib=peak, largest_prompt_growth_kib=growth,
                          max_extra_threads=extra_threads, max_fd_delta=fd, max_swap_pss_kib=swap,
                          latency_ns=distribution(times))
            if paged:
                result.update(pages_per_round=pages, total_pages=len(times)*pages*n)
            summary = next(rows, None)
            if summary is None and progress and interval:
                return dict(complete=False, samples=[result])
            require(summary and summary["event"] == "summary" and summary["sessions"] == n
                    and summary["pss_warm_kib"] == baseline and summary["max_fd_delta"] == fd
                    and summary["prompt_pss_peak_kib"] == peak and summary["latency_ns"] == result["latency_ns"]
                    and (not modern or summary["duration_ns"] >= last_end)
                    and summary["pss_last_kib"] == baseline + sum(summary["pss_growth_kib"]),
                    "Missing or inconsistent summary")
            for key in ("pss_growth_kib", "fds_growth", "threads_growth", "approx_process_hwm_kib"):
                require(len(summary[key]) == n and all(type(v) is int for v in summary[key]),
                        "Incomplete final counters")
                result[key] = summary[key]
            result["pss_last_kib"] = summary["pss_last_kib"]
            result["duration_ns"] = summary.get("duration_ns")
            output.append(result)
        require(next(rows, None) is None, "Unexpected sample after completion")
    return dict(complete=True, samples=output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--binary", type=Path, help="Also compare the local executable hash")
    parser.add_argument("--progress", action="store_true", help="Report a paced prefix as incomplete")
    args = parser.parse_args()
    try:
        result = audit(args.capture, args.binary, args.progress)
    except (KeyError, ValueError, OSError, TypeError, StopIteration) as error:
        parser.error(f"Incomplete or invalid capture. {error}")
    print(json.dumps(result, indent=2))
    if not result["complete"]:
        raise SystemExit(5)
