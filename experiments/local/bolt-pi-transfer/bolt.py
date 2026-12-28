#!/usr/bin/env python3
"""Run the eight original synthetic chats on the Linux alpha.10 executable."""
from pathlib import Path
import secrets
import sys
import tempfile

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import transfer_pins as pins

ARMS = ("default", "guided")
EXE = "486de4243c45810ce29954e9798472a3587e0a36422ce394c6a37d27fae2ff10"
CHECKER = "a1b52fa15dade44bd835ecf903f2982a092df13eb0e0f59ab2605baa1143821d"
HELPERS = "dc7816ef37322adc373fe9327ce5a3d009c4fcf29d97c4ab8922108593ffb17c"


def protocol(arm):
    """Retain the release driver's cold process, PTY, receipt and replay checks."""
    if arm not in ARMS:
        raise ValueError("Unexpected Bolt arm")
    driver = pins.load("bench_release_decodes.py").driver
    opening, project, lab = driver.trial, driver.project, driver.lab
    require = project.require
    require((project.EXE, project.CHECKER, opening.PEER) == (EXE, CHECKER, pins.PEER),
            "Wrong release or peer")
    # The opening study added two projects. Drop those additions and keep
    # local_transfer.py's exact cases, order and grading in both arms.
    project.CASES = {name: project.CASES[name] for name, _ in project.TRIALS}
    project.PEER = pins.PEER
    opening.CPUS, opening.TRIALS = pins.CPUS, project.TRIALS
    driver.ORDER = tuple((name, task, arm) for name, task in project.TRIALS)
    guided = arm == "guided"
    base_config, base_check = driver.config, driver.check
    base_capture, base_audit = driver.capture, driver.audit

    def config(scripted):
        pins.check(project)
        cfg = base_config(scripted)
        require(project.sha(project.wire(cfg["helpers"])) == HELPERS, "Changed terminal controls")
        # The additional after-edit filter in the parent study is never installed.
        cfg.pop("filter")
        return dict(cfg, schema="bolt.alpha10-transfer/1", adapter=pins.digest(HERE),
                    pins=pins.digest(pins.HERE), arm=arm, help_level="guided" if guided else "auto",
                    guide=guided and not scripted, operation_first=guided and not scripted,
                    context=16384, max_tokens=4096, temperature=0, reuse_prefix=False,
                    request_seconds=150, interrupt_eval=False)

    def capture(binary, model, path):
        pins.capture_host()
        base_capture(binary, model, path)

    def audit(path, expected=None):
        try:
            return base_audit(path, expected)
        except (KeyError, TypeError, IndexError):
            raise ValueError("Wrong or incomplete Bolt transcript") from None

    def observe(binary, settings, name, task, scheduled):
        # Separate the two scripted preflights too. The peer needs to know
        # whether the opening observation should already be in the first turn.
        require(scheduled == arm, "Wrong arm")
        project.task_command = opening.raw_command
        if guided:
            project.task_command = lambda state, profile: [*opening.raw_command(state, profile), "--help-level", "guided"]
        start = lab.now()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            key = secrets.token_hex(32)
            env = dict(HOME=tmp, PATH="", TMPDIR=tmp, OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="1",
                       BOLT_LOCAL_SECRET=key)
            form = "scripted" if settings.fixture else arm
            with lab.session(settings, root, env, service=("-B", HERE, arm, "--serve", form)) as (proc, profile, launch):
                row = project.trial(binary, root/"case", proc, profile, key, name, task)
        return dict(arm=arm, peer_launch_us=launch, total_us=lab.now()-start, observation=row)

    def ordinary_check(row, mode):
        scripted = mode == "scripted"
        project.check(row, "scripted" if scripted else "default")
        for action in row["actions"]:
            require(set(action) in ({"initial", "extra"}, {"initial", "extra", "op"}),
                    "Unexpected intervention")
        if scripted:
            ops = ["query-symbol"] + (["change"] if row["task"] == "fix" else []) + ["finish"]
            require([a["op"] for a in row["actions"]] == ops, "Missing default inspection")

    def check(record, step, scripted):
        base_check(record, step, scripted)
        row = record["observation"]
        for local in row["local"]:
            tokens = local["tokens"]
            require(tokens is None or tokens["output"] <= 4096 and tokens["input"] + tokens["output"] <= 16384,
                    "Different generation limit")
        require(row["status"] != "verified", "No verification contract in these tasks")

    def summary(records):
        rows = [r["observation"] for r in records]
        require(len(rows) == len(driver.ORDER) == len({r["id"] for r in rows}), "Missing or repeated task")
        return dict(project.summary(rows), exact_candidates=sum(r["grade"]["exact_patch"] for r in rows),
                    peer_launch_us=sum(r["peer_launch_us"] for r in records),
                    total_us=sum(r["total_us"] for r in records))

    if not guided:
        opening.check = ordinary_check
    driver.config, driver.observe, driver.check, driver.summary = config, observe, check, summary
    driver.capture, driver.audit = capture, audit
    return driver


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ARMS:
        raise SystemExit("Usage: bolt.py {default,guided} (--capture NEW.jsonl | --audit FILE.jsonl) [options]")
    arm = sys.argv.pop(1)
    driver = protocol(arm)
    if sys.argv[1:2] == ["--serve"]:
        pins.capture_host()
        form = sys.argv[2]
        driver.require(form in ("scripted", arm), "Wrong presentation")
        scripted = form == "scripted"
        cfg = driver.config(scripted)
        fixed = ["--threads", "2", "--memory-mib", str(cfg["memory_mib"]), "--batch-tokens", "512"]
        flags = sys.argv[4:]
        driver.require(flags[:len(fixed)] == fixed, "Wrong resource settings")
        runtime = flags[len(fixed):]
        if scripted:
            driver.require(runtime == ["--fixture"], "Wrong fixture options")
        else:
            expected = ["--operation-first"] if cfg["operation_first"] else []
            driver.require(len(runtime) >= 2 and runtime[0] == "--gguf" and runtime[2:] == expected
                           and Path(runtime[1]).is_absolute() and driver.lab.sha(Path(runtime[1])) == pins.MODEL,
                           "Wrong peer options or weights")
        if arm == "guided":
            driver.trial.serve("scripted" if scripted else "choices")
        else:
            driver.project.serve(form)
        return
    driver.main()


if __name__ == "__main__":
    main()
