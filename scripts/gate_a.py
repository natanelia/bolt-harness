#!/usr/bin/env python3
"""Run Gate A through the actual CLI and leave only shareable synthetic evidence."""
from argparse import ArgumentParser
import hashlib
import json
import shutil
from pathlib import Path
import signal
import subprocess
import tempfile
import time

from measure import hardware, parse_lines, pressure

ROOT = Path(__file__).resolve().parents[1]


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def tree(root):
    return {f.relative_to(root).as_posix(): [f.stat().st_mode, hashlib.sha256(f.read_bytes()).hexdigest()]
            for f in root.rglob("*") if f.is_file()}


def save(path, value):
    with path.open("x", encoding="utf-8") as f:
        json.dump(value, f, indent=2, sort_keys=True)
        f.write("\n")


class Gate:
    def __init__(self, binary, out, work):
        self.binary = binary
        self.out = out
        self.work = work
        self.state = work/"private"
        self.rows = []
        self.runs = []
        self.projects = {lang: work/lang for lang in ["python", "javascript", "typescript"]}

    def invoke(self, args, expected, action=None):
        p = subprocess.Popen([self.binary, "--json", "--state", self.state, *args],
                             stdout=subprocess.PIPE, cwd=self.work)
        lines = []
        acted = False
        for raw in p.stdout:
            lines.append(raw)
            e = json.loads(raw)
            if not acted and action and e.get("event") == "guest_created":
                action(p)
                acted = True
        code = p.wait()
        self.events = b"".join(lines)
        terminal = parse_lines(self.events)
        require(code == terminal["exit"] == expected, f"{args[0]} got {code}, expected {expected}. {terminal.get('reason', '')} {terminal.get('receipt', {}).get('reasons', [])}")
        require(not action or acted, "The intended failure injection never ran.")
        require(self.work.as_posix() not in json.dumps(terminal.get("receipt", {})), "Private directory leaked")
        return terminal

    def trial(self, name, args, expected_code, expected_status, attempts, calls, action=None):
        before = {k: tree(v) for k, v in self.projects.items()}
        ambient = pressure()
        start = time.monotonic_ns()
        t = self.invoke(args, expected_code, action)
        wall = (time.monotonic_ns() - start)//1000
        r = t["receipt"]
        require(t["status"] == r["status"] == expected_status, f"{name} status mismatch")
        require(r["schema"] == "bolt.receipt/1" and not r["host_changes"], "Publication or receipt format violation")
        require(not r["unresolved_effects"], "Unreconciled guest")
        require(r["usage"]["guest_attempts"] == attempts and r["usage"]["model_calls"] == calls, "Unexpected dispatch")
        require(r["usage"]["metered_calls"] == r["usage"]["amount_microusd"] == r["usage"]["outstanding_microusd"] == 0, "Unexpected metering")
        require(r["review"]["decision"] == "pending" and r["review"]["review_ms"] is None, "Fictitious human review")
        if name != "changed-during-run":
            require(before == {k: tree(v) for k, v in self.projects.items()}, "Working bytes or modes changed")
        for i, span in enumerate(r["trace"]["spans"]):
            require(span["seq"] == i+1 and span["parents"] == ([i] if i else []), "Invalid serial dependency chain")
            require(span["queue_us"] <= span["start_us"] <= span["finish_us"] <= r["elapsed_us"], "Invalid span clock")
        if expected_status == "verified":
            b, a = r["before"], r["after"]
            require(b["witness"]["output"] == [["A", "B"], ["A", "C"]] and b["reproduced"], "Wrong baseline identity")
            require(a["witness"]["output"] == [["A", "C"]], "Survivor lost")
            require(a["witness"]["previous"] == b["witness"]["previous"] == [["A", "B"], ["A", "C"], ["B", "A"]], "Prior map changed")
            require(a["boundary"]["output"] == b["witness"]["previous"], "Boundary changed")
            require(a["passed"] == a["inventory"] == 44 and a["skips"] == 0 and a["previous_unchanged"], "Wrong inventory")
            require(all(obligation["state"] == "supported" for obligation in r["obligations"]), "Open obligation")
            require(r["trace"]["first_valid_candidate_us"] <= r["elapsed_us"], "Missing acceptance time")
            require(r["trace"]["memory"]["qemu_peak_rss_kib"] > 0, "Missing emulator peak")
        else:
            require(r["trace"]["first_valid_candidate_us"] is None, "False green")
        save(self.out/(name+".json"), t)
        require(self.work.as_posix().encode() not in self.events, "Private directory leaked in an event")
        with (self.out/(name+".events.jsonl")).open("xb") as stream:
            stream.write(self.events)
        self.rows.append(dict(name=name, task=t["task"], exit=expected_code, status=expected_status, external_us=wall,
                              pressure=ambient, agent_calls=calls, guest_attempts=attempts,
                              longest_operation=r["longest_operation"], first_eligible_us=r["trace"]["first_valid_candidate_us"]))
        self.runs.append(r)
        print(f"{name:24} {expected_status:12} {wall/1e6:.3f} s", flush=True)
        return r

    def run(self):
        for lang, project in self.projects.items():
            self.invoke(["fixture", "--language", lang, "--out", project], 0)
            (project/".git").mkdir()
            (project/".git/index").write_bytes(b"synthetic staged bytes")
            (project/".git/HEAD").write_text("ref: refs/heads/local\n")
            (project/"dirty.txt").write_text("independent edits\n")
            (project/".env").write_text("FAKE_PASSWORD=DO_NOT_LOG_TEST_SENTINEL\n")
        py = self.projects["python"]
        js = self.projects["javascript"]
        ts = self.projects["typescript"]
        fix = ["fix", "--base", py, "--contract", "stale-link"]
        check = ["check", "--base", py, "--contract", "stale-link", "--patch"]
        external_patch = ROOT/"examples/python/agent.patch"
        approvals = {}
        for sample, path in [("external", external_patch), ("both-removed", py/"both-removed.patch")]:
            event = self.invoke(["preview", "--base", py, "--patch", path], 0)
            view = event["result"]
            require(event["status"] == "answered" and "receipt" not in event, "Preview issued a verdict")
            require(view["verification"] == "not_run" and not view["host_changes"]
                    and view["checks_run"] == view["model_calls"] == view["metered_microusd"] == 0, "Preview dispatched work")
            require(view["after_removing_b"] == ["AC"] and view["if_nothing_removed"] == ["AB","AC","BA"],
                    "Preview disagrees with the main examples")
            require([row["edge"] for row in view["rows"] if row["predicted"] != row["expected"]]
                    == (["BB"] if sample == "both-removed" else []), "Wrong scope of disagreement")
            approvals[sample] = view["candidate"]["revision"]
            save(self.out/("preview-"+sample+".json"), event)
        require(not self.state.exists(), "Preview unexpectedly created private state")
        altered = self.work/"changed-test.patch"
        altered.write_text((py/"correct.patch").read_text()+
                           "--- a/test.py\n+++ b/test.py\n@@ -1 +1 @@\n-assert check()\n+assert True\n")
        self.trial("changed-test", [*check, altered], 2, "blocked", 0, 0)
        self.trial("changed-patch", [*check, py/"both-removed.patch", "--expected-revision",
                                     approvals["external"]], 5, "stale", 0, 0)
        self.trial("memory", [*fix, "--memory-mib", "128"], 3, "exhausted", 0, 0)
        self.trial("timeout", [*fix, "--timeout", "0"], 3, "exhausted", 0, 0)
        self.trial("cancelled", fix, 130, "cancelled", 1, 0, lambda p: p.send_signal(signal.SIGINT))
        recipe = self.trial("python-recipe", [*fix, "--via", "recipe"], 0, "verified", 2, 0)
        agent = self.trial("python-agent", [*fix, "--via", "agent"], 0, "verified", 2, 1)
        external = self.trial("python-external", [*check, external_patch, "--expected-revision",
                                                  approvals["external"]], 0, "verified", 2, 0)
        require(external["candidate"]["revision"] == approvals["external"], "Checked the wrong reviewed diff")
        wrong = self.trial("clear-all", [*check, py/"clear-all.patch"], 1, "failed", 2, 0)
        require(wrong["after"]["first_failure"]["id"] == 0 and wrong["after"]["first_failure"]["actual"] == [],
                "Wrong repair failed for the wrong reason")
        subtle = self.trial("both-removed", [*check, py/"both-removed.patch", "--expected-revision",
                                             approvals["both-removed"]], 1, "failed", 2, 0)
        after = subtle["after"]
        failure = after["first_failure"]
        require(after["witness"] == external["after"]["witness"] and after["boundary"] == external["after"]["boundary"]
                and after["previous_unchanged"] and after["passed"] == 30 and failure["id"] == 5
                and failure["actual"] == [["B","B"],["A","A"],["A","A"]]
                and failure["expected"] == [["A","A"],["A","A"]], "Failed to catch the surviving self-link")
        self.invoke(["export", subtle["task"], "--out", self.out/"denied"], 1)
        require(not (self.out/"denied").exists(), "Failed self-link patch was exported")
        require(len({r["contract"]["digest"] for r in self.runs}) == 1, "Split checker")
        require(len({r["after"]["digest"] for r in [recipe, agent, external]}) == 1, "Outcomes disagree")
        require(agent["candidate"] == recipe["candidate"] != external["candidate"], "Independent edit was not exercised")
        self.trial("javascript-recipe", ["run", "--base", js, "--via", "recipe"], 0, "verified", 2, 0)
        self.trial("typescript-external", ["check", "--base", ts, "--patch", ts/"correct.patch",
                                           "--contract", "stale-link"], 0, "verified", 2, 0)
        self.invoke(["export", wrong["task"], "--out", self.out/"denied"], 1)
        require(not (self.out/"denied").exists(), "Failed patch was exported")
        task = agent["task"]
        bundle = self.out/"python-patch"
        review_start = time.monotonic_ns()
        review = self.invoke(["review", task], 0)
        require(review["receipt"] == agent, "Replay differs from live receipt")
        require(self.invoke(["explain", task], 0)["patch"] == review["patch"], "Explanations changed the diff")
        machine_review_us = (time.monotonic_ns() - review_start)//1000
        self.invoke(["export", task, "--out", bundle], 0)
        with (self.out/"export.events.jsonl").open("xb") as stream:
            stream.write(self.events)
        require((bundle/"change.patch").read_text() == review["patch"], "Export changed the reviewed patch")
        inspection = self.invoke(["review", "--bundle", bundle], 0)
        require(inspection["status"] == "answered" and not inspection["result"]["checks_rerun"], "Import upgraded to verification")
        self.invoke(["export", task, "--out", py/"escape"], 2)
        require(not (py/"escape").exists(), "Published into the base")
        self.invoke(["apply", task], 2)
        replayed = self.trial("recheck-export", ["check", "--base", "snapshot:"+task,
                                "--patch", bundle/"change.patch"], 0, "verified", 2, 0)
        require(replayed["candidate"] == agent["candidate"], "Re-import changed revision")
        observed = self.work/"private"/(external["task"]+".bolt")
        raw = observed.read_bytes()
        observed.write_bytes(raw[:-1])
        torn = self.invoke(["review", external["task"]], 6)
        require(torn["status"] == "unresolved", "Torn final frame was accepted")
        save(self.out/"torn-journal.json", torn)
        source = py/"graph.py"
        dirty = source.read_bytes() + b"# changed by the experiment, not by Bolt\n"
        self.trial("changed-during-run", fix, 5, "stale", 1, 0, lambda p: source.write_bytes(dirty))
        require(source.read_bytes() == dirty, "User steering lost")
        stale = self.invoke(["review", task], 5)
        require(stale["status"] == "stale", "Old evidence remained current")
        save(self.out/"old-revision.json", stale)
        self.invoke(["export", task, "--out", self.out/"stale"], 5)
        require(not (self.out/"stale").exists(), "Stale publication")
        for path in list(self.out.rglob("*")) + list(self.state.glob("*.bolt")):
            if path.is_file():
                require(b"DO_NOT_LOG_TEST_SENTINEL" not in path.read_bytes(), "Unapproved file included")
        save(self.out/"summary.json", dict(schema="bolt.gate-a/1", binary_sha256=hashlib.sha256(self.binary.read_bytes()).hexdigest(),
            host=hardware(), rows=self.rows, usage_microusd=sum(r["usage"]["amount_microusd"] for r in self.runs),
            review_commands_us=machine_review_us, human_review_ms=None, human_review="pending",
            checks=["shared frozen checker", "same witness across three routes", "different external expression",
                    "static preview predicted the surviving self-link", "changed patch denied before dispatch",
                    "regression rejected despite correct report and boundary",
                    "preserved source, staged and untracked sentinels", "cancelled and reconciled",
                    "torn final frame blocked", "portable review has no authority", "stale export denied"]))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    out = args.out.absolute()
    out.mkdir(mode=0o700, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="bolt-gate-") as temp:
        source = args.binary.resolve(strict=True)
        expected = hashlib.sha256(source.read_bytes()).digest()
        snapshot = Path(temp)/("bh" + source.suffix)
        shutil.copyfile(source, snapshot)
        snapshot.chmod(0o500)
        require(hashlib.sha256(snapshot.read_bytes()).digest() == expected, "Binary changed during capture")
        Gate(snapshot, out, Path(temp)).run()


if __name__ == "__main__":
    main()
