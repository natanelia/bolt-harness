#!/usr/bin/env python3
"""Rebuild the interactive charts from audited local measurements. No new timings."""
import argparse
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
import json
import re
from pathlib import Path
import zipfile

import audit_platforms as study
import bench_cli
import bench_edit_task
import bench_first_screen
import bench_read_task
import bench_find_all
import bench_ranges
import bench_welcome
from recorded_drivers import historical_recorder
import checkout_story
from compare import distribution, require
from compare_recorded import check_commands, same_runtime, same_tools

ROOT = Path(__file__).resolve().parents[1]
RELEASE = study.LAB
START = RELEASE / "terminal"
BODY = RELEASE / "files"
CLI = RELEASE / "cli"
TARGET = ROOT / "website" / "measurement-data.js"
CONTROL = "fdf7b23"
REVISION = study.CODE[:7]
# Shipping another build must never relabel the earlier prompt or CLI trials.
DOWNLOAD_VERSION = "5.0.0-alpha.14"
CURRENT_VERSION = "5.0.0-alpha.12"
CURRENT_REVISION = "b0ab6b8"
PREVIOUS_VERSION = "5.0.0-alpha.11"
PREVIOUS_REVISION = "364f5ec"
PROMPT_VERSION = "5.0.0-alpha.9"
PROMPT_REVISION = "f0a380a"
NAMES = {"bolt": "NymCode", "codex": "Codex", "claude": "Claude Code", "agy": "Antigravity", "pi": "Pi"}


def study_scope(version, site):
    """One reviewed download/study pairing, including visible labels on the committed pages."""
    require((version, study.VERSION) == (DOWNLOAD_VERSION, "5.0.0-alpha.7"),
            "Review the website download and measured versions before packaging")
    for name in ("index.html", "measurements.html", "checkout.html"):
        release, revision = CURRENT_VERSION, CURRENT_REVISION
        label = (f'<span data-study>NymCode {release} · '
                 f'<code data-measure="revision">{revision}</code></span>').encode()
        require(site[name].count(label) == site[name].count(b" data-study") == 1,
                f"Missing or ambiguous study label in {name}")
    title = f'<p class="overline" data-download>{version}</p>'.encode()
    require(site["index.html"].count(title) == site["index.html"].count(b" data-download") == 1,
            "Wrong download version in the preview")
    return RELEASE.relative_to(ROOT).as_posix() + "/"


def command_views(path, revision, binary, records):
    """One panel per flag with the same tool order. Preserve measured round order."""
    header, stats = bench_cli.audit(path)
    require(header["cycles"] == 100 and header["binaries"]["bolt"]["sha256"] == binary,
            "Unexpected command trial count or NymCode build")
    check_commands(header)
    views = []
    for flag in bench_cli.FLAGS:
        tools = []
        for arm, name in NAMES.items():
            rows = [r for r in records if r["cycle"] and r["arm"] == arm and r["flag"] == flag]
            require([r["cycle"] for r in rows] == list(range(1, 101)), "Missing CLI observation")
            series = {}
            for key in ("wall_ns", "maxrss_kib"):
                values = [r[key] for r in rows]
                require(distribution(values) == stats[flag][arm][key], "Command chart percentiles drifted")
                series[key] = values
            version = header["binaries"][arm]["version"]
            version = version.removeprefix("bh ").removeprefix("codex-cli ").removesuffix(" (Claude Code)")
            if "node" in header["binaries"][arm]:
                version += " · Node " + header["binaries"][arm]["node"]["version"]
            tools.append(dict(id=arm, name=name, version=version, bytes=rows[0]["output_bytes"],
                              stream=rows[0]["stream"], series=series))
        views.append(dict(id=flag[2:], label=flag, revision=revision, rounds=header["cycles"],
                          metrics=["wall_ns", "maxrss_kib"], tools=tools))
    return views


