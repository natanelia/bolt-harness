#!/usr/bin/env python3
"""Compare all endpoint truth tables in Python, JS and TS with the offline CLI.

A dry run uses only bh preview. --live performs 48 fresh checks (96 VMs).
Each generated expression is built from endpoint membership tests only.
"""
import argparse
import difflib
import hashlib
import json
from pathlib import Path
import random
import shutil
import subprocess
import tempfile
import time

import ci_check as ci
from measure import hardware, pressure
from report import manifest, require

ROOT = Path(__file__).resolve().parents[1]
EDGES = ("AC", "AB", "BA", "BB")
SEED = 20261220


def order():
    items = [(lang, rule) for lang in ci.FILES for rule in range(16)]
    random.Random(SEED).shuffle(items)
    return items


def generate(lang, rule):
    """Construct disjunctive normal form. No candidate-authored program is run here."""
    name = ci.FILES[lang]
    original = (ROOT/"examples"/lang/name).read_bytes().decode("ascii")
    if lang == "python":
        initial, never, disjoin = "src not in gone", "False", " or "
        def term(i):
            source = "src in gone" if i & 2 else "src not in gone"
            target = "dst in gone" if i & 1 else "dst not in gone"
            return f"({source} and {target})"
    else:
        initial, never, disjoin = "!gone.has(from)", "false", " || "
        def term(i):
            source = "gone.has(from)" if i & 2 else "!gone.has(from)"
            target = "gone.has(to)" if i & 1 else "!gone.has(to)"
            return f"({source} && {target})"
    expression = disjoin.join(term(i) for i in range(4) if rule & (1 << i)) or never
    require(len(expression) <= 256 and original.count(initial) == 1, "Fixture preimage changed")
    result = original.replace(initial, expression)
    patch = "".join(difflib.unified_diff(original.splitlines(True), result.splitlines(True), "a/"+name, "b/"+name))
    return original.encode(), result.encode(), patch.encode()


def reference(rule):
    rows, misses = [], []
    for i, (graph, removed) in enumerate(ci.cases()):
        links = [list(edge) for edge in graph.split()]
        expected = [pair for pair in links if set(pair).isdisjoint(removed)]
        output = [pair for pair in links if rule & (1 << (2 * int(pair[0] in removed) + int(pair[1] in removed)))]
        rows.append(dict(id=i, output=output, previous=links))
        if output != expected:
            misses.append((i, expected, output))
    digest = ci.digest(b"bolt.observations/1", json.dumps(rows, separators=(",", ":")).encode("ascii"))
    return rows, misses, digest


def validate(row, live):
    """Recompute bytes and all 44 outputs without invoking the binary."""
    lang, rule = row["language"], row["mask"]
    name = ci.FILES[lang]
    original, postimage, patch = generate(lang, rule)
    preview = row["preview"]
    v = preview["result"]
    require(preview["status"] == "answered" and preview["exit"] == 0 and "receipt" not in preview
            and v["schema"] == "bolt.preview/1" and v["language"] == lang and v["patch"].encode() == patch
            and v["verification"] == "not_run" and not v["host_changes"]
            and v["checks_run"] == v["model_calls"] == v["metered_microusd"] == 0, "Unexpected preview authority")
    mode = v["base"]["mode"]
    require(v["base"] == manifest(name, mode, original) and v["candidate"] == manifest(name, mode, postimage),
            "Preview does not identify the complete source")
    require(tuple(item["edge"] for item in v["rows"]) == EDGES, "Preview row inventory changed")
    actual = sum((1 << i) for i, item in enumerate(v["rows"]) if item["predicted"] == "keep")
    require(actual == rule and v["disagreements"] == (rule ^ 1).bit_count(), "Preview disagrees with this rule")
    rows, misses, digest = reference(rule)
    require(all(["".join(pair) for pair in rows[i]["output"]] == v[key]
                for i, key in enumerate(("after_removing_b", "if_nothing_removed"))), "Wrong predicted examples")
    if not live:
        require("check" not in row, "Dry run unexpectedly dispatched a check")
        return
    check = row["check"]
    receipt = check["receipt"]
    require(check["status"] == receipt["status"] == ("failed" if misses else "verified")
            and receipt["exit"] == check["exit"] == row["exit"] == int(bool(misses)), "Wrong runtime verdict")
    require(receipt["candidate"] == v["candidate"] and receipt["base"] == v["base"]
            and receipt["environment"]["language"] == lang and receipt["route"] == "external"
            and receipt["contract"]["digest"] == ci.CONTRACT and receipt["environment"]["runner"] == ci.IMAGE
            and not receipt["unresolved_effects"] and not receipt["host_changes"], "Evidence binding changed")
    before, after = receipt["before"], receipt["after"]
    require(before["reproduced"] and before["digest"] == ci.expected("baseline")["digest"]
            and before["revision"] == v["base"]["revision"], "Baseline mismatch")
    require(after["digest"] == digest and after["revision"] == v["candidate"]["revision"]
            and after["passed"] == 44 - len(misses) and after["inventory"] == 44 and after["skips"] == 0
            and after["previous_unchanged"] and after["witness"] == rows[0] and after["boundary"] == rows[1],
            "Isolated output differs from the independent reference")
    failure = after["first_failure"]
    require((failure is None if not misses else
             (failure["id"], failure["expected"], failure["actual"]) == misses[0]), "First failing case mismatch")
    u = receipt["usage"]
    require(u["guest_attempts"] == 2 and
            u["metered_calls"] == u["model_calls"] == u["amount_microusd"] == u["outstanding_microusd"] == 0,
            "Unexpected cost or dispatch count")
    require((receipt["trace"]["first_valid_candidate_us"] is None) == bool(misses), "Eligibility mismatch")


