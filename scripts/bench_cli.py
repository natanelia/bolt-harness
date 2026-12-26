#!/usr/bin/env python3
"""Compare Linux x86-64 CLI --version and --help from fork to exit.

Each sample uses an empty temporary home, project and cache inside a fresh
network-isolated bubblewrap sandbox. The wait4 launcher runs INSIDE it. These
commands include argument handling, output and shutdown. They do not measure a
model turn, a ready terminal, file search, or any authenticated operation.
"""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import re
import selectors
import stat
import subprocess
import tempfile
import time

from compare import distribution, environment, require

ARMS = ("bolt", "codex", "agy", "claude", "pi")
FLAGS = ("--version", "--help")
SEED = 806475
SCHEMA = "bolt.cli/1"
SCOPE = "fresh bwrap --unshare-all, temporary home/project/cache, wait4 inside"
LIMIT = 128 * 1024
SOURCE = Path(__file__).with_name("measure_child.cpp")
BWRAP = Path("/usr/bin/bwrap")
HOST_ENV = {"PATH": "/usr/bin:/bin"}
PI = Path("node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js")
LIBRARIES = ("/lib64/ld-linux-x86-64.so.2", *(
    "/lib/x86_64-linux-gnu/" + name for name in (
        "libc.so.6", "libpthread.so.0", "libdl.so.2", "libm.so.6", "librt.so.1",
        "libresolv.so.2", "libstdc++.so.6", "libgcc_s.so.1")))
COUNTERS = ("wall_ns", "cpu_us", "maxrss_kib", "minor_faults", "voluntary_switches", "forced_switches")


def tool_env(arm, tty):
    values = dict(PATH="/app:/usr/bin:/bin", HOME="/home/bench", LANG="C.UTF-8",
                  TERM="xterm-256color" if tty else "dumb")
    if not tty:
        values["NO_COLOR"] = "1"
    if arm == "claude":
        values.update(CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", DISABLE_TELEMETRY="1",
                      DISABLE_AUTOUPDATER="1", DISABLE_ERROR_REPORTING="1")
    if arm == "pi":
        values.update(PI_OFFLINE="1", PI_SKIP_VERSION_CHECK="1")
    return values


def pi_root(entry):
    require(entry.parts[-len(PI.parts):] == PI.parts, "Use the staged Pi npm bundle entrypoint")
    root = entry.parents[len(PI.parts) - 1]
    require(root != root.parent, "Invalid Pi distribution root")
    return root


def sandbox(arm, path, args=(), *, node=None, launcher=None, tty=False):
    """Build argv for one isolated process. Only Pi's JS bundle needs a Node binary."""
    require(arm in ARMS and (node is None or arm == "pi"), "Unknown tool or unexpected Node runtime")
    path = Path(path).resolve(strict=True)
    require(path.is_file(), "Missing executable")
    cmd = [str(BWRAP), "--unshare-all", "--die-with-parent", "--cap-drop", "ALL", "--clearenv"]
    if not tty:
        cmd.append("--new-session")
    for lib in LIBRARIES:
        cmd.extend(["--ro-bind", lib, lib])
    cmd.extend(["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/home",
                "--dir", "/home/bench", "--tmpfs", "/work", "--chdir", "/work"])
    for key, value in tool_env(arm, tty).items():
        cmd.extend(["--setenv", key, value])
    run = []
    if launcher is not None:
        cmd.extend(["--ro-bind", str(Path(launcher).resolve(strict=True)), "/measure"])
        run.append("/measure")
    if node is not None:
        node = Path(node).resolve(strict=True)
        require(node.is_file(), "Missing Node runtime")
        cmd.extend(["--ro-bind", str(node), "/app/node", "--ro-bind",
                    str(pi_root(path)/"node_modules"), "/pi/node_modules"])
        run.extend(["/app/node", "/pi/" + PI.as_posix()])
    else:
        name = "/app/" + ("bh" if arm == "bolt" else arm)
        cmd.extend(["--ro-bind", str(path), name])
        run.append(name)
    return [*cmd, "--", *run, *args]