def add_screen_memory(path, view, screen, reference, read):
    """Keep the independent memory trial distinct from the stop-time measurements."""
    head, stats = bench_first_screen.audit_pss(path)
    same_tools(head, reference)
    require(all(head[k] == screen[k] for k in ("cycles", "versions", "binaries", "markers", "environment", "host"))
            and head["cycles"] == 100, "PSS and first-screen profiles differ")
    _, *records, _ = read(path)
    view["metrics"].append("pss_kib")
    require(any(s["complete"] for s in stats.values()), "No usable process memory series")
    for tool in view["tools"]:
        arm = tool["id"]
        summary = stats[arm]
        samples = [r["pss"]["pss_kib"] for r in records if r["cycle"] and r["arm"] == arm]
        require(len(samples) == 100 and samples.count(None) == summary["missing"]
                and distribution(samples) == summary["pss_kib"], "Wrong PSS sample coverage")
        tool["series"]["pss_kib"] = samples if summary["complete"] else None
        if not summary["complete"]:
            tool["pssReason"] = f'{summary["sampled"]} of 100 sampled'
    return head


def scenario_views(cli, revision, commands, reference, read):
    """Keep terminal outcomes and the missing offline route visible on every metric."""
    views = []
    labels = {"editor": "Editor", "sign-in": "Sign-in", "network-blocked": "Offline warning"}
    suites = [
        ("read-task", "Read a file", bench_read_task.audit, ["evidence_ns", "answer_ns", "wall_ns", "maxrss_kib"],
         "A fresh profile, two scripted replies and the same verified source bytes. "
         "Each CLI uses its own tool and provider protocol. No live model or coding quality is measured."),
        ("edit-task", "Edit a file", bench_edit_task.audit,
         ["result_ns", "edit_ack_ns", "artifact_ns", "wall_ns", "maxrss_kib"],
         "Each CLI changes one assignment. NymCode returns a checked private patch. The other clients edit a "
         "disposable working file. We verify the complete result in each case. No live model is involved."),
        ("terminal", "First screen", bench_first_screen.audit, ["screen_ns", "first_byte_ns", "wait4_maxrss_kib"],
         "A fresh terminal and profile for every launch. The CLI stops after a recognized screen or diagnostic. "
         "Sign-in and editor screens offer different actions."),
    ]
    profiles = {}
    for key, title, audit, metrics, note in suites:
        path = cli / f"{key}.jsonl"
        header, stats = audit(path)
        same_tools(header, reference)
        profiles[key] = header
        _, *records, _ = read(path)
        tools = []
        for info in commands[0]["tools"]:
            arm = info["id"]
            tool = {k: info[k] for k in ("id", "name", "version")}
            tools.append(tool)
            rows = [r for r in records if r["cycle"] and r["arm"] == arm]
            if key != "terminal" and arm == "agy":
                require(arm not in stats and not rows, "Unexpected offline route")
                tool.update(reason="No matching offline model route tested", detail="No offline run", series=None)
                continue
            require([r["cycle"] for r in rows] == list(range(1, 101)), "Missing scenario observation")
            if key == "terminal":
                kind = labels[rows[0]["kind"]]
                tool.update(outcome=kind, detail=kind)
                if kind == "Offline warning":
                    elapsed = stats[arm]["diagnostic_ns"]["p50"] / 1e6
                    tool.update(reason=f"Offline warning at {elapsed:,.3f} ms median")
            else:
                operations = header["tools"][arm]
                tool.update(detail=" → ".join(operations) if isinstance(operations, list) else operations)
                if arm == "codex":
                    count = sum(row["metadata_fallback"] for row in rows)
                    if count:
                        note += f" Codex used fallback model metadata in {count} of {len(rows)} runs."
            series = tool["series"] = {}
            for metric in metrics:
                values = [r[metric] for r in rows]
                if all(x is None for x in values):
                    require(metric == "screen_ns" and "reason" in tool and stats[arm][metric] is None,
                            "Unexpected missing screen metric")
                    series[metric] = None
                else:
                    require(distribution(values) == stats[arm][metric], "Scenario chart percentiles drifted")
                    series[metric] = values
        views.append(dict(id=key, label=title, revision=revision, rounds=header["cycles"], metrics=metrics,
                          tools=tools, note=note))
        if key == "terminal":
            profiles["pss"] = add_screen_memory(cli / "pss.jsonl", views[-1], header, reference, read)
    same_runtime(profiles["terminal"], profiles["pss"], profiles["read-task"], profiles["edit-task"])
    return views


