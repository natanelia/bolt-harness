#!/usr/bin/env python3
"""Bind the audited 100-round CLI evidence to a source distribution. Never launch a CLI."""
import argparse
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import audit_platforms as source
import package
import revision3_cli as lab
from compare import require


SCHEMA = "bolt.cli-release/1"
LINUX = "linux-x86_64"
SERIES = "evidence/alpha10/cli"
LIMITS = (
    "Fresh profiles can reuse OS file pages. One warm-up per condition is excluded.",
    "Help and version measure fork through exit. The first PTY byte can be a terminal control.",
    "First screen measures recognized controls at the PTY reader. No key or paint time is measured.",
    "Only Bolt and Pi qualify for editor timing and editor PSS. Other screens have different endpoints.",
    "PSS includes visible helpers at recognition in a separate run and can miss transients.",
    "RSS is the wait4 process high-water mark. It can reflect a child and omits the separate patch export.",
    "Scripted providers use local Unix sockets for Bolt and loopback HTTP for its peers.",
    "Read evidence requires all 2,204 bytes. The answer ends at the exact label. Exit also includes shutdown.",
    "Edit result ends at the final message. Artifact includes exit and collection, before independent grading.",
    "Bolt uses two edit decisions, checks the private patch and exports its inverse. Peers use three decisions.",
    "Nearest-rank p50 and p95 describe these fixtures. The closest control is the fastest eligible peer by median.",
    "A source-only audit checks recorded identities and consistency. It cannot verify executable bytes or authorship.",
)


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "Duplicate build field")
    return obj


def binding(root, metadata):
    raw = source.read(metadata)
    build = json.loads(raw, object_pairs_hook=unique)
    inputs = source.current_inputs(root)
    version = package.package_version(inputs)
    profile = build["checkpoint"]
    require(build["schema"] == "bolt.distribution/1" and type(profile) is bool
            and build["version"] == version and "bh " + version == lab.VERSION
            and all(re.fullmatch("[a-f0-9]{40}", build[k]) for k in ("build_revision", "source_revision"))
            and build["platform_evidence"] == package.platform_dir(version, profile), "Wrong distribution")
    name = b"CHECKPOINT_IMAGE" if profile else b"COLD_IMAGE"
    image, = re.findall(rb'const '+name+rb': &str =\s*"(sha256:[a-f0-9]{64})";', inputs["src/guest.rs"])
    image = image.decode("ascii")
    inputs_id, checker = package.check_fingerprint(inputs, image, profile)
    require(build["checker_source"] == inputs_id and build["checker"] == checker
            and build.get("guest_image", image) == image, "Packaged checker changed")
    return dict(build_sha256=package.sha(raw), version=version, build_revision=build["build_revision"],
                source_revision=build["source_revision"], checker_source=inputs_id, checker=checker,
                checkpoint=profile, guest_pin=image, linux=build["executables"][LINUX])


def report(root, metadata):
    """Emit only after the original auditors and the distribution join all pass."""
    build = binding(root, metadata)
    directory = root/SERIES
    study = lab.audit(directory, 100)
    linux = study["binaries"]["bolt"]
    require(study["status"] == "complete" and study["study"] == "100-round" and study["rounds"] == 100
            and study["closest"] and study["checker"] == build["checker"]
            and lab.cli.encode(linux) == lab.cli.encode(dict(build["linux"], version=lab.VERSION)),
            "Not a complete study of this Linux release")

    # Include execution identities omitted by the short timing table. Check
    # their join again to avoid mixing headers and timings from different runs.
    receipt = lab.read_record(directory/"receipt.json")
    plan = lab.read_record(directory/"plan.json")
    headers = {}
    for name in lab.DRIVERS:
        with lab.regular(directory/lab.filename(name)).open("rb") as data:
            headers[name] = json.loads(data.readline(lab.cli.LIMIT + 1))
    require(receipt == lab.receipt(directory, receipt["files"], study)
            and lab.cli.encode(plan) == lab.cli.encode(lab.registration(build["linux"], 100))
            and build == binding(root, metadata), "Evidence changed during replay")
    execution = dict(series_sha256=receipt["files"], plan_sha256=receipt["plan"],
                     codex_package=headers["terminal"]["binaries"]["codex"]["package"],
                     pi_lock_sha256=plan["pi_lock"], bwrap_sha256=headers["commands"]["drivers"]["bwrap"],
                     launchers={k: h["drivers"]["launcher"] for k, h in headers.items()},
                     controls={k: dict(tools=headers[k]["tools"], protocols=headers[k]["protocols"])
                               for k in ("read-task", "edit-task")})
    return dict(schema=SCHEMA, build=build, execution=execution, study=study, limitations=list(LIMITS))


def render(result):
    study, build, execution = (result[k] for k in ("study", "build", "execution"))
    host = study["host"]
    require(all(host[k].isascii() and host[k].isprintable() for k in ("cpu", "kernel", "os", "python")),
            "Unsupported host label")
    lines = [lab.render(study), "", "Source distribution and measured programs",
             f"Build {build['build_revision']} · source {build['source_revision']}",
             f"Source fingerprint {build['checker_source']}",
             f"{host['cpu']} · {host['os']} {host['kernel']} · Python {host['python']}",
             f"Plan SHA-256 {execution['plan_sha256']}"]
    for name, item in study["binaries"].items():
        if name != "bolt":
            lines.append(f"{lab.historical.NAMES[name]} {item['sha256']}")
    pi = study["binaries"]["pi"]
    lines.extend([f"Node {pi['node']['version']} {pi['node']['sha256']}",
                  f"Pi modules {pi['modules']['sha256']}", "", *result["limitations"]])
    return "\n".join(lines)


def recorded():
    """Short, checked replay for compare.sh in the source tree or a released bundle."""
    metadata = ROOT / "BUILD.json"
    if os.path.lexists(metadata):
        # A present but invalid distribution must never fall back to a checkout.
        result = report(ROOT, metadata)
        study = result["study"]
        origin = "Source package " + result["build"]["source_revision"]
    else:
        import check_release10 as gate
        release = gate.records(gate.LAB, gate.LAB / "inputs.json.gz")
        study, _ = gate.cli_study(release, ROOT / SERIES)
        origin = "Controller source " + release.header["revision"]
    return "\n".join([origin, "Offline measurements · scripted decisions · no inference", "", lab.render(study)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--recorded", action="store_true", help="Brief text replay in a checkout or package.")
    inputs.add_argument("--build", type=Path, default=ROOT/"BUILD.json",
                        help="Distribution BUILD.json. Defaults to the extracted source package.")
    parser.add_argument("--json", action="store_true", help="Include package digests and same-round differences.")
    args = parser.parse_args()
    if args.recorded and args.json:
        parser.error("--recorded prints a short table. Use --json with a matching BUILD.json.")
    try:
        if args.recorded:
            text = recorded()
        else:
            result = report(ROOT, args.build)
            text = lab.cli.encode(result).decode("ascii").rstrip() if args.json else render(result)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError, RecursionError, OSError):
        raise SystemExit("Cannot verify this alpha.10 CLI study. Check the build records, matching source "
                         "and all seven capture files. No release comparison is available.") from None
    print(text)


if __name__ == "__main__":
    main()
