#!/usr/bin/env python3
"""Audit the alpha.9 model checks offline. Keep search research out of product totals."""
import json
import subprocess
import sys

import audit_formal8 as previous
from check_evidence import digest, require


# Folder, generated, distinct, depth, rejected mutations, witnesses.
CASES = {
    "TerminalDelivery": ("terminal/delivery/model", 320, 220, 5, 14, 13),
    "PackPreview": ("addons/pack-preview", 1377, 1053, 6, 12, 6),
    "SearchGroup": ("addons/grouped-search/model", 1457, 1050, 10, 20, 10),
    "ReceiptUpgrade": ("sessions/upgrade/model", 63, 40, 12, 40, 15),
    "LeafWindow": ("search/leaf-window/model", 1569, 1241, 8, 7, 6),
}
PIN = "d93b76817a5819881f69c8310f0b137793157d03475ee05a4bf913ddd70d817d"


def snapshot():
    paths = ["experiments/addons/pack-preview/preview.py"]
    for name, (folder, *_) in CASES.items():
        paths.extend(f"experiments/{folder}/{file}" for file in
                     ("verify.py", name + ".tla", name + ".cfg", *previous.ENGINES))
    return previous.read_files(paths)


def binding(files):
    return digest("bolt.formal9/1", previous.PIN.encode(),
                  *(v for k in sorted(files) for v in (k.encode(), files[k])))


def pairs(files):
    return {name: previous.compare_pair(name, files, f"experiments/{folder}/", counts)
            for name, (folder, *counts) in CASES.items()}


def audit():
    files = snapshot()
    require(binding(files) == PIN, "Changed experiment drivers, specifications or model results")
    current = pairs(files)
    leaf = current.pop("LeafWindow")
    before = previous.audit()
    base = before["combined"]
    totals = {key: base[key] + sum(metrics[key] for metrics in current.values())
              for key in ("states", "mutations", "witnesses")}
    return dict(alpha8=base, additional=current, combined=dict(models=base["models"] + len(current), **totals),
                research=dict(before["research"], LeafWindow=leaf))


if __name__ == "__main__":
    try:
        print(json.dumps(audit(), indent=2))
    except (ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired) as exc:
        sys.exit(f"Formal audit failed. {exc}")
