#!/usr/bin/env python3
"""Replay one release's CLI comparisons offline. No CLI is launched."""
from pathlib import Path
import sys

import audit_platforms
import bench_cli
import bench_edit_task
import bench_first_screen
import archived10
import bench_read_task
from compare import require

NAMES = {"bolt": "Bolt", "codex": "Codex", "agy": "Antigravity", "claude": "Claude Code", "pi": "Pi"}


# Keep the original byte-for-byte peer as inert data. A newer chat fixture
# must never be substituted for the driver that produced an archived result.
ARCHIVE_PEER = Path(__file__).resolve().parents[1] / "evidence/development/fixtures/local-peer-alpha7-9.py.txt"
ARCHIVE_EDIT = ARCHIVE_PEER.with_name("edit-task-peer-alpha7-9.py.txt")
HISTORIC_CLIENTS = {f"bh 5.0.0-alpha.{n}" for n in (7, 8, 9)}


def check_commands(header):
    """Bind the command capture to the bundled collector and wait4 source."""
    drivers = header["drivers"]
    require(header["schema"] == bench_cli.SCHEMA
            and drivers["script"] == bench_cli.digest(Path(bench_cli.__file__))
            and drivers["wait4"] == bench_cli.digest(bench_cli.SOURCE),
            "Mismatched CLI measurement sources")


def same_tools(header, commands):
    """Match the host, shared libraries, bundled measurement sources and CLI identities."""
    require(header["cycles"] == commands["cycles"] == 100, "Expected 100 measured rounds per CLI")
    require(bench_cli.encode(header["host"]) == bench_cli.encode(commands["host"]), "Different benchmark host")
    schema, drivers, common = header["schema"], header["drivers"], commands["drivers"]
    require(all(drivers[k] == common[k] for k in ("bwrap", "libraries")), "Different sandbox runtime")
    if schema in (bench_first_screen.SCHEMA, bench_first_screen.PSS_SCHEMA):
        expected = dict(script=bench_cli.digest(Path(bench_first_screen.__file__)), helper=common["script"],
                        reader=bench_cli.digest(bench_first_screen.SOURCE))
        if schema == bench_first_screen.PSS_SCHEMA:
            expected["pss_header"] = bench_cli.digest(bench_first_screen.PSS_HEADER)
        else:
            require("pss_header" not in drivers, "Unexpected memory sampling in timing trial")
    else:
        require(schema in (bench_read_task.SCHEMA, bench_edit_task.SCHEMA), "Unknown comparison scenario")
        local = ARCHIVE_PEER if header["versions"]["bolt"] in HISTORIC_CLIENTS else bench_read_task.LOCAL
        archived = (header["binaries"]["bolt"]["sha256"] == archived10.LINUX
                    and header["versions"]["bolt"] == "bh 5.0.0-alpha.10"
                    and drivers["local"] == archived10.pinned(local))
        peer_digest = archived10.recorder if archived else bench_cli.digest
        expected = dict(script=common["script"], wait4=common["wait4"],
                        bench=bench_cli.digest(Path(bench_read_task.__file__)),
                        tty=bench_cli.digest(Path(bench_first_screen.__file__)),
                        simulated=bench_cli.digest(bench_read_task.PEER), local=peer_digest(local),
                        audit=bench_cli.digest(Path(bench_read_task.oracle.__file__)))
        if schema == bench_edit_task.SCHEMA:
            worker = ARCHIVE_EDIT if header["versions"]["bolt"] in HISTORIC_CLIENTS else bench_edit_task.WORKER
            expected.update(edit_script=bench_cli.digest(bench_edit_task.DRIVER),
                            edit_worker=bench_cli.digest(worker),
                            edit_audit=bench_cli.digest(Path(bench_edit_task.oracle.__file__)),
                            revision_codec=bench_cli.digest(Path(bench_edit_task.revisions.__file__)))
    require(expected.items() <= drivers.items(), "Mismatched scenario measurement sources")
    for arm, exe in header["binaries"].items():
        control = commands["binaries"][arm]
        require(header["versions"][arm] == control["version"]
                and all(exe[k] == control[k] for k in ("sha256", "bytes")), f"Mismatched {arm} build")
        if arm == "pi":
            require(exe["modules"] == control["modules"]
                    and all(exe["node"][k] == control["node"][k] for k in ("sha256", "bytes"))
                    and header["versions"].get("node", control["node"]["version"]) == control["node"]["version"],
                    "Mismatched Pi runtime")


