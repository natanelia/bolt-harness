#!/usr/bin/env python3
"""Check alpha.11 release inputs and selected packages without executing their contents."""
import argparse
import io
import json
from pathlib import Path
import tarfile
import zipfile
import zlib

from package import ROOT, platform_dir, require, sha
import release_bundle as core
from release_bundle import LINUX, MIB, TARGETS, encode, read

VERSION = "5.0.0-alpha.11"
TITLE = f"Bolt-{VERSION}-preview"
LAB = ROOT / platform_dir(VERSION, True).removesuffix("platforms/")
CONTROLLER = "364f5ec401263086ffbff57a90781f0faee23d41"
INPUTS = "feb619edd7dd208a743abd063a0058cb771441118b0b293e5bcd5f8ef2d0d947"
EXECUTABLE = "4b37dfe0025b18390e16cf92760b9e16502f52df1f2b61ee340c7e80d0e2e4fe"
OPTIONAL = ("binary", "capture", "dist", "apps", "llvm", "runtime", "upgrade", "cli", "interactive", "files", "stress", "checkout",
            "prefix", "witness", "local")
distribution = core.distribution


def input_files():
    # A user-supplied records tree can never supply the reference bytes.
    saved = read(LAB / "inputs.json.gz", 2 * MIB)
    require(sha(saved) == INPUTS, "Changed alpha.11 input archive")
    if core.platform.version_at(ROOT) == VERSION:
        files = core.current_inputs(ROOT, VERSION)
    else:
        files = {k: v.encode() for k, v in core.decode_inputs(saved)["source"].items()}
    core.check_inputs(saved, CONTROLLER, files)
    return files


def records(path=LAB, inputs=None):
    release = core.build_records(path, input_files(), VERSION, inputs or path / "inputs.json.gz")
    require(release.header["revision"] == CONTROLLER and release.inputs_sha256 == INPUTS
            and release.linux["sha256"] == EXECUTABLE, "Wrong alpha.11 build")
    return release


def local_launch(release, path, bundle=None):
    """Replay direct and deferred launches for this controller without opening any model."""
    import bench_local_chat as lab
    raw = read(path, MIB)
    header, pairs = lab.audit(io.BytesIO(raw))
    require(header["schema"] == lab.SCHEMA and header["control"] == release.linux["sha256"]
            and header["rounds"] == len(pairs) == 100 and header["seed"] == 834719
            and encode(header["cpus"]) == encode([0, 1]), "Expected full alpha.11 local prompt study")
    stamp = sha(raw)
    if bundle:
        require(bundle.common.get(release.series + "local/launch.jsonl") == stamp
                and all(bundle.common.get(k) == v for k, v in header["drivers"].items()),
                "Packaged launch measurements or drivers differ")
    require(header["drivers"] == lab.files() and read(path, MIB) == raw, "Changed launch capture or driver")
    return dict(sha256=stamp, launcher=header["launcher"], model=header["model"], inference=False,
                pairs=len(pairs), measured=lab.summary(header, pairs))


def duplex_check(stress, release, bundle=None):
    """Keep the single-task cooked echo separate from the full composer study."""
    import check_duplex11
    record = stress / "duplex.json"
    raw = read(record, MIB)
    report = check_duplex11.audit(core.parse(raw))
    if bundle:
        require(bundle.common.get(release.series + "interactive/duplex.json") == sha(raw),
                "Different stream observation in archive")
        for name, digest in check_duplex11.drivers().items():
            key = ("tests/fixtures/" if name == check_duplex11.lab.CLIENT.name else "scripts/") + name
            require(bundle.common.get(key) == digest, "Different stream driver " + name)
    require(read(record, MIB) == raw, "Stream observation changed during replay")
    return dict(sha256=sha(raw), bundled=bundle is not None, **report)