def subreaper():
    """Keep short-lived bubblewrap setup helpers with this dedicated benchmark process."""
    require(ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0, "Linux child subreaper unavailable")


def reap():
    """Call only after the last direct child exits, outside its measured interval."""
    until = time.monotonic() + 2
    while True:
        try:
            child, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return
        if not child:
            require(time.monotonic() < until, "A sandbox helper failed to exit")
            time.sleep(0.002)


def isolated(command):
    try:
        return capture(command)
    finally:
        reap()


def capture(command, timeout=25):
    """Drain both pipes under fixed byte and time limits, even on command errors."""
    out, err = bytearray(), bytearray()
    deadline = time.monotonic() + timeout
    with subprocess.Popen(command, cwd="/", env=HOST_ENV, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc, \
            selectors.DefaultSelector() as streams:
        try:
            streams.register(proc.stdout, selectors.EVENT_READ, out)
            streams.register(proc.stderr, selectors.EVENT_READ, err)
            while streams.get_map():
                ready = streams.select(max(0, deadline - time.monotonic()))
                require(ready and time.monotonic() <= deadline, "Command timeout")
                for key, _ in ready:
                    chunk = os.read(key.fd, 16384)
                    if not chunk:
                        streams.unregister(key.fd)
                        continue
                    require(len(key.data) + len(chunk) <= LIMIT, "Output limit exceeded")
                    key.data.extend(chunk)
            code = proc.wait(timeout=max(0, deadline - time.monotonic()))
        finally:
            if proc.poll() is None:
                proc.kill()
    return code, bytes(out), bytes(err)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pinned(path):
    return dict(bytes=path.stat().st_size, sha256=digest(path))


def modules(entry):
    """Include Pi's runtime JS and full dependency tree, without following external links."""
    root = pi_root(entry)/"node_modules"
    tree = hashlib.sha256()
    count = size = 0
    for path in sorted(root.rglob("*")):
        st = path.lstat()
        name = path.relative_to(root).as_posix()
        if stat.S_ISLNK(st.st_mode):
            require(path.resolve(strict=True).is_relative_to(root), "External Pi dependency")
            content = os.readlink(path)
        elif stat.S_ISREG(st.st_mode):
            content = digest(path)
            size += st.st_size
        elif stat.S_ISDIR(st.st_mode):
            content = ""
        else:
            raise ValueError("Unsupported Pi package entry")
        tree.update(encode([name, st.st_mode, content]))
        count += 1
    return dict(entries=count, bytes=size, sha256=tree.hexdigest())


def identities(paths, node, launcher):
    tools = {name: pinned(path) for name, path in paths.items()}
    if node is not None:
        tools["pi"].update(node=pinned(node), modules=modules(paths["pi"]))
    drivers = dict(script=digest(Path(__file__)), wait4=digest(SOURCE), launcher=digest(launcher),
                   bwrap=digest(BWRAP), libraries={lib: digest(Path(lib)) for lib in LIBRARIES})
    return tools, drivers


def order(cycles):
    """Randomized balanced Latin squares. Every ten measured rounds balance positions and predecessors."""
    rng = random.Random(SEED)
    cases = [(arm, flag) for arm in ARMS for flag in FLAGS]
    n = len(cases)
    yield 0, rng.sample(cases, n)
    # The alternating offsets visit all n positions, with every nonzero
    # difference once. A random relabeling preserves both properties.
    offsets = [(i+1)//2 if i % 2 else -(i//2) for i in range(n)]
    for base in range(0, cycles, n):
        rng.shuffle(cases)
        for i, shift in enumerate(rng.sample(range(n), n), 1):
            if base + i <= cycles:
                yield base+i, [cases[(offset+shift) % n] for offset in offsets]


SEMVER = r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][a-zA-Z0-9.-]+)?"
VERSION = dict(bolt="bh "+SEMVER, codex="codex-cli "+SEMVER, agy=SEMVER,
               claude=SEMVER+r" \(Claude Code\)", pi=SEMVER)