def trial(binary, work, lang, rule, live):
    project = work/lang
    patch = work/"selected.patch"
    original, _, delta = generate(lang, rule)
    require((project/ci.FILES[lang]).read_bytes() == original, "Working fixture changed")
    patch.write_bytes(delta)
    state = work/f"private-{lang}-{rule}"
    args = [binary, "--state", state, "--json"]
    selection = ["--base", project, "--patch", patch, "--contract", "stale-link"]
    preview = ci.decode(subprocess.check_output([*args, "preview", *selection], cwd=work, timeout=15))[-1]
    row = dict(language=lang, mask=rule, preview=preview)
    require(not state.exists(), "Preview created private state")
    validate(row, False)
    if live:
        expected = preview["result"]["candidate"]["revision"]
        row.update(pressure=pressure(), started_ms=time.time_ns()//1_000_000)
        start = time.monotonic_ns()
        process = subprocess.run([*args, "check", *selection, "--expected-revision", expected], cwd=work,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        elapsed = (time.monotonic_ns()-start)//1000
        stream = ci.decode(process.stdout)
        require(not process.stderr and len(stream) == 21, "Unexpected diagnostics or event count")
        row.update(check=stream[-1], elapsed_us=elapsed, exit=process.returncode,
                   stream_sha256=hashlib.sha256(process.stdout).hexdigest())
        require((project/ci.FILES[lang]).read_bytes() == original and patch.read_bytes() == delta, "Inputs changed")
    return row


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--binary", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--live", action="store_true", help="Run the 48 guest pairs on the pinned Linux release")
    args = p.parse_args()
    binary = args.binary.resolve(strict=True)
    expected = hashlib.sha256(binary.read_bytes()).hexdigest()
    if args.live:
        require(expected == ci.EXECUTABLE, "Live trials require the reviewed Linux release")
    with args.out.open("x", encoding="utf-8") as f, tempfile.TemporaryDirectory(prefix="bolt-predicates-") as temp:
        def emit(data):
            f.write(json.dumps(data, separators=(",", ":"), sort_keys=True)+"\n")
            f.flush()
        work = Path(temp)
        cli = work/("bh"+binary.suffix)
        shutil.copyfile(binary, cli)
        cli.chmod(0o500)
        require(hashlib.sha256(cli.read_bytes()).hexdigest() == expected, "Binary changed")
        emit(dict(schema="bolt.filter-lab/1", binary_sha256=expected, host=hardware(), seed=SEED, live=args.live))
        for lang in ci.FILES:
            subprocess.check_call([cli, "fixture", "--language", lang, "--out", work/lang], cwd=work,
                                  stdout=subprocess.DEVNULL, timeout=15)
        for i, (lang, rule) in enumerate(order()):
            row = trial(cli, work, lang, rule, args.live)
            emit(row)
            validate(row, args.live)
            print(f"{i+1:2}/48 {lang:10} {rule:04b} {row.get('check', row['preview'])['status']}", flush=True)
        emit(dict(completed=len(order()), guest_attempts=96 if args.live else 0))


if __name__ == "__main__":
    main()
