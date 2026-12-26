#!/usr/bin/env python3
"""Validate the paired file feed study, including the randomized order and fixed input IDs."""
import argparse
import csv
from itertools import permutations
from pathlib import Path
from statistics import median


INPUTS = {
    1: "27f8008f394c8ab4309c52de9b9d70492405281e3c3797e9fd025102494f8efd",
    8: "ea2870cf4017d5796169e03904652effead4727bffcd9a0ff96028cdb1253aa7",
    32: "69693e7cf18660ecf4f2db18702829012b893a959aa2a61c1563c8808a6a0741",
}
REPEATS = 102
ARMS = ["current_ns", "aligned_ns", "coalesced_ns"]


def orders():
    state = 0x92ca31b5
    for size in INPUTS:
        choices = ["".join(x) for x in permutations("012")]
        yield size, 0, "012"
        for i in range(REPEATS // 6):
            for pos in range(5, 0, -1):
                state ^= (state << 13) & 0xffffffff
                state ^= state >> 17
                state ^= (state << 5) & 0xffffffff
                j = state % (pos + 1)
                choices[pos], choices[j] = choices[j], choices[pos]
            for k, order in enumerate(choices, 1):
                yield size, 6 * i + k, order


def summarize(path):
    data = {size: [] for size in INPUTS}
    with path.open(newline="", encoding="ascii") as h:
        rows = csv.DictReader(h)
        if rows.fieldnames != ["mib", "trial", "order", *ARMS, "blake3"]:
            raise ValueError("Wrong column headers")
        for (size, trial, order), row in zip(orders(), rows, strict=True):
            if (None in row or row["mib"] != str(size) or row["trial"] != str(trial)
                    or row["order"] != order or row["blake3"] != INPUTS[size]):
                raise ValueError(f"Unexpected input, trial or arm order at line {rows.line_num}")
            ns = [int(row[x]) for x in ARMS]
            if min(ns) <= 0:
                raise ValueError("Invalid duration")
            if trial:
                data[size].append(ns)
    for size, values in data.items():
        arms = []
        for column in zip(*values, strict=True):
            seq = sorted(column)
            arms.append(f"{seq[50] / 1e6:.3f}/{seq[96] / 1e6:.3f}")
        saved = [median(v[0] - v[i] for v in values) / 1e6 for i in [1, 2]]
        print(path.name, size, "MiB", *arms, "ms, paired median savings",
              *(f"{v:.3f}" for v in saved))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("samples", type=Path, nargs="+")
    for source in cli.parse_args().samples:
        summarize(source)
