#!/usr/bin/env python3
"""Check two delivery paths and size the potential benefit of reducing creation.

No guest or container is run. A control and trial must contain complete, independently
collected lane captures using the same reviewed alpha.8 or alpha.9 Linux binary and guest.
"""
import argparse
import hashlib
import json
from pathlib import Path
import stat
import tarfile

import audit_lanes as lanes
from check_evidence import require

BINARY = "ebd4969983dbe97f950e5fa88b96e35671a4c417b6f7290eb1f7d41b236260f8"
RELEASES = {"alpha.8": BINARY, "alpha.9": "32743f7a5543e86037a1ee50c8d85c852771524986ae86a5d9d402ec4fc8451c"}
ARCHIVE = "8ea6ebdc7dda5be5bd5bdb1f21c65f8ae3a12a6197f042839da63e922b1d37ff"
LAYER = "blobs/sha256/677f90eb39f2277ac7979239f681d442799c37a8bc1cf32f0cbcc9431731ec52"
IMAGE = "sha256:76f580fd5647c763898ef52218a465a8bad1916a9db7d72a4ccaa8445c7c4e4f"
PATHS = ("scripted", "correct")


def state_sizes(path):
    """Read headers from one specific, pinned archive. Do not extract files."""
    require(stat.S_ISREG(path.lstat().st_mode), "Expected a regular checkpoint archive")
    with path.open("rb") as f:
        require(path.stat().st_size == 88584233 and
                hashlib.file_digest(f, "sha256").hexdigest() == ARCHIVE, "Unexpected checkpoint archive")
        f.seek(0)
        with tarfile.open(mode="r|gz", fileobj=f) as archive:
            for item in archive:
                if item.name == LAYER:
                    require(item.isreg() and item.size == 195625472, "Wrong state layer")
                    with tarfile.open(mode="r|", fileobj=archive.extractfile(item)) as layer:
                        files = {s.name: s.size for s in layer if s.isreg()}
                    require(files == {"vm/states/js": 120227007, "vm/states/py": 75394749},
                            "Wrong guest checkpoint files")
                    return files
    raise ValueError("Missing state layer")


def sample(root, executable, release="alpha.8"):
    lanes.audit(root, executable)
    report = json.loads(lanes.read(root / "report.json"))
    require(release in RELEASES and report["binary"] == RELEASES[release],
            f"Expected the {release} checkpoint executable")
    ids = set(report["tasks"].values())
    matched, outcomes = {}, {}
    for name in PATHS:
        events = lanes.stream(root, name + ".trace", report["tasks"][name])
        r = events[-1]["receipt"]
        require(r["runner"] == IMAGE and r["guest_profile"] == "linux-amd64/qemu-checkpoint/1", "Wrong approved image")
        matched[name] = {k: r[k] for k in ("checker", "contract", "base", "candidate", "limits", "before",
                                            "after", "scope", "patch_digest", "guest_profile", "policy")}
        path = r["critical_path"]
        host = path["guest_host_intervals"]
        runs = [e["data"]["metrics"] for e in events if e.get("operation") == "timing"
                and e["data"]["operation"] in ("baseline", "candidate")]
        for m in runs:
            require(m["effect_id"] not in ids and 0 < m["qemu_elapsed_us"] <= m["guest"]["attach_us"]
                    and type(m["qemu_cpu_us"]) is int and m["qemu_cpu_us"] > 0, "Invalid guest interval")
            ids.add(m["effect_id"])
        for key in ("attach_us", "create_us", "cleanup_us", "engine_check_us", "pack_us"):
            durations = [m["guest"][key] for m in runs]
            require(all(type(value) is int and value >= 0 for value in durations)
                    and lanes.same(host[key], sum(durations)), "Changed guest host interval " + key)
        require(lanes.same(path["included_in_guest"]["qemu_us"], sum(m["qemu_elapsed_us"] for m in runs))
                and lanes.same(r["memory"]["qemu_peak_rss_kib"], max(m["qemu_rss_kib"] for m in runs)),
                "Changed QEMU meter or peak")
        t = path["elapsed_us"]
        c = host["create_us"]
        require(t == r["elapsed_us"] and len(runs) == host["samples"] and 0 < c <= t, "Missing launches")
        outcomes[name] = dict(launches=len(runs), elapsed_us=t, first_eligible_us=r["first_eligible_us"],
                              create_us=c, attach_us=host["attach_us"], cleanup_us=host["cleanup_us"],
                              meter_wall_us=path["included_in_guest"]["qemu_us"],
                              meter_cpu_us=sum(m["qemu_cpu_us"] for m in runs),
                              guest_driver_us=path["included_in_guest"]["driver_us"],
                              qemu_peak_rss_kib=r["memory"]["qemu_peak_rss_kib"],
                              controller_peak_pss_kib=r["memory"]["controller_pss_peak_sample_kib"],
                              create_share=round(c / t, 5),
                              create_reduction_needed_for_15pct_total=round(0.15 * t / c, 5))
    return outcomes, matched, ids


def analyze(control, trial, binary, guest, *, release="alpha.8"):
    left, binding, ids = sample(control, binary, release)
    result = dict(schema="bolt.carrier-diagnostic/1", control=left,
                  note="Meter and worker durations are nested in attached execution. "
                       "Required reductions hold all non-creation work fixed. These are sensitivity estimates.")
    if guest:
        result["checkpoint_bytes"] = state_sizes(guest)
    if trial:
        right, paired, other_ids = sample(trial, binary, release)
        require(lanes.same(binding, paired) and ids.isdisjoint(other_ids),
                "Different contract, result, policy or scope, or repeated task or effect")
        result["trial"] = right
        result["elapsed_ratios"] = {k: right[k]["elapsed_us"] / left[k]["elapsed_us"] for k in PATHS}
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("control", type=Path, help="Existing directory from scripts/check_lanes.py")
    cli.add_argument("--trial", type=Path, help="Separate fresh directory from a second run")
    cli.add_argument("--binary", type=Path, help="Use the executable instead of an adjacent builds.jsonl")
    cli.add_argument("--release", choices=RELEASES, default="alpha.8", help="Pin both samples to this release")
    cli.add_argument("--guest", type=Path, help="Optional pinned guest .tar.gz to count checkpoint bytes")
    args = cli.parse_args()
    try:
        print(json.dumps(analyze(args.control, args.trial, args.binary, args.guest, release=args.release), indent=2))
    except (ValueError, KeyError, OSError, IndexError, TypeError, AttributeError, tarfile.TarError) as exc:
        cli.error(str(exc))
