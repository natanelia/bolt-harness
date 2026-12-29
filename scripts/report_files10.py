#!/usr/bin/env python3
"""Replay alpha.10 through alpha.12 file workloads including the opt-in, three-reader trial."""
import argparse
import json
from pathlib import Path

from compare import require
import report_files9 as earlier
import report_prompt9 as controls

LAB = Path(__file__).resolve().parents[1] / "evidence/alpha10"
TREE = "find-4096-8192.jsonl"


def releases(release):
    from bench_typing10 import CONTROL_SHA256
    import check_release10 as base
    if release.version in ("5.0.0-alpha.11", "5.0.0-alpha.12"):
        import check_release11
        import check_release12
        if release.version == check_release12.VERSION:
            current, old = check_release12, check_release11.records()
            require(old.linux["sha256"] == check_release11.EXECUTABLE, "Unexpected alpha.11 control")
        else:
            current, old = check_release11, base.records(base.LAB, base.LAB / "inputs.json.gz")
            require(old.linux["sha256"] == base.archived10.LINUX, "Unexpected alpha.10 control")
        require(release.version == current.VERSION and release.linux["sha256"] == current.EXECUTABLE,
                "Unexpected trial controller")
        return dict(control=dict(version=old.version, checker=old.checker, **old.linux),
                    trial=dict(version=release.version, checker=release.checker, **release.linux))
    require(release.version == base.VERSION, "Choose a supported controller")
    control = controls.releases()["trial"]
    require(control["sha256"] == CONTROL_SHA256, "Unexpected previous Linux controller")
    return dict(control=control, trial=dict(version=release.version, checker=release.checker, **release.linux))


def replay(release):
    result = earlier.replay(release.path / "files", releases(release), historical=False)
    tree = result["searches"][TREE]
    require(set(tree["pss_kib"]) == {"four", "group", "parallel"} and
            set(tree["parallel_ns"]) == set(tree["wall_ns"]), "Missing optional reader")
    return result


def markdown(result):
    base = earlier.markdown(result)
    tree = result["searches"][TREE]
    rows = tree["parallel_ns"]
    optional = rows["parallel"]
    memory = tree["pss_kib"]["parallel"]
    lines = [
        "## Three concurrent readers on 8,192 files",
        "",
        "The same randomized rounds include one additional command, `/find-all --parallel`. "
        "Each invocation reported all 8,192 files in both passes. The default grouped path above "
        "still uses one reader. This comparison counts elapsed time and prompt PSS. It does not "
        "measure the readers' combined CPU time, which can rise with parallelism.",
        "",
        f'Parallel elapsed p50 / p95 was {optional["p50"]/1e6:.3f} / {optional["p95"]/1e6:.3f} ms. '
        f'PSS at the next prompt was {memory["p50"]/1024:.3f} / {memory["p95"]/1024:.3f} MiB.',
        "",
        "| Compared with | Parallel lower out of 100 | Median paired ratio |",
        "| --- | ---: | ---: |",
    ]
    for key, label in (("group", "Default grouped"), ("codex4", "Codex with four workers"),
                       ("rg4", "Direct ripgrep with four workers")):
        row = rows[key]
        lines.append(f'| {label} | {row["bolt_lower"]} | {row["paired_ratio"]["p50"]:.3f}× |')
    return base + "\n\n" + "\n".join(lines) + "\n"


if __name__ == "__main__":
    import check_release10
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--records", type=Path)
    versions = parser.add_mutually_exclusive_group()
    versions.add_argument("--alpha12", action="store_true", help="Compare alpha.12 with the packaged alpha.11 control")
    versions.add_argument("--alpha11", action="store_true", help="Compare alpha.11 with the packaged alpha.10 control")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        import check_release11
        import check_release12
        reader = check_release12 if args.alpha12 else check_release11 if args.alpha11 else check_release10
        current = reader.records(args.records or reader.LAB)
        check_release10.cli_check(current, current.path / "cli", None)
        report = replay(current)
        print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False) if args.json else markdown(report).rstrip())
    except (OSError, ValueError, KeyError, TypeError, StopIteration, AttributeError) as error:
        parser.exit(1, "File report withheld. " + ascii(str(error))[:400] + "\n")
