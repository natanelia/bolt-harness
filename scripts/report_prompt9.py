#!/usr/bin/env python3
"""Compare previously recorded alpha.8 and alpha.9 terminal trials. No CLI is started."""
import argparse
from contextlib import redirect_stdout
import json
from pathlib import Path

from audit_offline import sha
import audit_platforms8 as previous
from audit_terminal import header
import bench_layout as layout
import bench_welcome as welcome
from recorded_drivers import historical_recorder
import check_alpha9 as current
from compare import distribution, require

TRIALS = 100
COPIES = 8
ARMS = layout.ARMS
KINDS = (
    ("start.jsonl", welcome, welcome.SCHEMA),
    ("preview.jsonl", welcome, welcome.CONTINUOUS),
    ("layout.jsonl", layout, layout.SCHEMA),
)


def releases():
    _, old, profile, _, _, stamp = previous.records(previous.LAB)
    require(stamp == previous.PIN[0], "Unexpected alpha.8 release evidence")
    new = current.audit()
    return {arm: dict(version=info["version"], checker=info["checker"],
                      sha256=binary["sha256"], bytes=binary["bytes"])
            for arm, info, binary in (("control", profile, old[current.NATIVE]),
                                      ("trial", new, new["targets"][current.NATIVE]))}


def summarize(samples, field, stage=None):
    def values(arm):
        return [(row[stage] if stage else row)[field] for row in samples[arm]]
    # Replay already established the same cycles in the same order. Compare
    # each pair before computing percentiles. Group medians need not add up.
    a, b = map(values, ARMS)
    return dict(control=distribution(a), trial=distribution(b),
                paired_delta=distribution(y - x for x, y in zip(a, b, strict=True)))


def memory(rows, stage):
    return {k: summarize(rows, k, stage) for k in ("Pss", "Rss", "Pss_File", "Pss_Anon",
                                                  "Pss_Shmem", "SwapPss", "fds", "threads")}


def replay(folder, pins):
    builds = {arm: pins[arm]["sha256"] for arm in ARMS}
    require(builds["control"] != builds["trial"], "Expected two different builds")
    captures, host, rows = {}, {}, {}
    for name, driver, schema in KINDS:
        path = folder / name
        script = historical_recorder(welcome) if driver is welcome else sha(Path(driver.__file__))
        h = header(path, binaries=builds, script=script, schema=schema, cycles=TRIALS, copies=COPIES)
        require(len(h["platform"]) == 3 and h["platform"][::2] == ["Linux", "x86_64"]
                and isinstance(h["platform"][1], str) and h["platform"][1], "Expected Linux x86-64")
        observed = dict(platform=h["platform"], memory_limit=h["before"]["memory_limit"])
        if driver is welcome:
            observed.update(cpu=h["cpu"], quota=h["quota"])
        require(all(host.setdefault(k, v) == v for k, v in observed.items()), "Different host or budget")
        raw = sha(path)
        if driver is welcome:
            data = driver.audit(path, require_continuous=schema == driver.CONTINUOUS)
            for (form, arm), samples in data.items():
                require(len(samples) == TRIALS and all(r["release"] == pins[arm]["version"] for r in samples),
                        "Wrong editor version or sample count")
        else:
            with redirect_stdout(None):
                data = layout.audit(path)
            for arm in ARMS:
                require(len(data[arm]) == TRIALS and all(r["checker"] == pins[arm]["checker"] for r in data[arm]),
                        "Unexpected citation checker or sample count")
        require(raw == sha(path), "Changed report during replay")
        captures[name] = dict(sha256=raw, script=script)
        rows[name] = data
    require(isinstance(host["cpu"], str) and host["cpu"], "Unknown CPU")
    editor = {}
    for form in welcome.FORMS:
        start = {a: rows["start.jsonl"][form, a] for a in ARMS}
        preview = {a: rows["preview.jsonl"][form, a] for a in ARMS}
        editor[form] = dict(prompt_ns=summarize(start, "start_ns"), preview_ns=summarize(preview, "elapsed_ns"),
                            prompt=memory(start, "prompt"), preview=memory(start, "preview"))
    plain = rows["layout.jsonl"]
    return dict(schema="bolt.terminal-comparison/1", pairs=TRIALS, copies=COPIES, host=host,
                releases=pins, captures=captures, editor=editor,
                layout=dict(plain_prompt_ns=summarize(plain, "start_ns"),
                            **{stage: memory(plain, stage) for stage in layout.STAGES}))