def audit(path=LAB, *, binary=None, capture=None, dist=None, apps=None, llvm=None, readback=None,
          runtime=None, upgrade=None, cli=None, interactive=None, files=False, stress=None,
          checkout=None, prefix=None, witness=None, local=None, required=()):
    require((llvm is None) == (readback is None), "Pair --llvm with --readback")
    require(dist or not (apps or llvm), "Supply --dist to check app or LLVM archives")
    require(set(required) <= set(OPTIONAL), "Unknown audit requirement")
    release = records(path)
    checked = {"inputs": INPUTS}
    if binary:
        core.native(release, LINUX, read(binary, 32 * MIB))
        checked["binary"] = release.linux
    mac = None
    if capture:
        mac = core.capture_check(release, capture)
        checked["capture"] = dict(executables=list(TARGETS), macos_universal=mac)
    if dist:
        bundle = distribution(release, dist, mac)
        require(bundle.meta.get("guest_image") == release.image, "Missing alpha.11 Linux guest")
        require(bundle.common.get(release.series + "inputs.json.gz") == INPUTS, "Missing packaged inputs")
        checked["dist"] = dict(archives=bundle.archives, source_revision=bundle.meta["source_revision"],
                               metadata=bundle.common["BUILD.json"], executables=list(bundle.markers))
        if apps:
            import package_apps
            checked["apps"] = package_apps.check(apps, bundle)
        if llvm:
            checked["llvm"] = core.readback_check(release, bundle, llvm, readback)
    if files:
        import report_files10
        # The default evidence directory is absolute. A relative path from
        # the caller can name the same input without following any links.
        require(cli is not None and cli.absolute() == (path / "cli").absolute() and not cli.is_symlink(),
                "Use --cli from the same release to check file workloads")

        def file_hashes():
            return {p.name: sha(read(p, 4 * MIB)) for p in (path / "files").glob("*.jsonl")}

        logs = file_hashes()
        measurements = report_files10.replay(release)
        require(logs == file_hashes(), "File observations changed during replay")
        require(not dist or all(bundle.common.get(release.series + "files/" + name) == value
                                for name, value in logs.items()), "File observations omitted from distribution")
        checked["files"] = dict(samples=logs, replay_sha256=sha(encode(measurements)))
    if cli:
        from check_release10 import cli_check
        study = cli_check(release, cli, bundle if dist else None)
        require(not dist or study["bundled"], "CLI observations omitted from distribution")
        checked["cli"] = study
    if interactive:
        import bench_welcome11
        require(release.linux["sha256"] == bench_welcome11.BINARIES["trial"], "Unexpected prompt candidate")
        for name in ("welcome", "continuous"):
            filename = name + ".jsonl"
            record = interactive / filename
            stamp = sha(read(record, 4 * MIB))
            observation = bench_welcome11.summary(record, name == "continuous")
            require(stamp == sha(read(record, 4 * MIB))
                    and (not dist or bundle.common.get(release.series + "interactive/" + filename) == stamp),
                    "Changed or missing prompt log")
            checked.setdefault("interactive", {})[name] = dict(observation, sha256=stamp)
    if stress:
        from check_release10 import observation
        for name in ("typing", "residency", "churn", "flood", "recovery"):
            record = stress / (name + (".json" if name in ("typing", "recovery") else ".jsonl"))
            study = observation(release, name, record, bundle if dist else None)
            require(not dist or study["bundled"], "Missing stress observations for " + name)
            checked.setdefault("stress", {})[name] = study
        checked["stress"]["duplex"] = duplex_check(stress, release, bundle if dist else None)
    if local:
        checked["local"] = local_launch(release, local, bundle if dist else None)
    if witness:
        from audit_witness import witness_check
        result = witness_check(release, witness, bundle if dist else None)
        require(not dist or result["bundled"], "Missing lane observations")
        checked["witness"] = result
    if prefix:
        from audit_prefix import prefix_check
        result = prefix_check(release, prefix, bundle if dist else None)
        require(not dist or result["bundled"], "Missing local prefix controls")
        checked["prefix"] = result
    if checkout:
        import check_pricing11
        result = check_pricing11.audit_report(checkout, release, bundle if dist else None)
        require(not dist or result["bundled"], "Missing checkout observations")
        checked["checkout"] = result
    if runtime:
        import audit_sandbox11
        result = audit_sandbox11.audit(release, runtime)
        require(not dist or all(bundle.common.get(release.series + "runtime/" + name + ".json") == value
                                for name, value in result["reports"].items()), "Different runtime observations in archives")
        checked["runtime"] = result
    if upgrade:
        import check_upgrade11
        stamp = sha(read(upgrade, MIB))
        data = check_upgrade11.audit(upgrade, builds=release.builds)
        require(stamp == sha(read(upgrade, MIB))
                and (not dist or bundle.common.get(release.series + "upgrade/report.json") == stamp),
                "Changed or missing upgrade observations")
        require(data["alpha11_checker"] == release.checker and data["alpha11_sha256"] == EXECUTABLE
                and data["alpha11_revision"] == CONTROLLER, "Different upgrade controller")
        checked["upgrade"] = dict(sha256=stamp, capture=data["capture_sha256"], outcomes=len(data["outcomes"]),
                                  exports=len(data["exports"]))
    missing = sorted(set(required) - checked.keys())
    require(not missing, "Missing requested checks for " + ", ".join(missing))
    require(records(path) == release, "Release records changed during audit")
    data = dict(schema="bolt.release-check/2", version=VERSION, platform_records=release.summary(),
                profile="unsigned checkpoint preview", publisher_authenticated=False,
                checked=checked, not_checked=sorted(set(OPTIONAL) - checked.keys()),
                live_comparison=False, production_ready=False)
    return dict(data, evidence_sha256=sha(encode(data)))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--records", type=Path, default=LAB)
    p.add_argument("--binary", type=Path, help="Linux x86-64 controller")
    p.add_argument("--capture", type=Path, help="Combined six-target build capture")
    p.add_argument("--dist", type=Path, help="Complete preview directory with guest and checksums")
    p.add_argument("--apps", type=Path, help="Compact platform downloads paired to --dist")
    p.add_argument("--llvm", type=Path, help="LLVM IR ZIP")
    p.add_argument("--readback", type=Path, help="Existing verify_release.py report for this ZIP")
    p.add_argument("--runtime", type=Path, help="Linux Sandboxed and permission transcripts")
    p.add_argument("--upgrade", type=Path, help="Upgrade and rollback report")
    p.add_argument("--cli", type=Path, help="Audited 100-round offline CLI comparison")
    p.add_argument("--interactive", type=Path, help="First prompt and continuous read timings")
    p.add_argument("--local", type=Path, help="Direct and deferred local launch measurements")
    p.add_argument("--witness", type=Path, help="Guest probe, add-on decisions and stale-link repair")
    p.add_argument("--prefix", type=Path, help="Paired local prefix measurements and scripted control")
    p.add_argument("--checkout", type=Path, help="Independent guest repair, counterexample and follow-up checks")
    p.add_argument("--stress", type=Path, help="Typing, retention, output pressure and checkpoint trials")
    p.add_argument("--files", action="store_true", help="Search and excerpt trials under --records, requires --cli")
    p.add_argument("--require", choices=(*OPTIONAL, "all"), action="append", default=[])
    p.add_argument("--expect", help="Expected evidence SHA-256")
    a = p.parse_args()
    try:
        report = audit(a.records, binary=a.binary, capture=a.capture, dist=a.dist, apps=a.apps,
                       llvm=a.llvm, readback=a.readback, runtime=a.runtime, upgrade=a.upgrade,
                       cli=a.cli, interactive=a.interactive, files=a.files, stress=a.stress, checkout=a.checkout, prefix=a.prefix,
                       witness=a.witness, local=a.local,
                       required=OPTIONAL if "all" in a.require else a.require)
        require(a.expect is None or report["evidence_sha256"] == a.expect, "Evidence pin differs")
        print(json.dumps(report, sort_keys=True, indent=2))
    except (OSError, KeyError, IndexError, TypeError, ValueError, tarfile.TarError, zipfile.BadZipFile,
            EOFError, zlib.error) as err:
        p.error(str(err))


if __name__ == "__main__":
    main()
