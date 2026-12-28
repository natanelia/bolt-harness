#!/usr/bin/env python3
"""Replay and pair the editor memory and continuous timing experiments."""
from pathlib import Path
from hashlib import sha256
import json
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pair
from compare import distribution, require

PACKED = 'b7aa1ce67c84043e0949718698dd0cdf10145b1ed05f02d3852361fb0e998a69'
PATCH = '3bd882d3b6cf84b33f1d8bbcc0caa58750173252ab39045f5d854692675082c7'


def study(base=HERE, name="packed", digest=PACKED):
    def read(continuous):
        path = base / (name + ("-wall" if continuous else "-prompt") + ".jsonl")
        with path.open("rb") as f:
            header = pair.take(f)
        require(header["schema"] == (pair.driver.CONTINUOUS if continuous else pair.driver.SCHEMA)
                and header["binaries"]["trial"] == digest and header["cycles"] >= 100
                and header["copies"] == 8, "Wrong build, recording or sample size")
        identity = {k: header[k] for k in ("cpu", "platform", "quota", "fixture", "cycles", "copies")}
        return identity, pair.driver.audit(path, require_continuous=continuous)

    ident, prompt = read(False)
    again, wall = read(True)
    require(again == ident, "The experiments are not comparable")
    return prompt, wall


def measure(table, form, *keys):
    def extract(arm):
        values = {}
        for row in table[form, arm]:
            point = row
            for k in keys:
                point = point[k]
            values[row["cycle"]] = point
        require(len(values) == len(table[form, arm]), "Repeated cycle")
        return values

    a, b = extract("control"), extract("trial")
    require(a.keys() == b.keys() and a, "Missing paired observations")
    return dict(control=distribution(a.values()), trial=distribution(b.values()),
                paired_ratio=distribution(b[i] / a[i] for i in a),
                wins=sum(b[i] < a[i] for i in a), ties=sum(b[i] == a[i] for i in a))


def report(prompt, wall):
    return {form: {**{k: measure(prompt, form, "prompt", k)
                        for k in ("Pss", "Pss_Anon", "Pss_File", "text")},
                   "preview": measure(prompt, form, "preview", "Pss"),
                   "sampled_start_ns": measure(prompt, form, "start_ns"),
                   **{k: measure(wall, form, k)
                      for k in ("start_ns", "grant_ns", "view_ns", "elapsed_ns")}}
            for form in pair.driver.FORMS}


if __name__ == "__main__":
    require(sha256((HERE / "packed.patch").read_bytes()).hexdigest() == PATCH, "Layout changed")
    print(json.dumps(report(*study()), indent=2))
