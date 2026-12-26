#!/usr/bin/env python3
"""Time one local source.definition lookup in the alpha.8 Linux x86-64 release.

Run with BH --out FILE or --audit FILE. One warm-up pair precedes 100 measured
pairs. Each launch includes process creation, source sealing, tool execution,
JSON collection and exit. Validation and fixture preparation are outside timing.
Both arms receive the same extension. The wrapper also requires Code Mode.
No model, shell program, repository code or credentials are involved.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import stat
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve()
ROOT = HERE.parents[1]
VERSION = "bh 5.0.0-alpha.8"
BINARY = "ebd4969983dbe97f950e5fa88b96e35671a4c417b6f7290eb1f7d41b236260f8"
PATH = "shop/pricing.py"
SOURCE = "examples/checkout/" + PATH
PACK = "examples/addons/source.json"
INPUTS = {SOURCE: "8792d7c4daba0776eba7982ddcae38134e1e2bfe440dab85558a3c39c8f24ca3",
          PACK: "eb2bff69ca12b7b322b856a5b79fbb452b21818fe56eacddc57bcea865c3a82b"}
TOOL = "source.definition"
COMMON = ["--bare", "--no-history", "--json", "--state", "state", "code", "--base", "project",
          "--read", PATH, "--extension", "source.json", "--input", '{"query":"def invoice_total"}']
ARGV = {"direct": [*COMMON, "--call", TOOL],
        "wrapper": [*COMMON, "--program", 'return await tools.extension({name:"source.definition",input:input});']}
SEED = "bolt.direct-call/1 order 19"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest(domain, *chunks):
    h = hashlib.sha256()
    for chunk in (domain.encode(), *chunks):
        h.update(len(chunk).to_bytes(8, "little"))
        h.update(chunk)
    return h.hexdigest()


def encode(value, *, sort=True):
    return json.dumps(value, separators=(",", ":"), sort_keys=sort, allow_nan=False).encode()


def schedule(pairs):
    """Shuffle a balanced order reproducibly without depending on Python's PRNG."""
    require(type(pairs) is int and 2 <= pairs <= 100 and pairs % 2 == 0, "Use an even pair count from 2 to 100")
    ranked = sorted(range(1, pairs + 1), key=lambda i: sha(f"{SEED}/{i}".encode()))
    first = set(ranked[:pairs // 2])
    for i in range(pairs + 1):
        for arm in ARGV if i in first else reversed(ARGV):
            yield i, arm


def fixtures():
    data = {path: (ROOT / path).read_bytes() for path in INPUTS}
    require({path: sha(body) for path, body in data.items()} == INPUTS, "Fixture bytes changed")
    return data


def expected(data):
    """Derive both exact typed JSON events from the selected files alone."""
    source, pack = data[SOURCE], data[PACK]
    lines = source.decode().splitlines(keepends=True)
    require(source.count(b"def invoice_total") == 1 and lines[3].startswith("def invoice_total("),
            "Expected one definition on line four")
    content = digest("bolt.file/1", source)
    rev = digest("bolt.working/1", PATH.encode(), b"file", (0o600).to_bytes(4, "big"), content.encode())
    node = dict(present=True, path=PATH, bytes=len(source), mode=0o600, content=content, revision=rev)
    revision = digest("bolt.project/1", encode([[node, False]], sort=False))
    line = dict(path=PATH, start=4, end=4, more=True, span="s1", base="r0",
                editable=False, new_file=False, text=lines[3])
    binding = dict(name="source", bytes=len(pack), id=digest("bolt.extension/1", pack))
    events = {}
    for arm in ARGV:
        addons = dict(skills=[], extensions=[binding])
        result = dict(advisory=True, value=line, revision=revision, addons=addons)
        if arm == "direct":
            result.update(name=TOOL, tool="extension", calls=2)
        else:
            result.update(tool="code", calls=3)
            addons["code_mode"] = True
        events[arm] = dict(schema="bolt.event/1", seq=1, event="terminal", status="answered", exit=0, result=result)
    return events


def plan(data, pairs):
    return dict(schema="bolt.direct-call/1", binary=dict(sha256=BINARY, version=VERSION),
                script=sha(HERE.read_bytes()), inputs=INPUTS, argv=ARGV, mode=0o600,
                pairs=pairs, warmup_pairs=1, seed=SEED, events=expected(data))


def observation(raw, want):
    # Require even serialization and framing to match. This excludes duplicate
    # keys, extra events, stale source identities and boolean/integer aliases.
    require(raw == encode(want) + b"\n", "Unexpected terminal JSON or source line")
    return sha(raw)


def distribution(values):
    values = sorted(values)
    n = len(values)
    return dict(n=n, p50=values[(n * 50 - 1) // 100], p95=values[(n * 95 - 1) // 100])


def summary(samples):
    times = {a: [s["wall_ns"] for s in samples if s["arm"] == a and s["pair"]] for a in ARGV}
    deltas = [w - d for d, w in zip(times["direct"], times["wrapper"], strict=True)]
    return dict(wall_ns={a: distribution(t) for a, t in times.items()},
                paired_wrapper_minus_direct_ns=distribution(deltas),
                direct_faster=sum(t > 0 for t in deltas))


def snapshot(root):
    """Detect state, new entries, text changes, unsupported files or replaced inputs."""
    result = {}
    for path in root.rglob("*"):
        s = path.lstat()
        require(stat.S_ISDIR(s.st_mode) or stat.S_ISREG(s.st_mode), "Unexpected fixture entry")
        result[path.relative_to(root)] = (s.st_mode, s.st_ino, s.st_mtime_ns, s.st_ctime_ns,
                                          path.read_bytes() if stat.S_ISREG(s.st_mode) else None)
    return result


def measure(binary, root, pairs):
    require("BOLT_MANAGED_POLICY" not in os.environ, "Use an isolated fixture with no managed policy")
    require(platform.system() == "Linux" and platform.machine() == "x86_64", "Use a Linux x86-64 host")
    require(sha(binary.read_bytes()) == BINARY, "Expected the measured alpha.8 executable")
    order = list(schedule(pairs))
    data = fixtures()
    spec = plan(data, pairs)
    for name, key in (("project/" + PATH, SOURCE), ("source.json", PACK)):
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data[key])
        target.chmod(0o600)
    initial = snapshot(root)
    env = dict(HOME=str(root), TMPDIR=str(root), PATH="", LANG="C", TERM="dumb", NO_COLOR="1")

    def invoke(args):
        cmd = [binary, *args]
        begin = time.monotonic_ns()
        p = subprocess.run(cmd, cwd=root, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
        elapsed = time.monotonic_ns() - begin
        require(p.returncode == 0 and not p.stderr, "Launch failed or emitted diagnostics")
        require(snapshot(root) == initial, "Fixture changed or unexpected state created")
        return p.stdout, elapsed

    require(invoke(["--version"])[0] == (VERSION + "\n").encode(), "Wrong executable version")
    host = dict(system=platform.system(), machine=platform.machine(), kernel=platform.release(),
                python=platform.python_version(), cpus=len(os.sched_getaffinity(0)), load=list(os.getloadavg()))
    samples = []
    for pair, arm in order:
        raw, wall = invoke(ARGV[arm])
        observed = observation(raw, spec["events"][arm])
        samples.append(dict(pair=pair, arm=arm, wall_ns=wall, stdout_sha256=observed))
    require(sha(binary.read_bytes()) == BINARY, "Binary changed during capture")
    body = dict(plan=spec, host=host, samples=samples, summary=summary(samples))
    return dict(**body, digest=sha(encode(body)))


def validate(record, pairs=100):
    require(set(record) == {"plan", "host", "samples", "summary", "digest"}, "Unexpected report fields")
    body = {k: v for k, v in record.items() if k != "digest"}
    require(sha(encode(body)) == record["digest"], "Report checksum mismatch")
    spec = plan(fixtures(), pairs)
    require(encode(record["plan"]) == encode(spec), "Driver, executable, fixture or invocation changed")
    host = record["host"]
    require(set(host) == {"system", "machine", "kernel", "python", "cpus", "load"}
            and host["system"] == "Linux" and host["machine"] == "x86_64"
            and all(type(host[k]) is str and host[k] for k in ("kernel", "python"))
            and type(host["cpus"]) is int and host["cpus"] > 0
            and len(host["load"]) == 3 and all(type(v) is float and v >= 0 for v in host["load"]),
            "Invalid host observations")
    samples = record["samples"]
    for row, (i, arm) in zip(samples, schedule(pairs), strict=True):
        wall = row["wall_ns"]
        want = dict(pair=i, arm=arm, wall_ns=wall, stdout_sha256=sha(encode(spec["events"][arm]) + b"\n"))
        require(type(wall) is int and wall > 0 and encode(row) == encode(want), "Bad trial or order")
    result = summary(samples)
    require(encode(record["summary"]) == encode(result), "Mismatched summary")
    return result


def audit(path, pairs=100):
    with path.open("rb") as stream:
        raw = stream.read(131073)
    require(len(raw) <= 131072, "Oversized report")
    data = json.loads(raw)
    require(raw == encode(data) + b"\n", "Expected a single canonical JSON report")
    return validate(data, pairs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?")
    parser.add_argument("--pairs", "--cycles", type=int, default=100, help="Even count. Use 100 for published evidence")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--audit", type=Path)
    args = parser.parse_args()
    try:
        if args.out:
            if not args.binary or args.out.exists():
                parser.error("Supply a trusted release executable and a new output path")
            with tempfile.TemporaryDirectory(prefix="bolt-direct-call-") as tmp:
                report = measure(args.binary.resolve(strict=True), Path(tmp).resolve(), args.pairs)
            validate(report, args.pairs)
            with args.out.open("xb") as stream:
                stream.write(encode(report) + b"\n")
        elif args.binary:
            parser.error("Offline audit only takes a report and pair count")
        print(json.dumps(audit(args.audit or args.out, args.pairs), indent=2))
    except (OSError, TypeError, KeyError, ValueError, RecursionError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
