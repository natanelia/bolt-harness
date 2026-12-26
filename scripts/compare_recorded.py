#!/usr/bin/env python3
"""Show the four recorded alpha.7 CLI comparisons. No CLI is launched."""
from pathlib import Path
import sys

import audit_offline
import bench_cli
import bench_edit_task
import bench_first_screen
import bench_read_task
from compare import require

CLI = Path(__file__).resolve().parents[1] / "evidence/alpha7/cli"
NAMES = {"bolt": "Bolt", "codex": "Codex", "agy": "Antigravity", "claude": "Claude Code", "pi": "Pi"}


def same_tools(header, commands):
    """Match measured executables and the installed Pi distribution across scenarios."""
    require(header["cycles"] == commands["cycles"] == 100, "Expected 100 measured rounds per CLI")
    for arm, exe in header["binaries"].items():
        control = commands["binaries"][arm]
        require(header["versions"][arm] == control["version"]
                and all(exe[k] == control[k] for k in ("sha256", "bytes")), f"Mismatched {arm} build")
        if arm == "pi":
            require(exe["modules"] == control["modules"]
                    and all(exe["node"][k] == control["node"][k] for k in ("sha256", "bytes"))
                    and header["versions"].get("node", control["node"]["version"]) == control["node"]["version"],
                    "Mismatched Pi runtime")


def report(directory):
    """Finish all audits before displaying the first comparison."""
    head, commands = bench_cli.audit(directory / "commands.jsonl")
    require(head["binaries"]["bolt"]["sha256"] == audit_offline.binary_id(directory, None),
            "A different Bolt build ran the commands")
    terminal, screens = bench_first_screen.audit(directory / "terminal.jsonl")
    read, reads = bench_read_task.audit(directory / "read-task.jsonl")
    edit, edits = bench_edit_task.audit(directory / "edit-task.jsonl")
    for scenario in (terminal, read, edit):
        same_tools(scenario, head)
        require(scenario["binaries"]["codex"]["package"] == terminal["binaries"]["codex"]["package"],
                "Mismatched Codex package")

    def ms(stat):
        if stat is None:
            return "—"
        return "/".join(f"{stat[key] / 1e6:.2f}" for key in ("p50", "p95"))

    lines = ["Recorded on Linux x86-64 · 100 trials each · p50/p95 in milliseconds",
             f"{'CLI':12}{'--help':>17}{'Screen':>17}{'Read':>17}{'Edit':>17}"]
    for arm, name in NAMES.items():
        values = (commands["--help"][arm]["wall_ns"], screens[arm]["screen_ns"],
                  reads[arm]["evidence_ns"] if arm != "agy" else None,
                  edits[arm]["result_ns"] if arm != "agy" else None)
        lines.append(f"{name:12}" + "".join(f"{ms(stat):>17}" for stat in values))
    lines.extend([
        "",
        "Screen means editor for Bolt and Pi, sign-in for Codex and Antigravity.",
        "Claude Code reached only an offline warning. Antigravity had no tested",
        "offline route for the file tasks. A dash marks unavailable measurements.",
        "Read ends at exact source evidence. Edit ends at the final result.",
        "Bolt produced a checked private patch. Peers edited disposable files.",
        "Providers were scripted. Codex could use fallback model metadata.",
        "",
        "Median peak RSS for --help in MiB · includes reaped children via wait4",
        "  ".join(f"{name} {commands['--help'][arm]['maxrss_kib']['p50'] / 1024:.2f}"
                  for arm, name in NAMES.items()),
        "See evidence/alpha7/cli for versions, raw records and measurement limits.",
    ])
    return "\n".join(lines)


if __name__ == "__main__":
    if len(sys.argv) != 1:
        sys.exit("Use ./compare.sh --recorded alone.")
    try:
        print(report(CLI))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        sys.exit("Incomplete or inconsistent CLI evidence. Use the full alpha.7 package.")
