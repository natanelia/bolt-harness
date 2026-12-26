#!/usr/bin/env python3
"""Reconcile a directory pair, a separate wait4 control and the 19 parity checks.

Run from a trusted Bolt source root. Reads local evidence only, with no child processes.
"""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import stat
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import paired_directory as pair
import audit_reader as reader
from compare import distribution, require

HOST = ("arch", "kernel", "cpu", "quota", "affinity")
CASES = {
    "answered": "ordered_counts pinned restored_bytes restored_identity bytes_65536 bytes_65537 "
                "narrowed ignored_invalid_outside_glob final",
    "blocked": "invalid_utf8 terminal_control linked_leaf multiple_links aliased_names",
    "stale": "changed_non_hit added_caller removed_non_hit identical_replacement changed_mode",
}
COMMAND = ("wall_ns", "cpu_us", "observed_us", "recheck_us", "outside_passes_ns",
           "minor_faults", "voluntary_switches", "forced_switches")
TERMINAL = ("wall_ns", "Pss", "Pss_Anon", "Pss_File", "Rss", "fds", "threads", "rchar")


class Capture:
    """Pass the same bounded bytes to an existing auditor and to the paired reader."""
    def __init__(self, path):
        self.info = path.lstat()
        require(stat.S_ISREG(self.info.st_mode) and 0 < self.info.st_size < 4 << 20, "Bad capture")
        with path.open("rb") as stream:
            self.data = stream.read(4 << 20)
        require(len(self.data) == self.info.st_size, "Changed capture size")
        self.sha = sha256(self.data).hexdigest()

    def stat(self):
        return self.info

    def open(self, mode):
        require(mode == "rb", "Read-only replay")
        return BytesIO(self.data)

    def rows(self):
        return [json.loads(line, object_pairs_hook=reader.unique) for line in self.data.splitlines()]


def ratio(a, b):
    return b * 1_000_000 // a