def markdown(result):
    def times(x):
        return f'{x["p50"]/1e6:.3f} / {x["p95"]/1e6:.3f}'

    def memory_values(x):
        return f'{x["p50"]:,} / {x["p95"]:,}'

    lines = ["# Linux terminal comparison", "",
             f'Timing and controller-memory cells show p50 / p95 across {result["pairs"]} pairs. The final table shows medians. Δ is alpha.9 minus alpha.8 within each pair.',
             f'Each condition excluded one warm-up and rotated {result["copies"]} copies per build.', "",
             "| Elapsed time in ms | Alpha.8 | Alpha.9 | Δ ms |",
             "| --- | ---: | ---: | ---: |"]
    counters = []
    for form, entry in result["editor"].items():
        label = "bh" if form == "bh" else "bh " + form
        for metric, phase in (("prompt_ns", "prompt"), ("preview_ns", "through preview")):
            metric = entry[metric]
            lines.append(f'| `{label}` {phase} | {times(metric["control"])} | {times(metric["trial"])} '
                         f'| {times(metric["paired_delta"])} |')
        counters.extend((f"`{label}` {stage}", entry[stage]) for stage in welcome.STAGES)
    counters.extend((label, result["layout"][stage])
                    for stage, label in zip(layout.STAGES, ("Plain prompt", "Plain preview",
                                                             "Before citation", "After citation"), strict=True))
    lines += ["", "| Controller memory in KiB | PSS alpha.8 | PSS alpha.9 | Δ PSS | RSS alpha.8 | RSS alpha.9 |",
              "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for label, samples in counters:
        pss, rss = samples["Pss"], samples["Rss"]
        cells = [memory_values(x) for x in (pss["control"], pss["trial"], pss["paired_delta"],
                                             rss["control"], rss["trial"])]
        lines.append("| " + " | ".join([label, *cells]) + " |")
    lines += ["", "| Median PSS in KiB | File alpha.8 | File alpha.9 | Anonymous alpha.8 | Anonymous alpha.9 |",
              "| --- | ---: | ---: | ---: | ---: |"]
    for phase in welcome.STAGES:
        samples = result["editor"]["bh"][phase]
        cells = [f'{samples[k][a]["p50"]:,}' for k in ("Pss_File", "Pss_Anon") for a in ARMS]
        lines.append("| `bh` " + phase + " | " + " | ".join(cells) + " |")
    lines.extend(["", "Editor prompt and memory use the run with a prompt sample. Time through preview comes "
                  "from a separate uninterrupted launch, read grant and live file view. Timings end at the PTY.",
                  "", "The plain prompt already has a read grant. The citation uses a separate process. "
                  "PSS apportions shared pages. RSS counts every resident page mapped into the process. "
                  "These snapshots exclude the driver, kernel buffers, guest and inference.",
                  "", "Blocked output and cancellation have their own measurements."])
    return "\n".join(lines)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--folder", type=Path, default=current.LAB / "terminal")
    cli.add_argument("--json", action="store_true")
    args = cli.parse_args()
    try:
        result = replay(args.folder, releases())
        print(json.dumps(result, sort_keys=True, indent=2, allow_nan=False) if args.json else markdown(result))
    except (ValueError, OSError, TypeError, KeyError, IndexError, AttributeError, StopIteration, RecursionError) as exc:
        cli.error(f"Incomplete or inconsistent comparison. {exc}")