HELP = {
    "bolt": ("Usage: bh", "Commands:", "chat", "fix", "bh export", "--version"),
    "codex": ("Codex CLI", "Usage: codex", "Commands:", "exec", "--version"),
    "agy": ("Usage of agy:", "--print", "Available subcommands:", "acp", "Show account quota usage"),
    "claude": ("Usage: claude", "Claude Code", "--print", "--version", "Commands:"),
    "pi": ("pi - AI coding assistant", "Usage:", "pi [options]", "Commands:", "pi install", "ls "),
}


def stream_for(arm, flag):
    return "stderr" if (arm, flag) == ("agy", "--help") else "stdout"


def response(arm, flag, out, err):
    where = stream_for(arm, flag)
    data, other = (out, err) if where == "stdout" else (err, out)
    require(data and not other and len(data) <= LIMIT, f"Wrong {where} or unexpected diagnostics")
    text = data.decode("utf-8").replace("\r\n", "\n").removesuffix("\n")
    require("\x00" not in text and "\x1b" not in text, "Unexpected controls")
    if flag == "--version":
        require(re.fullmatch(VERSION[arm], text), "Unexpected CLI version line")
    else:
        require(len(data) >= 1024 and all(marker in text for marker in HELP[arm])
                and (arm != "agy" or text.startswith("Usage of agy:\n")),
                "Incomplete or incorrect help text")
    # Only the short version text is retained. Freeze exact help bytes too.
    return dict(stream=where, output_bytes=len(data), output_sha256=hashlib.sha256(data).hexdigest()), text


def accounting(stats):
    require(set(stats) == set(COUNTERS)
            and all(type(stats[k]) is int and stats[k] >= 0 for k in COUNTERS)
            and min(stats[k] for k in COUNTERS[:3]) > 0, "Invalid wait4 counters")


def measured(code, out, err, arm, flag):
    require(code == 0 and err.endswith(b"\n"), f"{arm} {flag} failed or lost accounting (exit {code})")
    prefix, newline, last = err[:-1].rpartition(b"\n")
    stats = json.loads(last)
    accounting(stats)
    proof, text = response(arm, flag, out, prefix+newline)
    return dict(exit=code, **proof, **stats), text if flag == "--version" else None


def summary(groups):
    return {flag: {arm: {k: distribution(row[k] for row in rows) for k in COUNTERS}
                   for arm, rows in by_arm.items()} for flag, by_arm in groups.items()}


def buckets():
    return {flag: {arm: [] for arm in ARMS} for flag in FLAGS}


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)+"\n").encode("ascii")


def valid_cycles(value):
    return type(value) is int and (1 <= value <= 4 or (10 <= value <= 500 and value % 10 == 0))


def host():
    cpu = next(row.split(":", 1)[1].strip() for row in Path("/proc/cpuinfo").read_text().splitlines()
               if row.startswith("model name"))
    quota = Path("/sys/fs/cgroup/cpu.max")
    return dict(os=platform.system(), kernel=platform.release(), machine=platform.machine(), cpu=cpu,
                affinity=sorted(os.sched_getaffinity(0)), quota=quota.read_text().strip() if quota.exists() else None,
                python=platform.python_version())


