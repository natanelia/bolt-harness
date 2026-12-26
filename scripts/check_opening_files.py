#!/usr/bin/env python3
"""Replay the checkout repair against the test-only ChatGPT peer and two fresh VMs."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading

from check_login import AUTH, LOGIN, MARK, MODEL, RESPONSES, REVOKE, Service, interact
from compare import ROOT, require, scripted_fix, sha, terminal, tree

CHECKOUT = ROOT / "examples/checkout"
PRICE, SHIPPING = "shop/pricing.py", "shop/shipping.py"
FILES = (PRICE, SHIPPING)
CHECK = "tests/test_checkout.py"


class Checkout(Service):
    def response(self, request):
        body = json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode()
        self.sizes.append(len(body))
        return super().response(request)

    def decision(self, context):
        require(context["base"] == "r0" and context["mode"] == "fix", "Unexpected revision")
        views = [item["result"] for item in context["recent"] if item["op"] == "inspect"]
        if self.mode == "serial":
            if len(views) < len(FILES):
                return dict(op="inspect", path=FILES[len(views)], query="", start=1, end=0)
        else:
            require(len(views) == 1, "Missing opening inspection")
            views = views[0]["ranges"]
        require(len(views) == 2, "Missing file")
        for i, (path, view) in enumerate(zip(FILES, views, strict=True)):
            require(view["path"] == path and view["base"] == "r0"
                    and view["editable"] is (i == 0) and view["span"] == f"s{i + 1}"
                    and view["text"].encode() == (CHECKOUT / path).read_bytes()
                    and not view["more"], "Unexpected text or authority")
        if self.mode == "serial":
            self.views = views
        else:
            require(self.views == views, "Different opening spans")
        return json.loads(scripted_fix().splitlines()[-1])


def run(binary, unit, root, broker):
    repo, state = root / "checkout", root / "state"
    for folder in ("home", "empty"):
        (root / folder).mkdir(mode=0o700)
    (root / "temporary-fixture").touch()
    for path in (*FILES, CHECK):
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(CHECKOUT / path, repo / path)
    (repo / "excluded.py").write_text("# secret-fixture\n")
    original = tree(repo)
    reference = json.loads((ROOT / "evidence/release/python-fix.jsonl").read_bytes().splitlines()[-1])["receipt"]
    env = dict(HOME=str(root / "home"), PATH=str(root / "empty"), LC_ALL="C", LANG="C")

    def exercise(mode, args, expected):
        broker.mode, broker.sizes = mode, []
        broker.calls.clear()
        argv = ["bh", "--state", str(state), *args]
        local = dict(env, BOLT_UNIT_PORT=str(broker.server_port), BOLT_UNIT_ARGS=json.dumps(argv))
        rc, events, prompts = interact([unit, "--ignored", "--exact", MARK, "--nocapture"],
                                      local, repo, broker, mode, False, True, False, deadline_seconds=255)
        require(rc == 0 and prompts == int(mode == "login") and not broker.failed
                and broker.calls == expected, f"Incomplete {mode} session or unexpected request")
        require(tree(repo) == original, "Checkout changed")
        return events

    report = dict(schema="bolt.opening-files/1", model="scripted local peer", live_login=False,
                  external_network=False, unit=sha(unit), binary=sha(binary),
                  driver=sha(Path(__file__)), peer=sha(ROOT / "tests/fixtures/chatgpt_server.py"),
                  selected={p: sha(repo / p) for p in (*FILES, CHECK)}, trials={})
    exercise("login", LOGIN, AUTH)
    lines = ",".join(f"{p}:1-{len((repo / p).read_bytes().splitlines())}" for p in FILES)
    common = None
    for mode, focus, steps in (("serial", "", 3), ("exact", lines, 1), ("paths", ",".join(FILES), 1)):
        args = ["fix", "Restrict vouchers to merchandise", "--file", PRICE, "--read", SHIPPING,
                "--test", CHECK, "--max-decisions", "3", "--timeout", "210", "--json", "--model", MODEL]
        if focus:
            args.extend(["--focus", focus])
        events = exercise(mode, args, [RESPONSES] * steps)
        require(sum(e["event"] == "terminal" for e in events) == 1 and events[-1]["event"] == "terminal",
                "Missing terminal event")
        receipt = events[-1]["receipt"]
        sizes = [e["data"]["bytes"] for e in events if e.get("operation") == "decision"]
        usage = receipt["usage"]
        require(receipt["status"] == "verified" and receipt["provider"] == "chatgpt"
                and not receipt["host_changes"] and not receipt["unresolved_effects"]
                and receipt["patch_digest"] == reference["patch_digest"]
                and usage["decisions"] == usage["chatgpt_requests"] == len(sizes) == steps
                and sizes == broker.sizes and usage["guest_attempts"] == usage["checks"] == 2
                and usage["edits"] == 1 and usage["api_key_calls"] == usage["codex_invocations"] == 0,
                "Unexpected delivery or usage")
        grade = {k: receipt[k] for k in ("checker", "base", "candidate", "patch_digest", "contract", "before", "after")}
        for phase, revision in (("before", "base"), ("after", "candidate")):
            check = grade[phase]
            require(check["revision"] == grade[revision] and check["contract"] == grade["contract"]
                    and check["observed_digest"] == reference[phase]["observed_digest"]
                    and check["passed"] == check["total"] == reference[phase]["total"]
                    and not check["skips"] and not check["failures"], "Different external observations")
        common = common or grade
        require(grade == common, "Different grade or candidate")
        review = subprocess.run([binary, "--state", state, "--json", "review", receipt["task"]],
                                cwd=repo, env=env, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                check=True, timeout=30)
        require(terminal(review.stdout, receipt["task"])[-1]["receipt"] == receipt, "Replay drift")
        report["trials"][mode] = dict(requests=steps, body_bytes=sizes, total_bytes=sum(sizes),
                                     guest_attempts=usage["guest_attempts"], reviewed_offline=True)
        print(mode, steps, "requests", sum(sizes), "bytes", flush=True)
    exercise("logout", ["logout", "--json"], [REVOKE])
    report["delivery"] = common
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("binary", "unit", "out"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    require(not args.out.exists(), "Use a new report destination")
    with Checkout() as broker, tempfile.TemporaryDirectory(prefix="bolt-login-test-") as folder:
        root = Path(folder)
        thread = threading.Thread(target=broker.serve_forever, daemon=True)
        thread.start()
        try:
            result = run(args.binary.resolve(strict=True), args.unit.resolve(strict=True), root, broker)
        except BaseException:
            # Preserve any outstanding launcher receipt without repeating an operation.
            if (root / "state").exists():
                hold = Path(tempfile.mkdtemp(prefix="bh-interrupted-", dir=root.parent))
                (root / "state").rename(hold / "state")
                print("Reconcile any pending operation in", hold / "state")
            raise
        finally:
            broker.shutdown()
            thread.join()
    with args.out.open("x") as output:
        print(json.dumps(result, indent=2, sort_keys=True), file=output)


if __name__ == "__main__":
    main()
