#!/usr/bin/env python3
"""Audit the alpha.9 maintenance records offline. No CLI, guest, provider or benchmark runs.

--capture optionally compares the six executable files to their records. Use
verify_release.py separately for actual paired CLI and LLVM archive bytes.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy

import audit_platforms8 as platforms
from audit_addons import HOST
from audit_platforms import read, unique
from check_evidence import digest
from package import ROOT, platform_dir, require, sha

VERSION = "5.0.0-alpha.9"
LAB = ROOT / Path(platform_dir(VERSION, True)).parent
NATIVE = "linux-x86_64"
# The two pins detect source or report drift relative to the reviewed capture.
# They cannot authenticate a publisher.
INPUTS_SHA = "e1ecfab1e072cb1d86aa6ed17f1780b61bcd78c9b01007571ec0395470bd0268"
PIN = (
    "9b4aaca61630390bb45897214f25159ae4a5c7726ce53d8fc61272776438518b",
    13597296,
    "133e2f54e5941a1207e795920e8afacca9db4a2546a17b77030529213fa7ad8f",
)


def exact(actual, expected, reason):
    # JSON booleans, integers and floats have different meanings in these records.
    require(json.dumps(actual, sort_keys=True, allow_nan=False) == json.dumps(expected, sort_keys=True), reason)


def host(raw, binary, smoke):
    result = json.loads(raw, object_pairs_hook=unique)
    release, = re.findall(r"^Linux (\S+) x86_64$", smoke, re.M)
    exact(result, dict(schema="bolt.host-check/1", binary_sha256=binary, bh_version=VERSION,
                       bh_target=NATIVE, host="Linux", machine="x86_64", os_release=release,
                       passed=HOST, scope="local CLI and text contracts only", inference=False, guest=False),
          "Native checklist, kernel, version or binary differs from the smoke record")
    return result


def clients(raw, binary):
    # The Linux probe imports fcntl and termios. Keep this reader portable.
    header, *rows = [json.loads(line, object_pairs_hook=unique) for line in raw.splitlines()]
    body = b'export const label = "Grey";\n' + b"// keep\n" * 12288
    exact(header, dict(schema="bolt.client-output/1", binary=binary, source=sha(body), bytes=len(body),
                       driver=sha(read(ROOT / "scripts/check_client_output.py"))), "Wrong output fixture")
    cases = [("delivered", 0, "answered", 2), ("closed-final", 5, "answered", 2),
             ("closed-pages", 5, "partial", 1), ("paused-pages", 5, "partial", 1),
             ("interrupt-input", 130, "cancelled", 0), ("interrupt-pages", 130, "cancelled", 1)]
    for row, (name, code, status, decisions) in zip(rows, cases, strict=True):
        pending, capacity, wait = (row[k] for k in ("pending_bytes", "pipe_bytes", "wait_ns"))
        stalled = name in ("paused-pages", "interrupt-pages")
        require(all(type(i) is int for i in (pending, capacity, wait)) and wait > 0 and
                0 <= pending <= capacity < 40*1024 and capacity > 0 and (pending > 0) == stalled,
                "Invalid pipe or stall evidence")
        exact(row, dict(case=name, actual_exit=code, expected_exit=code, recorded=status, decisions=decisions,
                        refs=int(status == "answered"), reasons=[] if status == "answered" else [status],
                        client_terminal=name in ("delivered", "interrupt-input"), intact=True,
                        pending_bytes=pending, pipe_bytes=capacity, wait_ns=wait), "Wrong client outcome for " + name)
    return {r["case"]: {k: r[k] for k in ("actual_exit", "recorded", "client_terminal")} for r in rows}


def packs(raw, binary):
    # Import only the trusted fixture generator from the distribution, never from --root.
    driver = runpy.run_path(str(ROOT / "experiments/addons/pack-preview/preview.py"))
    groups = dict(model=Counter(), additional=Counter())
    labels, bodies, corpus = set(), set(), sha256()
    for label, pack, (index, method) in driver["packs"]():
        labels.add(label)
        bodies.add(driver["encode"](pack))
        corpus.update(driver["encode"]((label, pack, (index, method))))
        group = groups["model" if "." in label else "additional"]
        group[f"tool_{index}_{method}" if index else "listed"] += 1
    require(len(labels) == len(bodies) == sum(g.total() for g in groups.values()) == 340,
            "Incomplete extension preview corpus")
    listed = sum(g["listed"] for g in groups.values())
    result = json.loads(raw, object_pairs_hook=unique)
    exact(result, dict(schema="bolt.preview-cases/1", count=len(labels), expected=groups,
                       corpus=corpus.hexdigest(), executable=dict(candidate=binary),
                       observed=dict(candidate=dict(listed=listed, blocked=len(labels) - listed))),
          "Wrong extension preview corpus, binary or outcomes")
    return result["observed"]["candidate"]


def grouped_search(raw, binary):
    result = json.loads(raw, object_pairs_hook=unique)
    exact(result, dict(schema="bolt.search-groups/1", binary=binary, cases=59,
                       literal_limit=24, call_limit=8, history=False, changes=False),
          "Wrong grouped Code Mode executable, coverage or limits")
    return result


def target(row, transcript):
    info = dict(target=row["target"], sha256=row["sha256"], bytes=row["bytes"],
                llvm_modules=row["llvm_ir"]["modules"], llvm_manifest=row["llvm_ir"]["manifest_sha256"], smoke=None)
    if transcript is not None:  # check_smoke already matched each field to the executable and driver.
        lines = transcript.decode().splitlines()
        program, = [line.split(" · ")[1].strip() for line in lines if line.startswith("Bolt ")]
        runtime, = [line for line in lines if line.startswith("Linux " if row["label"].startswith("linux") else "wine-")]
        if row["label"] == "linux-arm64":
            require(re.fullmatch(r"Linux \S+ aarch64", runtime), "Unexpected Linux ARM64 compatibility kernel")
        carrier = lines[3].removeprefix("Carrier  ") if lines[3].startswith("Carrier  ") else None
        info["smoke"] = dict(profile=lines[0].split("  ")[2], bh_target=program, runtime=runtime, carrier=carrier)
    return info


def records(root):
    header, builds, profile, image, source, stamp = platforms.records(root, version=VERSION, archive_sha=INPUTS_SHA)
    binary = builds[NATIVE]["sha256"]
    for directory, pattern, labels in (("ir", "*.json", set(builds)),
                                       ("platforms", "*.txt", {k for k in builds if not k.startswith("macos")})):
        require({p.stem for p in (root / directory).glob(pattern)} == labels, "Incorrect " + directory + " inventory")
    reports = [read(root / name) for name in ("offline/host.json", "terminal/client-output.jsonl",
                                             "offline/pack.json", "offline/groups.json")]
    driver = read(ROOT / "experiments/addons/grouped-search/conformance.py")
    stamp = digest("bolt.maintenance/1", INPUTS_SHA.encode(), stamp.encode(), driver, *reports)
    evidence = profile["platform_evidence"]
    targets = {k: target(v, source.get(evidence + k + ".txt")) for k, v in builds.items()}
    report = dict(schema="bolt.maintenance/1", version=VERSION, build_revision=header["revision"],
                  checker_source=profile["checker_source"], checker=profile["checker"], targets=targets,
                  host=host(reports[0], binary, source[evidence + NATIVE + ".txt"].decode()),
                  client_output=clients(reports[1], binary), extension_previews=packs(reports[2], binary),
                  grouped_search=grouped_search(reports[3], binary))
    return report, builds, profile, image, source, stamp


def binding(capture):
    """Derive the release pin from a complete reviewed capture, without installing it."""
    _, _, profile, image, source, stamp = records(LAB)
    return (stamp, *platforms.inspect_capture(capture, source, profile, image))


def _checked(root, capture):
    """Validate the release once. Receipt audits reuse the same source snapshot."""
    try:
        require(len(PIN) == 3 and INPUTS_SHA, "Unpinned alpha.9 release")
        report, builds, profile, image, source, stamp = records(Path(root))
        require(stamp == PIN[0], "Different alpha.9 evidence or source")
        if capture is not None:
            require(platforms.inspect_capture(capture, source, profile, image) == PIN[1:],
                    "Different universal macOS executable")
        platforms.check_bundle(builds, profile, image, PIN[1:])
        return dict(report, macos_universal=dict(bytes=PIN[1], sha256=PIN[2]),
                    executable_bytes_checked=capture is not None, llvm_bytes_checked=False), source
    except (OSError, KeyError, AttributeError, IndexError, TypeError, RecursionError) as exc:
        raise ValueError("Missing or malformed alpha.9 evidence") from exc


def audit(root=LAB, *, capture=None):
    return _checked(root, capture)[0]


def receipt_inputs(binary):
    """Return the pinned Linux checker inputs for a shipped alpha.9 receipt."""
    report, source = _checked(LAB, None)
    require(binary == report["targets"][NATIVE]["sha256"], "Unexpected alpha.9 Linux executable")
    return source


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=LAB)
    parser.add_argument("--capture", type=Path, help="Combined capture from package_ir.py")
    args = parser.parse_args()
    try:
        print(json.dumps(audit(args.root, capture=args.capture), indent=2, sort_keys=True))
    except ValueError as error:
        parser.error(str(error))
