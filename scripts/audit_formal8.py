#!/usr/bin/env python3
"""Cross-check saved alpha.8 TLA+ results without launching either model checker.

The 45-model baseline is inherited from alpha.7. ProfilePreflight and SessionPage
are additional models. FrozenSelection belongs to a research experiment only.
These are finite abstractions, not proofs about the compiled executables.
"""
import hashlib
import json
import stat
import subprocess
import sys

from check_evidence import ROOT, digest, require

# Directory, generated states, distinct states, depth, rejected mutations, reachable examples.
CASES = {
    "ProfilePreflight": ("addons/preflight", 409, 220, 14, 27, 11),
    "SessionPage": ("sessions", 1047, 557, 5, 25, 7),
    "FrozenSelection": ("search/frozen", 459, 241, 7, 19, 5),
}
ENGINES = {"report.json": ("tla-ts", "0.0.24"), "report-tlc.json": ("tlc", "1.8.0")}
# Bind the experiment drivers and both complete reports, including counterexample
# names and step counts. The earlier suite checks model sources and projects traces.
PIN = "d8964ba07eaa7072a0e6dc34976b33acf98fc8118afbe83b796ec4dddb704ccc"


def snapshot():
    paths = ["formal/" + name for name in ("audit.py", "check.py", "recorded.py", "package.json",
                                          "package-lock.json", "AgentReplay.tla", "AgentReplay.cfg")]
    paths.append("evidence/alpha7/formal.json")
    for model, (directory, *_) in CASES.items():
        paths.extend(f"experiments/{directory}/model/{name}" for name in
                     ("verify.py", model + ".tla", model + ".cfg", *ENGINES))
    return read_files(paths)


def read_files(paths):
    data = {}
    for name in paths:
        path = ROOT / name
        require(stat.S_ISREG(path.lstat().st_mode), "Expected regular input " + name)
        with path.open("rb") as stream:
            data[name] = stream.read(262145)
        require(0 < len(data[name]) <= 262144, "Empty or oversized input " + name)
    return data


def binding(files):
    return digest("bolt.formal8/1", *(x for name in sorted(files) for x in (name.encode(), files[name])))


def pair(model, files):
    directory, *expected = CASES[model]
    return compare_pair(model, files, f"experiments/{directory}/model/", expected)


def compare_pair(model, files, folder, expected):
    reports = []
    for name, engine in ENGINES.items():
        row = json.loads(files[folder + name])
        require((row.pop("engine"), row.pop("version")) == engine, "Unexpected checker for " + model)
        reports.append(json.dumps(row, sort_keys=True, allow_nan=False))
    require(reports[0] == reports[1], "Model checkers disagree on " + model)
    for key, suffix in (("model", ".tla"), ("config", ".cfg")):
        require(row[key] == hashlib.sha256(files[folder + model + suffix]).hexdigest(),
                "Source or config mismatch for " + model)
    for group in ("mutations", "witnesses"):
        for label, case in row[group].items():
            require(type(case["steps"]) is int and case["steps"] > 0 and case["violated"]
                    and (group != "witnesses" or case["violated"] == "Unreachable" + label),
                    "Missing counterexample or witness for " + model)
    result = dict(generated=row["generated"], states=row["distinct"], depth=row["depth"],
                  mutations=len(row["mutations"]), witnesses=len(row["witnesses"]))
    require(list(result.values()) == expected, "Changed coverage for " + model)
    return result


def audit():
    files = snapshot()
    require(binding(files) == PIN, "Changed drivers, inputs or saved model checks")
    extra = {model: pair(model, files) for model in CASES}
    research = extra.pop("FrozenSelection")
    # The historical driver uses module names that also occur outside formal/.
    p = subprocess.run([sys.executable, "-EsSB", str(ROOT / "formal/audit.py")],
                       capture_output=True, timeout=60)
    require(p.returncode == 0 and len(p.stdout) < 4096, "Failed historical formal audit")
    base = json.loads(p.stdout)
    counts = {k: base[k] + sum(x[k] for x in extra.values()) for k in ("states", "mutations", "witnesses")}
    return dict(baseline=base, additional=extra, combined=dict(models=base["models"] + len(extra), **counts),
                research=dict(FrozenSelection=research))


if __name__ == "__main__":
    try:
        print(json.dumps(audit(), indent=2))
    except (ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired) as exc:
        sys.exit(f"Formal audit failed. {exc}")