def benchmark(paths, node, cycles, launcher, stream):
    tools, drivers = identities(paths, node, launcher)
    if node is not None:
        argv = sandbox("pi", paths["pi"], node=node)
        code, out, err = isolated([*argv[:argv.index("--")+1], "/app/node", "--version"])
        runtime = out.decode().strip()
        require(code == 0 and not err and re.fullmatch("v"+SEMVER, runtime), "Invalid Node version")
        tools["pi"]["node"]["version"] = runtime
    head = dict(schema=SCHEMA, arms=ARMS, flags=FLAGS, cycles=cycles, warmups=1,
                seed=SEED, binaries=tools, drivers=drivers, host=host(), start=environment(),
                environment={a: tool_env(a, False) for a in ARMS},
                scope=SCOPE)
    series = hashlib.sha256()

    def save(value):
        raw = encode(value)
        require(stream.write(raw) == len(raw), "Short write")
        series.update(raw)
        stream.flush()

    groups = buckets()
    frozen = {}
    for cycle, cases in order(cycles):
        rows = []
        for position, (arm, flag) in enumerate(cases):
            argv = sandbox(arm, paths[arm], [flag], node=node if arm == "pi" else None, launcher=launcher)
            sample, version = measured(*isolated(argv), arm, flag)
            signature = sample["output_sha256"]
            if cycle == 0:
                frozen[arm, flag] = signature
                if version is not None:
                    tools[arm]["version"] = version
            else:
                require(frozen[arm, flag] == signature, f"Output changed during {arm} {flag}")
            rows.append(dict(cycle=cycle, position=position, arm=arm, flag=flag, **sample))
        if cycle == 0:
            save(head)
        for row in rows:
            if cycle:
                groups[row["flag"]][row["arm"]].append(row)
            save(row)
        if cycle and cycle % 10 == 0:
            print(f"Validated {cycle}/{cycles} rounds per flag", flush=True)
    recheck, driver_check = identities(paths, node, launcher)
    for arm in ARMS:
        recheck[arm]["version"] = tools[arm]["version"]
    if node is not None:
        recheck["pi"]["node"]["version"] = tools["pi"]["node"]["version"]
    require((tools, drivers) == (recheck, driver_check), "CLI or measurement inputs changed")
    save(dict(end=environment(), summary=summary(groups), records_sha256=series.hexdigest()))


def audit(path):
    """Replay the recorded order and outputs and rebuild summaries without running any CLI."""
    try:
        return _audit(path)
    except (KeyError, TypeError, AttributeError, OverflowError, RecursionError) as exc:
        raise ValueError("Malformed or missing benchmark evidence") from exc