def file_profile(header, reference, driver, *, historical=True):
    host = reference["host"]
    recorder = (historical_recorder(driver) if historical and driver is bench_find_all
                else bench_cli.digest(Path(driver.__file__)))
    require(header["cycles"] == 100 and header["script"] == recorder,
            "File comparison driver or sample count changed")
    require(header["cpu"] == host["cpu"] and header["quota"] == host["quota"],
            "Different CPU or quota for file measurements")
    if driver is bench_ranges:
        prefix = f'{host["os"]}-{host["kernel"]}-{host["machine"]}-'
        require(header["host"].startswith(prefix), "Excerpt host differs")
    else:
        require(header["arch"] == host["machine"] and header["kernel"] == host["kernel"],
                "Search host differs")


def archived_prompt_samples(path):
    """Replay only the pinned alpha.7–9 launch studies with their original prompt."""
    require(path in {ROOT / "evidence" / name / "terminal/start.jsonl" for name in ("alpha7", "alpha8", "alpha9")},
            "A new study needs its own terminal protocol")
    # The recorded driver is digest-checked by the caller. It imported the old
    # check_chat.PROMPT, which changed with unified chat. Keep the live modules
    # intact, including during a failed or concurrent audit.
    spec = spec_from_file_location("_archived_welcome", bench_welcome.__file__)
    replay = module_from_spec(spec)
    spec.loader.exec_module(replay)
    replay.PROMPT = b"\x1b[?2004hask "
    replay.READY = replay.PROMPT + "› \r\x1b[6C".encode()
    return replay.audit(path)


def inputs():
    files = {p / "README.md" for p in (START, BODY, CLI)}
    # Keep the raw checks and follow-up trials cited in the notes alongside
    # the primary measurements. No environment discovery or recursive globs.
    files.update(START / "confirmation" / f"{name}.jsonl" for name in ("start", "preview", "layout"))
    files.update(START / f"{name}.jsonl" for name in (
        "layout", "preview", "commands-2", "commands-3", "flow", "churn", "code-mode"))
    files.update((START / "chat.json", START / "streams.json", CLI / "mcp.jsonl"))
    files.update(checkout_story.inputs())
    files.update(ROOT / "docs" / f"BENCH_{work}_TASK.md" for work in ("READ", "EDIT"))

    def read(path):
        files.add(path)
        with path.open("rb") as source:
            return list(map(json.loads, source))

    def build(path, revision):
        header, *targets = read(path)
        linux, = (r for r in targets if r.get("label") == "linux-x86_64")
        require(header["revision"].startswith(revision) and header["checkpoint"]
                and linux["exit"] == 0 and linux["llvm_ir"]["modules"] > 0, "Unexpected Linux capture")
        return linux["sha256"]

    control = build(START / "control.jsonl", CONTROL)
    trial = build(RELEASE / "platforms" / "builds.jsonl", study.CODE)
    require(trial == study.LINUX_SHA, "Chart data belongs to another Linux build")
    path = START / "start.jsonl"
    header = read(path)[0]
    require(header["script"] == historical_recorder(bench_welcome)
            and header["binaries"] == {"control": control, "trial": trial}
            and header["cycles"] == 100 and header["copies"] == 8, "Inconsistent startup build")
    samples = archived_prompt_samples(path)
    results = startup_views(samples, REVISION, CONTROL)

    path = CLI / "commands.jsonl"
    reference, *records, _ = read(path)
    commands = command_views(path, REVISION, trial, records)
    results["commands"] = scenario_views(CLI, REVISION, commands, reference, read) + commands
    results.update(file_views(BODY, trial, reference, read))
    return results, sorted(files)


def startup_views(samples, revision, control):
    """Keep both members of each launch pair, in trial order."""
    results = {}
    for name in ("bh", "chat", "tui"):
        results[name] = {arm: [r["start_ns"] for r in samples[name, arm]] for arm in ("trial", "control")}
        results[name]["memory"] = [r["prompt"]["Pss"] for r in samples[name, "trial"]]
        results[name]["controlMemory"] = [r["prompt"]["Pss"] for r in samples[name, "control"]]
        results[name].update(revision=revision, earlier=control)
    return results