def metrics(pairs, keys, known):
    out = {}
    for k in keys:
        a, b = ([r[arm][k] for r in pairs] for arm in pair.ARMS)
        stats = {arm: known[arm].get(k) or distribution(v) for arm, v in zip(pair.ARMS, (a, b))}
        stats["delta"] = distribution(y - x for x, y in zip(a, b, strict=True))
        if min(a) > 0:
            ratios = sorted(ratio(x, y) for x, y in zip(a, b, strict=True))
            center = known.get("paired_ratio_ppm", {}).get(k) or distribution(ratios)
            stats["paired_ratio_ppm"] = dict(center, p10=ratios[(len(a)-1)//10], p90=ratios[(9*len(a)-1)//10])
        out[k] = stats
    # The eight-literal ordering is randomized but need not be balanced.
    orders = {arm: distribution(ratio(r["control"]["wall_ns"], r["candidate"]["wall_ns"])
                                for r in pairs if next(iter(r)) == arm) for arm in pair.ARMS}
    wins = sum(r["candidate"]["wall_ns"] < r["control"]["wall_ns"] for r in pairs)
    return dict(metrics=out, faster=wins, wall_ratio_ppm_by_first=orders)


def collect(rows, mode, cycles):
    pairs = [{} for _ in range(cycles)]
    for r in rows:
        if not r["trial"] or (mode and r["mode"] != mode):
            continue
        v = r["sample"] if mode else r
        if mode == "terminal":
            v = dict(wall_ns=v["ns"], rchar=v["reads"][0], **v["process"])
        else:
            v["outside_passes_ns"] = v["wall_ns"] - 1000 * (v["observed_us"] + v["recheck_us"])
        arm = r["arm"] if mode else {"control": "control", "bolt": "candidate"}[r["arm"]]
        pairs[r["trial"] - 1][arm] = v
    return pairs


def report(checks, directory, tree, *, candidate_sha256=None):
    g, d, t = map(Capture, (checks, directory, tree))
    ds = pair.audit(d)
    ph, *prows, _ = d.rows()
    with t.open("rb") as stream:
        th = reader.record(stream)
        ts = reader.tree(th, stream)
    _, *trows, end = t.rows()
    n = ph["cycles"]
    require(th["schema"] == "bolt.tree-search/3" and th["wait4"] is True and th["width"] == 512
            and not th["globs"] and th["arms"] == ["bolt", "control"] and not th["workers"]
            and th["cycles"] == n and th["files"] == ph["files"]
            and th["script"] == ph["drivers"]["bench_tree.py"]
            and th["launcher"] == pair.digest(pair.ROOT / "scripts/measure_child.cpp")
            and end["end"]["time_ns"] >= th["start"]["time_ns"], "Different wait4 conditions")
    require(all(ph[k] == th[k] for k in HOST) and th["binaries"] ==
            {"bolt": ph["binaries"]["candidate"], "control": ph["binaries"]["control"]},
            "Different hosts, CPU assignments or executable identities")
    binaries = {arm: ph["binaries"][arm]["sha256"] for arm in pair.ARMS}
    require(candidate_sha256 in (None, binaries["candidate"]), "Different candidate SHA-256")
    guard = json.loads(g.data, object_pairs_hook=reader.unique)
    cases = {name: status for status, names in CASES.items() for name in names.split()}
    require(guard["schema"] == "bolt.directory-pair-checks/1" and guard["binary"] == binaries
            and guard["driver"] == pair.digest(HERE / "check_leaf_window.py") and guard["cases"] == cases
            and guard["host"] == "Linux x86-64" and guard["provider"] is False and guard["files"] == 2050,
            "Missing or different parity checks")
    wait = {arm: dict(wall_ns=ts[label]) for arm, label in zip(pair.ARMS, ("control", "bolt"))}
    return dict(schema="bolt.directory-comparison/1", files=ph["files"], pairs=n, binaries=binaries,
                host={k: ph[k] for k in HOST}, checks=len(cases), checks_affinity=guard["affinity"],
                sha256=dict(checks=g.sha, directory=d.sha, tree=t.sha),
                terminal=metrics(collect(prows, "terminal", n), TERMINAL, ds["terminal"]),
                fresh=metrics(collect(prows, "command", n), COMMAND + ("user_us", "system_us"), ds["command"]),
                wait4=metrics(collect(trows, None, n), COMMAND + ("maxrss_kib",), wait))


def table(result):
    print(f"{result['files']:,} files · {result['pairs']} measured pairs per mode · {result['checks']} checks")
    print("Control", result["binaries"]["control"])
    print("Candidate", result["binaries"]["candidate"])
    print(f"Four-term tree {4096:,} KiB · eight-term tree {result['files'] // 2:,} KiB")
    for mode, title in (("terminal", "Grouped PTY · 4 terms"), ("fresh", "New process · 4 terms"),
                        ("wait4", "New process · 8 terms · wait4")):
        section = result[mode]
        print(f"\n{title} · candidate quicker in {section['faster']}/{result['pairs']}")
        print("Metric                Control p50 / p95  Candidate p50 / p95    Δ p50     Pair ratio p10 / p50 / p90")
        for k, item in section["metrics"].items():
            scale = 1e6 if k.endswith("_ns") else 1e3 if k.endswith("_us") else 1
            label = k.rsplit("_", 1)[0] + "_ms" if scale > 1 else k
            fmt = lambda x: f"{x / scale:.3f}" if scale > 1 else str(x)
            cells = [f"{fmt(item[arm]['p50']):>9} / {fmt(item[arm]['p95']):>8}" for arm in pair.ARMS]
            p = item.get("paired_ratio_ppm")
            band = " / ".join(f"{p[q]/1e6:.3f}" for q in ("p10", "p50", "p90")) if p else "—"
            print(f"{label:<20} {cells[0]} {cells[1]}   {fmt(item['delta']['p50']):>8}     {band}")
        for first, x in section["wall_ratio_ppm_by_first"].items():
            if x:
                print(f"{first} first · {x['n']} pairs · median wall ratio {x['p50']/1e6:.3f}")
    print("\nRatios divide candidate by control within each pair. Bands show sample variation.")
    print("Times in ms. RSS/PSS in KiB. Dashes indicate a zero baseline. Terminal counters are prompt snapshots. wait4 RSS is a child peak.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("checks", "directory", "tree"):
        cli.add_argument(name, type=Path)
    cli.add_argument("--json", action="store_true")
    cli.add_argument("--candidate-sha256", help="Expected candidate digest from its build record")
    args = cli.parse_args()
    try:
        data = report(args.checks, args.directory, args.tree, candidate_sha256=args.candidate_sha256)
    except (ValueError, OSError, TypeError, KeyError, IndexError, AttributeError, RecursionError) as e:
        cli.error(str(e))
    if args.json:
        print(json.dumps(data, sort_keys=True, indent=2, allow_nan=False))
    else:
        table(data)
