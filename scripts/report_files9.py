#!/usr/bin/env python3
"""Replay the six literal searches, targeted reads and separate child-memory trial without running a CLI."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

from audit_platforms import read
import bench_cli
import bench_find_all as search
import bench_ranges as ranges
from compare import distribution, require
from compare_recorded import check_commands
from report_prompt9 import current, releases
from site_evidence import file_profile, measured

SHAPES = ((128, 1), (8192, 1), (32768, 1), (4096, 1), (4096, 1024), (4096, 8192))
# Keep the same two direct controls as the archived alpha.8 trial.
DIRECT = {
    "rg": dict(version="ripgrep 15.2.0 (rev e89fff89ac)",
               sha256="e62198eb19b136b88c330af83647b5a962cb99b6b1f066758568f12de1974849"),
    "sed": dict(version="/usr/bin/sed (GNU sed) 4.9",
                sha256="69ff7292c0d081bdf5866bc84dde96d5a14f4a7deafeb9483739be68c48ac2b3"),
}


class Capture:
    """The input to the driver audit and to the paired summary must be the same bytes."""
    def __init__(self, path):
        self.raw = read(path, limit=512 * 1024)
        self.sha256 = sha256(self.raw).hexdigest()

    def open(self, mode="rb"):
        return BytesIO(self.raw)

    def records(self):
        for line in self.open():
            record = json.loads(line)
            require(isinstance(record, dict) and bench_cli.encode(record) == line, "Invalid file measurement")
            yield record


def reference(folder):
    raw = Capture(folder.parent / "cli/commands.jsonl")
    head, _ = bench_cli.audit(raw)
    return head, raw.sha256


def bind(head, pins):
    trial = pins["trial"]
    require(head["cycles"] == 100 and type(trial["bytes"]) is int and isinstance(trial["version"], str)
            and isinstance(pins["control"]["version"], str) and trial["sha256"] != pins["control"]["sha256"]
            and head["binaries"]["bolt"] == dict(version="bh " + trial["version"],
                                                  bytes=trial["bytes"], sha256=trial["sha256"]),
            "CLI measurements require the selected release and a distinct control")


def readers(files, historical):
    # The new third arm is eligible only for the 8,192-file fixture. The other
    # five searches and all historical captures use the original two paths.
    return search.LOCAL + (("parallel",) if files == 8192 and not historical else ())


def check_profile(h, end, head, pins, kib, files, peak, *, historical=True):
    check_commands(head)
    bind(head, pins)
    file_profile(h, head, search if files else ranges, historical=historical)
    arms = (list(readers(files, historical) + search.DIRECT + search.CODEX) if files else
            ["bolt", "control"] if peak else ["bolt", "sed", "codex"])
    require(h["arms"] == arms and (h["kib"], h.get("files")) == (kib, files)
            and all(type(h[k]) is int for k in ("kib", "cycles", "seed"))
            and (type(h["files"]) is int if files else h["schema"] == "bolt.ranges/1"),
            "Unexpected file workload or arms")
    a, b = (h["before"], end["after"]) if files else (h["initial"], end["final"])
    require(a["memory_limit"] == b["memory_limit"] == head["start"]["memory_limit"]
            and b["time_ns"] > a["time_ns"], "Different memory limit or missing interval")
    tools = {k: dict(version=v["version"], sha256=v["sha256"]) for k, v in head["binaries"].items()
             if k == "bolt" or (k == "codex" and not peak)}
    if peak:
        tools["control"] = dict(version="bh " + pins["control"]["version"], sha256=pins["control"]["sha256"])
        d = head["drivers"]
        require(h["driver"] == dict(source=d["wait4"], executable=d["launcher"], wait4=True)
                and h["driver"]["wait4"] is True, "Changed wait4 source or launcher")
    else:
        direct = "rg" if files else "sed"
        tools[direct] = DIRECT[direct]
        require(type(h["codex_ready_ns"]) is int and h["codex_ready_ns"] > 0, "Missing Codex setup")
        if files:
            require(type(h["bolt_ready_ns"]) is int and h["bolt_ready_ns"] > 0, "Missing Bolt setup")
        else:
            require(h["command"][0] == "/usr/bin/sed" and h["driver"] == {}, "Different sed command")
    require(set(h["binaries"]) == set(tools) and all(v.items() <= h["binaries"][k].items()
            and type(h["binaries"][k]["path_alias_warning"]) is bool for k, v in tools.items()),
            "Wrong tool or version in file trial")


def pss(row):
    p = row["process"]
    parts = sum(p[k] for k in ("Pss_File", "Pss_Anon", "Pss_Shmem"))
    require(all(type(n) is int and n >= 0 for n in p.values())
            and 0 < p["Pss"] <= p["Rss"] and 0 <= p["Pss"] - parts <= 3,
            "Invalid proportional memory sample")
    return p["Pss"]


def summarize(series, baseline):
    out = {}
    for key, values in series.items():
        pairs = list(zip(series[baseline], values, strict=True))
        require(len(pairs) == 100, "Missing paired measurements")
        arm = out[key] = distribution(values)
        if key != baseline:
            arm.update(bolt_lower=sum(a < b for a, b in pairs),
                       paired_ratio=distribution(a/b for a, b in pairs),
                       paired_delta=distribution(a-b for a, b in pairs))
    return out


def workload(path, head, pins, kib=32768, files=None, peak=False, *, historical=True):
    raw = Capture(path)
    h, *rows, end = raw.records()
    check_profile(h, end, head, pins, kib, files, peak, historical=historical)
    require(all(type(r["trial"]) is type(r["ns"]) is int for r in rows), "Non-integer sample")
    if files:
        require(all(all(type(v) is int for v in r["reads"] + r["calls_ns"])
                    for r in rows if r["arm"] in readers(files, historical)), "Invalid terminal sample")
    stats = search.audit(raw) if files else ranges.audit(raw, verbose=False)
    series = measured(rows, stats, h["arms"])
    out = dict(sha256=raw.sha256, script=h["script"], codex_ready_ns=h["codex_ready_ns"],
               wall_ns=summarize(series, "group" if files else "bolt"))
    if files:
        if "parallel" in series:
            out["parallel_ns"] = summarize(series, "parallel")
        out.update(bolt_ready_ns=h["bolt_ready_ns"], fixture=h["fixture"],
                   pss_kib={k: distribution(pss(r) for r in rows if r["trial"] and r["arm"] == k)
                            for k in readers(files, historical)})
        return out
    out["workload"] = {k: h[k] for k in ("source", "host", "output", "output_bytes", "lines")}
    if peak:
        out["driver"] = h["driver"]
        for field in ("maxrss_kib", "cpu_us"):
            out[field] = summarize({k: [r[field] for r in rows if r["trial"] and r["arm"] == k]
                                    for k in h["arms"]}, "bolt")
    else:
        for field in ("observed_us", "recheck_us"):
            out[field] = distribution(r[field] for r in rows if r["trial"] and r["arm"] == "bolt")
    return out


def replay(folder, pins, *, historical=True):
    head, digest = reference(folder)
    names = {f"find-{kib}-{files}.jsonl": (kib, files) for kib, files in SHAPES}
    require({p.name for p in folder.glob("*.jsonl")} == {*names, "excerpts.jsonl", "read-peak.jsonl"},
            "Unexpected or missing file cohort")
    searches = {n: workload(folder / n, head, pins, *shape, historical=historical) for n, shape in names.items()}
    excerpts = workload(folder / "excerpts.jsonl", head, pins, historical=historical)
    peak = workload(folder / "read-peak.jsonl", head, pins, peak=True, historical=historical)
    require(excerpts["workload"] == peak["workload"], "Different file content, host or selected lines")
    return dict(schema="bolt.file-report/1" if historical else "bolt.file-report/2", pins=pins, commands_sha256=digest, host=head["host"],
                memory_limit=head["start"]["memory_limit"], codex=head["binaries"]["codex"], direct=DIRECT,
                searches=searches, excerpts=excerpts, peak=peak)


def markdown(r):
    def show(v, scale=1e6):
        return " / ".join(str(v[k]) if scale == 1 else f'{v[k]/scale:.3f}' for k in ("p50", "p95"))

    def pair(v):
        return f'{v["bolt_lower"]} · {v["paired_ratio"]["p50"]:.3f}×'

    def table(headings, rows):
        sep = ["---", *(["---:"] * (len(headings)-1))]
        return "\n".join("| " + " | ".join(row) + " |" for row in (headings, sep, *rows))

    trial, old = (r["pins"][k]["version"] for k in ("trial", "control"))
    host = r["host"]
    arms = ("group", "four", "codex1", "codex4", "rg1", "rg4")
    headings = ["Separate", "Codex j1", "Codex j4", "Direct j1", "Direct j4"]
    times, ratios, setup = [], [], []
    for kib, files in SHAPES:
        name = f"find-{kib}-{files}.jsonl"
        result = r["searches"][name]
        label = f"[{kib:,} KiB · {files:,} file{'s' if files > 1 else ''}]({name})"
        wall = result["wall_ns"]
        times.append([label, *[show(wall[k]) for k in arms], show(result["pss_kib"]["group"], 1024)])
        ratios.append([label, *[pair(wall[k]) for k in arms[1:]]])
        setup.append([label, f'{result["bolt_ready_ns"]/1e6:.3f}', f'{result["codex_ready_ns"]/1e6:.3f}'])
    reads, peak = r["excerpts"], r["peak"]
    return "\n\n".join([
        "# Search and large-file excerpts",
        f'Bolt {trial} · {r["codex"]["version"]} · Linux {host["kernel"]} x86-64 · {host["cpu"]} · '
        f'{host["quota"]} CPU quota and period in µs · {int(r["memory_limit"])/2**30:g} GiB cgroup limit',
        "Each condition used a warm file cache and generated ASCII TypeScript. One warm-up preceded 100 "
        "randomized rounds. Times show p50 / p95 in ms by nearest rank. Paired cells show the number of "
        "rounds with a lower Bolt value and the median of the 100 Bolt-to-control ratios. No model ran.",
        "## Four literal queries",
        "A warm Bolt terminal runs `/find-all` or four separate `/find` commands, including rechecks. "
        "Times end at the next prompt. Selection and setup are excluded. "
        f'Both direct and warm Codex commands run {r["direct"]["rg"]["version"]} with one or four '
        "workers. Each path must find the first, middle and final identifiers and confirm one absence. "
        "Bolt also checks excerpts and revision continuity. Grouped PSS samples one Bolt process at the prompt.",
        table(["Selection", "Grouped", *headings, "Grouped PSS in MiB"], times),
        table(["Grouped vs", *headings], ratios),
        "One launch per condition, in ms, outside the measured rounds.",
        table(["Selection", "Bolt prompt", "Codex initialized"], setup),
        "## Eight excerpts from 32 MiB",
        "The [read trial](excerpts.jsonl) checks 2,048 bytes across eight disjoint four-line excerpts. "
        "A fresh Bolt command includes source screening, recheck, JSON decoding and range validation. "
        f'The same {r["direct"]["sed"]["version"]} command runs directly and through warm Codex. '
        f'Codex initialization took {reads["codex_ready_ns"]/1e6:.3f} ms once outside these timings.',
        table(["Path", "Elapsed ms", "Bolt lower · ratio"],
              [[k, show(v), pair(v) if k != "bolt" else "—"] for k, v in reads["wall_ns"].items()]),
        f'Bolt observation used {show(reads["observed_us"], 1000)} ms and recheck used '
        f'{show(reads["recheck_us"], 1000)} ms, both included above.',
        "## Separate child memory trial",
        "A [second run](read-peak.jsonl) uses the same excerpts and two Bolt releases. Linux `wait4` "
        "records peak RSS and CPU time of each freshly launched child. It excludes the launcher and "
        "reports no memory measurements for Codex or sed. Peak RSS counts shared resident pages in full.",
        table(["Build", "Child ms", "CPU ms", "Peak RSS in KiB"],
              [[version, show(peak["wall_ns"][arm]), show(peak["cpu_us"][arm], 1000),
                show(peak["maxrss_kib"][arm], 1)] for arm, version in (("bolt", trial), ("control", old))]),
        table([f"{trial} vs {old}", "Child time", "CPU time", "Peak RSS"],
              [["Lower · ratio", *[pair(peak[k]["control"]) for k in ("wall_ns", "cpu_us", "maxrss_kib")]]]),
    ])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=current.LAB / "files")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        result = replay(args.folder, releases())
        print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False) if args.json else markdown(result))
    except (ValueError, TypeError, OSError, KeyError, IndexError, AttributeError, StopIteration, RecursionError) as err:
        parser.error("File report withheld. " + str(err))
