#!/usr/bin/env python3
"""Exercise host and guest evidence for a refactor and a feature without a provider."""
import argparse
import difflib
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import time

LANGUAGES = ["python", "typescript"]
VARIANTS = ["equivalent", "changed-result", "unchanged-source", "feature"]


def fixture(language, variant):
    feature = variant == "feature"
    py = language == "python"
    name = "cost.py" if py else "cost.mts"
    cases = [dict(name=label, args=[x], before=2 * x, after=max(2 * x, 0) if feature else 2 * x)
             for label, x in [("zero", 0), ("negative", -1), ("positive", 3)]]
    counts = [] if feature else [
        dict(name="old expression", path=name, literal="x + x", before=1, after=0),
        dict(name="new expression", path=name, literal="x * 2", before=0, after=1)]
    contract = dict(kind="function", purpose="feature" if feature else "equivalence",
                    entry=name, function="double", cases=cases, structure=counts)
    template = "def double(x):\n    return {}\n" if py else "export const double = (x: number) => {};\n"
    expression = {
        "feature": "max(0, x + x)" if py else "Math.max(0, x + x)",
        "equivalent": "x * 2",
        "changed-result": "x * 2 if x >= 0 else 0" if py else "x >= 0 ? x * 2 : 0",
        "unchanged-source": "(x + x)",
    }[variant]
    return contract, template.format("x + x"), template.format(expression)


def case(binary, language, variant):
    contract, before, after = fixture(language, variant)
    wrong = variant in ("changed-result", "unchanged-source")
    name = contract["entry"]
    with tempfile.TemporaryDirectory(prefix="nymcode-equivalence-") as dirname:
        path = Path(dirname)
        repo, patch, plan = path / "project", path / "edit.patch", path / "plan.json"
        repo.mkdir()
        (repo / name).write_bytes(before.encode())
        plan.write_text(json.dumps(contract))
        patch.write_bytes("".join(difflib.unified_diff(
            before.splitlines(True), after.splitlines(True), "a/" + name, "b/" + name)).encode())

        def run(expected, *args):
            result = subprocess.run([binary, "--state", path / "state", "--json", "--timeout", "180", *args],
                                    cwd=repo, capture_output=True, text=True, timeout=200)
            rows = [json.loads(line) for line in result.stdout.splitlines()]
            if (result.returncode != expected or not rows or rows[-1]["event"] != "terminal"
                    or len([e for e in rows if e.get("event") == "terminal"]) != 1):
                raise RuntimeError((language, variant, args[0], result.returncode, result.stdout[-2200:], result.stderr[-300:]))
            return rows

        exit_code = int(wrong)
        start = time.monotonic_ns()
        rows = run(exit_code, "check", "--patch", patch, "--file", name, "--contract", plan)
        wall = (time.monotonic_ns() - start) // 1000
        receipt = rows[-1]["receipt"]
        task = receipt["task"]
        omitted = [c["name"] for c in contract["cases"]] if variant == "unchanged-source" else []
        assert receipt["usage"]["guest_attempts"] == (1 if omitted else 2)
        assert receipt["usage"]["decisions"] == 0
        assert not receipt["host_changes"] and not receipt["unresolved_effects"]
        assert receipt["status"] == ("failed" if wrong else "verified")
        total = len(contract["cases"]) + len(contract["structure"])
        failures = {"changed-result": ["negative"], "unchanged-source": ["old expression", "new expression"]}.get(variant, [])
        assert receipt["before"]["passed"] == total and receipt["after"]["total"] == total
        assert receipt["after"]["failures"] == failures
        assert receipt["after"].get("not_run", []) == omitted
        assert receipt["after"]["passed"] == total - len(failures) - len(omitted)
        review = run(exit_code, "review", task)[-1]["receipt"]
        assert review["after"] == receipt["after"]
        details = run(exit_code, "explain", task)
        obligations = [r["data"] for r in details if r.get("operation") == "obligation"
                       and r["data"]["id"].startswith("candidate.")]
        assert len(obligations) == total
        assert [o["criterion"] for o in obligations if o["state"] == "unavailable"] == omitted
        assert all(not o["evidence_refs"] for o in obligations if o["state"] == "unavailable")
        assert [o["criterion"] for o in obligations if o["state"] == "contradicted"] == failures
        assert [o["criterion"] for o in obligations if o["verifier"] == "host literal count"] == [
            c["name"] for c in contract["structure"]]
        destination = path / "export"
        run(2 if wrong else 0, "export", task, "--out", destination)
        if wrong:
            assert not destination.exists()
        else:
            assert (destination / "COMPLETE").is_file()
            assert json.loads((destination / "receipt.json").read_text())["candidate"] == receipt["candidate"]
            assert after.splitlines()[-1] in (destination / "change.patch").read_text()
        plan.write_text(json.dumps(contract) + "\n")
        stale = run(1 if wrong else 5, "review", task)[-1]["receipt"]
        assert any(p["status"] == "stale" for p in stale["reasons"])
        assert (repo / name).read_bytes() == before.encode()
        return dict(language=language, variant=variant, contract=contract, original=before, candidate=after,
                    receipt=receipt, obligations=obligations, export_checked=True, replayed=True,
                    stale_blocked=True, checkout_unchanged=True, wall_us=wall)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--language", choices=LANGUAGES, action="append")
    parser.add_argument("--variant", choices=VARIANTS, action="append")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    report = {"binary": hashlib.sha256(binary.read_bytes()).hexdigest(), "results": []}
    for language in args.language or LANGUAGES:
        for variant in args.variant or VARIANTS:
            row = case(binary, language, variant)
            report["results"].append(row)
            print(language, variant, row["receipt"]["status"], row["receipt"]["after"]["failures"],
                  round(row["wall_us"] / 1e6, 3), "s", flush=True)
    if args.out:
        with args.out.open("x") as out:
            json.dump(report, out, separators=(",", ":"))
            out.write("\n")


if __name__ == "__main__":
    main()