def _audit(path):
    series = hashlib.sha256()

    def take(f, include=True):
        raw = f.readline(LIMIT + 1)
        require(len(raw) <= LIMIT and raw.endswith(b"\n"), "Truncated or oversized measurement")
        value = json.loads(raw)
        require(isinstance(value, dict) and encode(value) == raw, "Invalid record")
        if include:
            series.update(raw)
        return value

    def identifier(text):
        return isinstance(text, str) and bool(re.fullmatch(r"[0-9a-f]{64}", text))

    def artifact(item):
        return identifier(item["sha256"]) and type(item["bytes"]) is int and item["bytes"] > 0

    groups = buckets()
    with path.open("rb") as f:
        head = take(f)
        cycles, tools, drivers = head["cycles"], head["binaries"], head["drivers"]
        require(head["schema"] == SCHEMA and valid_cycles(cycles)
                and head["arms"] == list(ARMS) and head["flags"] == list(FLAGS)
                and head["warmups"] == 1 and head["seed"] == SEED and set(tools) == set(ARMS)
                and head["environment"] == {a: tool_env(a, False) for a in ARMS}
                and head["host"]["machine"] == "x86_64" and head["host"]["os"] == "Linux"
                and head["scope"] == SCOPE,
                "Unexpected benchmark configuration")
        require(all(identifier(drivers[k]) for k in ("launcher", "wait4", "script", "bwrap"))
                and set(drivers["libraries"]) == set(LIBRARIES)
                and all(map(identifier, drivers["libraries"].values())), "Missing driver identity")
        for arm, tool in tools.items():
            expected = {"bytes", "sha256", "version"}
            if arm == "pi" and "node" in tool:
                expected.update(("node", "modules"))
                require(artifact(tool["node"]) and re.fullmatch("v"+SEMVER, tool["node"]["version"])
                        and artifact(tool["modules"]) and tool["modules"]["entries"] > 0,
                        "Missing Pi dependency or runtime identity")
            require(set(tool) == expected and artifact(tool) and re.fullmatch(VERSION[arm], tool["version"]),
                    "Wrong CLI identity")
        frozen = {}
        for cycle, cases in order(cycles):
            for position, (arm, flag) in enumerate(cases):
                row = take(f)
                require(type(row["cycle"]) is int and type(row["position"]) is int
                        and (cycle, position, arm, flag) == (row["cycle"], row["position"], row["arm"], row["flag"])
                        and type(row["exit"]) is int and row["exit"] == 0, "Missing, failed or reordered command")
                require(row["stream"] == stream_for(arm, flag) and identifier(row["output_sha256"])
                        and type(row["output_bytes"]) is int and 0 < row["output_bytes"] <= LIMIT,
                        "Invalid CLI output")
                proof = row["output_bytes"], row["output_sha256"]
                if flag == "--version":
                    version = tools[arm]["version"].encode()
                    require(any(proof == (len(version+end), hashlib.sha256(version+end).hexdigest())
                                for end in (b"\n", b"\r\n", b"")), "Version output differs from binary record")
                else:
                    require(row["output_bytes"] >= 1024, "Incomplete help output")
                accounting({k: row[k] for k in COUNTERS if k in row})
                if cycle:
                    require(proof == frozen[arm, flag], "Command output drift")
                    groups[flag][arm].append(row)
                else:
                    frozen[arm, flag] = proof
        last = take(f, False)
        rebuilt = summary(groups)
        require(last["records_sha256"] == series.hexdigest() and last["summary"] == rebuilt
                and last["end"]["time_ns"] > head["start"]["time_ns"] and not f.read(1),
                "Record digest, summary, timestamp or trailer mismatch")
        return head, rebuilt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, help="Recompute a saved JSONL result without launching tools.")
    for arm in ARMS:
        default = "Absolute path to trusted standalone CLI."
        parser.add_argument("--"+arm, type=Path, help=default if arm != "pi" else
                            "Standalone executable or staged "+PI.as_posix()+" with --node.")
    parser.add_argument("--node", type=Path, help="Node executable for the isolated Pi npm distribution.")
    parser.add_argument("--cycles", "--rounds", type=int,
                        help="Rounds per flag and CLI, excluding one warm-up. Default 100. "
                             "Multiples of ten to 500 or 1–4 for smoke.")
    parser.add_argument("--out", type=Path, help="Fresh JSONL output path.")
    args = parser.parse_args()
    paths = {arm: getattr(args, arm) for arm in ARMS}
    if args.audit:
        if args.out or args.node or args.cycles is not None or any(paths.values()):
            parser.error("Use --audit FILE alone")
        path = args.audit
    else:
        if args.cycles is None:
            args.cycles = 100
        if not (args.out and all(paths.values()) and valid_cycles(args.cycles)):
            parser.error("Supply all five CLIs, valid --cycles and --out FILE")
        require(platform.system() == "Linux" and platform.machine() == "x86_64",
                "This benchmark targets Linux x86-64")
        paths = {arm: p.resolve(strict=True) for arm, p in paths.items()}
        node = args.node.resolve(strict=True) if args.node else None
        path = args.out
        with tempfile.TemporaryDirectory(prefix="bolt-cli-") as tmp, path.open("xb") as output:
            launcher = Path(tmp)/"measure"
            subprocess.run(["/usr/bin/g++", "-std=c++23", "-O2", SOURCE, "-o", launcher],
                           check=True, timeout=60, cwd=tmp, env=HOST_ENV)
            subreaper()
            benchmark(paths, node, args.cycles, launcher, output)
    head, stats = audit(path)
    print(head["cycles"], "rounds per flag and CLI, excluding one warm-up")
    for flag, arms in stats.items():
        for arm, values in arms.items():
            ns = values["wall_ns"]
            print(f'{arm:6} {flag:9} p50 / p95 {ns["p50"]/1e6:8.3f} / {ns["p95"]/1e6:8.3f} ms'
                  f'    peak RSS p50 {values["maxrss_kib"]["p50"]:,} KiB')


if __name__ == "__main__":
    main()
