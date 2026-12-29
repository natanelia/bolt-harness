"""Fresh PTY prompts and live ten-chat PSS on Linux. Isolated, no model requests."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import platform
import random
import select
import struct
import subprocess
import tempfile
import time

import bench_cli as cli
import bench_first_screen as tty
from compare import require

ROOT = Path(__file__).resolve().parents[1]
SRC = Path(__file__).with_name("measure_chats.cpp")
MARKERS = {
    "bolt": ["What should we build?", "Ask Bolt", "? shortcuts"],
    "pi": ["0.0%/0 (auto) unknown", "escape interrupt", "/work"],
    "codex": ["›", "/work", "? for shortcuts"],
    "claude": ["shift+tab to cycle", "/effort"],
    "agy": ["You are currently not signed in", "Select login method:", "Continue with Google"],
}
SEED = 949028


def prepare(paths, node, exe):
    tty.profile(exe.parent)
    config = exe.parent / "config.toml"
    config.write_text('''model="gpt-5"
model_provider="fixture"
[model_providers.fixture]
name="Offline"
base_url="http://127.0.0.1:1/v1"
wire_api="responses"
requires_openai_auth=false
[projects."/work"]
trust_level="trusted"
''')
    theme = exe.parent / "claude.json"
    theme.write_text(json.dumps(dict(theme="dark", hasCompletedOnboarding=True,
                                     projects={"/work": dict(hasTrustDialogAccepted=True)})))
    commands = {}
    for arm, path in paths.items():
        argv = tty.terminal_command(arm, path, node, exe)
        i = argv.index("--")
        if arm == "codex":
            # Independent sessions must not start ten competing daemon services.
            argv.append("--no-daemon")
            argv[i:i] = ["--ro-bind", str(config), "/home/bench/.codex/config.toml"]
        if arm == "claude":
            argv[i:i] = ["--ro-bind", str(theme), "/home/bench/.claude.json",
                         "--setenv", "ANTHROPIC_BASE_URL", "http://127.0.0.1:1",
                         "--setenv", "ANTHROPIC_AUTH_TOKEN", "fixture",
                         "--setenv", "CLAUDE_CODE_NO_FLICKER", "0"]
        commands[arm] = argv
    return commands


class Terminal:
    def __init__(self, cmd):
        self.proc = subprocess.Popen(cmd, cwd="/", env=cli.HOST_ENV, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        self.grid = tty.Screen()
        self.buf = bytearray()
        self.prompt = self.echo = 0

    def send(self, signal):
        require(self.proc.stdin.write(signal) == 3, "Stopped early")

    def step(self, arm):
        chunk = os.read(self.proc.stdout.fileno(), 16384)
        require(chunk, f"{arm} closed before editor check")
        self.buf.extend(chunk)
        while len(self.buf) >= 12:
            elapsed, n = struct.unpack_from("<QI", self.buf)
            require(0 < n <= 4096 and elapsed > 0, "Invalid PTY frame")
            if len(self.buf) < n+12:
                return
            data = bytes(self.buf[12:n+12])
            del self.buf[:n+12]
            for reply in self.grid.feed(data):
                self.send(reply)
            if self.grid.synchronized or self.grid.state or self.grid.decoder.getstate()[0]:
                continue
            text = " ".join(self.grid.text().split())
            if not self.prompt and all(marker in text for marker in MARKERS[arm]):
                self.prompt = elapsed
                if arm != "agy":
                    require("qzx" not in text, "Unexpected marker")
                    self.send(b"T00")
            elif self.prompt and not self.echo and "qzx" in text:
                self.echo = elapsed

    def close(self):
        try:
            self.proc.communicate(b"X00", timeout=6)
        finally:
            if self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait()
        require(self.proc.returncode == 0, "Probe did not exit cleanly")


def pump(group, arm, settle=0):
    streams = {t.proc.stdout: t for t in group}
    deadline = time.monotonic() + (settle or 12)
    while True:
        if not settle and all(t.prompt and (t.echo or arm == "agy") for t in group):
            return
        ready = select.select(list(streams), [], [], max(0, deadline-time.monotonic()))[0]
        if not ready or time.monotonic() >= deadline:
            require(settle, f"{arm} editor timeout: {[(t.prompt, t.echo) for t in group]}")
            return
        for fd in ready:
            streams[fd].step(arm)


def measure(group):
    # Take every snapshot before closing any process. A helper may be transient.
    readings = []
    for t in group:
        missed = []
        for _ in range(3):
            t.send(b"M00")
            require(select.select([t.proc.stderr], [], [], 2)[0], "No PSS response")
            sample = json.loads(t.proc.stderr.readline(2048))["pss"]
            if sample["status"] == "sampled":
                break
            missed.append(sample)
            time.sleep(.1)
        require(sample["status"] == "sampled" and sample["pss_kib"] > 0
                and sample["swap_pss_kib"] == 0, f"Unusable snapshot {sample}")
        if missed:
            sample["incomplete"] = missed
        readings.append(sample)
    return readings


def trial(arm, cmd, cycle, ten):
    with ExitStack() as stack:
        stack.callback(cli.reap)
        group = []

        def launch():
            term = Terminal(cmd)
            stack.callback(term.close)
            group.append(term)

        launch()
        pump(group, arm)
        first = group[0]
        if arm == "agy":
            return dict(arm=arm, cycle=cycle, status="login", login_ns=first.prompt)
        row = dict(arm=arm, cycle=cycle, status="editor", prompt_ns=first.prompt, echo_ns=first.echo)
        if ten:
            pump(group, arm, .5)
            row["one"] = measure(group)[0]
            # Bound CPU contention during startup. Never time these later launches.
            for _ in range(3):
                for _ in range(3):
                    launch()
                pump(group, arm)
            pump(group, arm, .5)
            row["ten"] = measure(group)
            row["echoes_ns"] = [t.echo for t in group]
        return row


def run(args):
    cli.subreaper()
    paths = {arm: getattr(args, arm).resolve(strict=True) for arm in MARKERS}
    with tempfile.TemporaryDirectory() as folder, args.out.open("x") as out:
        exe = Path(folder)/"measure"
        subprocess.run(["/usr/bin/g++", "-O2", "-std=c++23", SRC.resolve(), "-o", exe, "-lutil"],
                       cwd=folder, env=cli.HOST_ENV, check=True)
        commands = prepare(paths, args.node, exe)
        tools, drivers = tty.identities(paths, args.node, exe, pss=True)
        prior = json.loads((ROOT/"evidence/alpha12/cli/terminal.jsonl").read_bytes().splitlines()[0])
        for arm in paths:
            if arm != "bolt":
                require(tools[arm] == prior["binaries"][arm], f"Review new {arm} build")
        require(tools["bolt"]["sha256"] == "266cc30836faa67862528bc1aa5bb704492bde6a92b868040d95b414c3ae3a17",
                "Use the released Linux x86-64 alpha.16 executable")
        drivers.update(reader=cli.digest(SRC), benchmark=cli.digest(Path(__file__)))
        head = dict(schema="bolt.chats/1", binaries=tools, drivers=drivers, seed=SEED,
                    versions={**prior["versions"], "bolt": "5.0.0-alpha.16"}, cycles=args.cycles,
                    machine=platform.machine(), kernel=platform.release(), cpu=next(
                        line.split(":")[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                        if line.startswith("model name")), cpus=sorted(os.sched_getaffinity(0)),
                    cpu_max=Path("/sys/fs/cgroup/cpu.max").read_text().strip(), load=os.getloadavg())
        print(json.dumps(head), file=out, flush=True)
        rng = random.Random(SEED)
        for cycle in range(args.cycles+1):
            arms = list(MARKERS) if not cycle else [a for a in MARKERS if a != "agy"]
            rng.shuffle(arms)
            for arm in arms:
                print(cycle, arm, flush=True)
                try:
                    row = trial(arm, commands[arm], cycle, cycle % 10 == 0)
                except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                    print("failure", str(exc)[:200], flush=True)
                    row = dict(cycle=cycle, arm=arm, status="unavailable", reason=type(exc).__name__)
                    if not cycle:
                        raise
                print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
        require(tty.identities(paths, args.node, exe, pss=True)[0] == tools, "CLI changed during trial")
        print(json.dumps(dict(end_load=os.getloadavg())), file=out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (*MARKERS, "node", "out"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--cycles", type=int, choices=[0, 100], default=100)
    run(parser.parse_args())