def same_runtime(terminal, memory, read, edit):
    """Join the extra runtime components that the command-only sandbox never used."""
    require(all(memory[k] == terminal[k] for k in ("binaries", "versions", "markers", "environment"))
            and memory["drivers"]["runtime"] == terminal["drivers"]["runtime"], "Mismatched memory trial")
    # The edit workload extends the read workload with its own worker and checks.
    # Only this pair uses an identical compiled launcher.
    require(read["binaries"] == edit["binaries"] and read["drivers"].items() <= edit["drivers"].items(),
            "Mismatched read and edit runtimes")
    require(terminal["drivers"]["runtime"].items() <= read["drivers"]["runtime"].items()
            and terminal["binaries"]["codex"]["package"] == read["binaries"]["codex"]["package"],
            "Mismatched terminal dependencies or Codex package")


def select_release(historical, *, latest=False):
    """The one-argument API still addresses the archived alpha.7 and alpha.8 pair."""
    version = audit_platforms.version_at(audit_platforms.ROOT)
    if historical or version == audit_platforms.VERSION:
        return audit_platforms
    import audit_platforms8
    import compare_release9
    # Alpha.10 ships an explicitly historical alpha.9 comparison. The
    # displayed version and SHAs always come from that audited capture.
    require(version in (audit_platforms8.VERSION, compare_release9.VERSION, "5.0.0-alpha.10"),
            "Unsupported Bolt release")
    if latest and version != audit_platforms8.VERSION:
        return compare_release9
    return audit_platforms8


def cli_release(study=None):
    """Select by both Cargo manifests or an explicit archive name. Never probe for usable data."""
    require(study in (None, "alpha7", "alpha8"), "Unsupported study")
    selected = select_release(study == "alpha7", latest=study is None)
    require(study is None or selected.LAB.name == study, "Requested study unavailable")
    return selected


def report(release):
    """Finish all audits before displaying the first comparison."""
    directory = release.LAB / "cli"
    platform, builds = release.audit()
    linux = builds["linux-x86_64"]
    head, commands = bench_cli.audit(directory / "commands.jsonl")
    check_commands(head)
    bolt = head["binaries"]["bolt"]
    require(bolt["version"] == "bh " + release.VERSION
            and all(bolt[k] == linux[k] for k in ("sha256", "bytes")),
            "A different Bolt build ran the commands")
    terminal, screens = bench_first_screen.audit(directory / "terminal.jsonl")
    memory, usage = bench_first_screen.audit_pss(directory / "pss.jsonl")
    read, reads = bench_read_task.audit(directory / "read-task.jsonl")
    edit, edits = bench_edit_task.audit(directory / "edit-task.jsonl")
    for scenario in (terminal, memory, read, edit):
        same_tools(scenario, head)
    same_runtime(terminal, memory, read, edit)

    def ms(stat):
        if stat is None:
            return "—"
        return "/".join(f"{stat[key] / 1e6:.2f}" for key in ("p50", "p95"))

    lines = [f"Recorded Bolt {release.VERSION} · Linux x86-64 · 100 trials each · p50/p95 (ms)",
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
        f"{'CLI':12}{'Edit artifact ms':>18}{'First PSS MiB':>21}{'PSS samples':>15}",
    ])
    for arm, name in NAMES.items():
        sample = usage[arm]
        artifact = ms(edits[arm]["artifact_ns"]) if arm != "agy" else "—"
        pss = "/".join(f"{sample['pss_kib'][k]/1024:.2f}" for k in ("p50", "p95")) if sample["complete"] else "—"
        lines.append(f"{name:12}{artifact:>18}{pss:>21}{sample['sampled']:>11}/100")
    lines.extend([
        "Artifact time includes exit and collection, including Bolt’s patch export.",
        "PSS samples the CLI and visible helpers just after the screen or warning",
        "in a separate trial. Missing samples withhold the PSS percentiles.",
        "",
        "Median peak RSS for --help in MiB · largest process high-water mark via wait4",
        "  ".join(f"{name} {commands['--help'][arm]['maxrss_kib']['p50'] / 1024:.2f}"
                  for arm, name in NAMES.items()),
    ])
    if platform.get("mcp_verified") is True:
        lines.append("MCP citations matched for Bolt, Codex, Claude Code and Pi. Antigravity registration only.")
    lines.append(f"See evidence/{release.LAB.name}/cli for versions, raw records and measurement limits.")
    return "\n".join(lines)


def main(args):
    if args not in ([], ["--recorded-alpha7"], ["--recorded-alpha8"]):
        sys.exit("Use ./compare.sh with one of --recorded, --recorded-alpha8 or --recorded-alpha7.")
    try:
        release = cli_release(args[0].removeprefix("--recorded-") if args else None)
    except (OSError, ImportError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        sys.exit("Cannot select a supported Bolt release. Check Cargo.toml, Cargo.lock and the audit scripts.")
    try:
        print(report(release))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError, RecursionError):
        sys.exit(f"Incomplete or inconsistent evidence for Bolt {release.VERSION}. Use the full matching package.")


if __name__ == "__main__":
    main(sys.argv[1:])