def file_views(folder, trial, reference, read, *, historical=True):
    """Match every file observation to this same NymCode and Codex pair."""
    results = {}
    codex = reference["binaries"]["codex"]["sha256"]
    path = folder / "excerpts.jsonl"
    header, *rows, _ = read(path)
    file_profile(header, reference, bench_ranges, historical=historical)
    require(header["binaries"]["bolt"]["sha256"] == trial and header["kib"] == 32768
            and header["binaries"]["codex"]["sha256"] == codex, "Excerpt experiment changed")
    stats = bench_ranges.audit(path, verbose=False)
    results["excerpts"] = measured(rows, stats, ("bolt", "codex", "sed"))
    rg = None
    for name, kib, count in (("small", 128, 1), ("medium", 8192, 1), ("large", 32768, 1),
                             ("flat", 4096, 1), ("folder", 4096, 1024), ("tree", 4096, 8192)):
        path = folder / f"find-{kib}-{count}.jsonl"
        header, *rows, _ = read(path)
        file_profile(header, reference, bench_find_all, historical=historical)
        tool = header["binaries"]["rg"]
        require(rg is None or rg == tool, "Search trials used different ripgrep builds")
        rg = tool
        require((header["kib"], header["files"]) == (kib, count)
                and header["binaries"]["codex"]["sha256"] == codex
                and header["binaries"]["bolt"]["sha256"] == trial, "Search tool or workload changed")
        arms = ("group", "codex4", "rg4")
        if not historical and count == 8192:
            arms += ("parallel",)
        results[name] = measured(rows, bench_find_all.audit(path), arms)
    return results


def measured(rows, stats, keys):
    series = {key: [r["ns"] for r in rows if r["arm"] == key and r["trial"]] for key in keys}
    for key, values in series.items():
        require(len(values) == 100 and all(distribution(values)[k] == stats[key][k] for k in ("p50", "p95")),
                "Chart sample count or percentiles drifted")
    return series


def archive(destination, files):
    with zipfile.ZipFile(destination, "x", compression=zipfile.ZIP_DEFLATED) as out:
        for path in files:
            member = zipfile.ZipInfo(path.relative_to(ROOT).as_posix())
            out.writestr(member, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(destination) as check:
        require(check.testzip() is None and len(check.namelist()) == len(files)
                and all(check.read(p.relative_to(ROOT).as_posix()) == p.read_bytes() for p in files),
                "Evidence archive changed")


def chart_bytes(results):
    return ("// Generated by scripts/site_evidence.py. Times in ns. Memory measurements in KiB.\n"
            "const timings = " + json.dumps(results, separators=(",", ":"), allow_nan=False) + ";\n").encode()


def landing(results, html):
    """Keep non-JavaScript landing metrics tied to the exact same bh prompt samples."""
    prompt = results["bh"]
    stats = [("time", distribution(prompt["trial"])["p50"] / 1e6),
             ("pss", distribution(prompt["memory"])["p50"] / 1024)]
    values = {key: f"{value:.2f}" for key, value in stats}
    values["revision"] = prompt["revision"]
    for key, text in values.items():
        pattern = f'(<(?:span|code) [^>]*data-measure="{key}">)[^<]+'
        html, count = re.subn(pattern, lambda m: m[1] + text, html)
        require(count == 1, f"Expected one landing metric for {key}")
    return html


def verify_pages(results, write=False):
    counts = checkout_story.verify(write)
    # Current first-prompt values belong to site_preview.py, separate from the archived series.
    data = chart_bytes(results)
    if write:
        TARGET.write_bytes(data)
    study_scope(study.version_at(ROOT), {page: TARGET.with_name(page).read_bytes()
                                         for page in ("index.html", "measurements.html", "checkout.html")})
    require(TARGET.read_bytes() == data, "Stale site data. Review the inputs before using --write.")
    return hashlib.sha256(data).hexdigest(), counts


def verify_site(results, write=False):
    return verify_pages(results, write)[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Replace the generated site data after audit")
    parser.add_argument("--archive", type=Path, help="Create a new ZIP of the underlying evidence")
    args = parser.parse_args()
    results, files = inputs()
    digest = verify_site(results, args.write)
    if args.archive:
        archive(args.archive, files)
    print(f"{len(results)-1 + len(results['commands'])} audited conditions. Chart SHA-256 {digest}")


if __name__ == "__main__":
    main()
