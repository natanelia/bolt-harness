#!/usr/bin/env python3
"""Pinned offline CLI lab for Bolt alpha.10 through alpha.12. Reuse the recorded launchers and their independent oracles."""
import argparse
from contextlib import contextmanager, redirect_stdout
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sys
import stat

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parent))
import archived10
import archived11
import bench_cli as cli
import bench_first_screen as tty
import bench_read_task as read
import bench_edit_task as edit
from compare import require
import compare_recorded as historical
from compare_phases import elapsed, summarize

SCHEMA = "bolt.offline-cli/1"
VERSION = "bh 5.0.0-alpha.10"
ALPHA11 = {"sha256": "4b37dfe0025b18390e16cf92760b9e16502f52df1f2b61ee340c7e80d0e2e4fe", "bytes": 8829376}
ALPHA12 = {"sha256": "e56e8fb49107254e050e156acaf050557b72605fad692c7d255b8e1ef2ecf0f4", "bytes": 8883392}
ARCHIVE = HERE.parents[1] / "evidence/alpha9/cli"
# Only read pinned identity headers. Historic samples never enter a new result.
HEADERS = {
    "commands": "31bd31b678022acc51553e4d6e970d8ac45a2122a9ec7fa0060f36bd452ac107",
    "terminal": "077e061bf7f33e406b93b093df0119bfa7dba6877462b6350e00c17b419dcacd",
    "pss": "d2d5fab96c4d6daa2951ed89428065aed25db0ae4e6f665cf5d927c4c738c6cc",
    "read-task": "ca1074244af7a50323ea24324ba3edd20be18f875fbd990dd7231e9890cf70e9",
    "edit-task": "cd063b21251d31e5fdc5e6755a41424dbc215410284a54d260c0dc17b6f3b278",
}
PI_LOCK = "51cef62c150e087850f3745a285c036f4628c4deca88f51e061825c400a1f6dd"
PI_TREE = dict(entries=17784, bytes=125199813,
               sha256="fdded3dc5b8f94f2c3ffc659a2f126579ad0b399a947bc9212b47e697dc37fee")
CODEX = Path("/opt/codex")
DRIVERS = {"commands": cli, "terminal": tty, "pss": tty, "read-task": read, "edit-task": edit}
EDITOR = dict(kind="editor", intro=["Bolt", "New chat", "What should we build?"],
              gate=["Ask Bolt to build, fix, or explain", "/ Commands", "Ctrl+J New line", "Enter ↵"])


@contextmanager
def controls():
    # Scope the changed composer text to this version only, including during replay.
    old = tty.MARKERS
    tty.MARKERS = dict(old, bolt=deepcopy(EDITOR))
    try:
        yield
    finally:
        tty.MARKERS = old


def locations(bolt, stage, codex=CODEX):
    paths = dict(bolt=bolt, codex=codex/"bin/codex", agy=stage/"agy", claude=stage/"claude",
                 pi=stage/"pi"/cli.PI)
    node = codex/"runtimes/codex-primary-runtime/dependencies/node/bin/node"
    return {key: path.resolve(strict=True) for key, path in paths.items()}, node.resolve(strict=True)


class Progress:
    """Keep provisional arm timings out of the report before all files pass replay."""

    def write(self, data):
        if data.startswith(("Completed ", "Validated ", "Warm-up complete")):
            print(data, file=sys.stderr, flush=True)
        return len(data)

    def flush(self):
        pass


def conduct(name, paths, node, rounds, target):
    module = DRIVERS[name]
    argv = [module.__file__, "--out", str(target), "--cycles", str(rounds), "--node", str(node)]
    for arm in (read.ARMS if module in (read, edit) else cli.ARMS):
        argv.extend(["--" + arm, str(paths[arm])])
    if name == "pss":
        argv.append("--pss")
    old = sys.argv
    sys.argv = argv
    try:
        with controls(), redirect_stdout(Progress()):
            module.main()
    finally:
        sys.argv = old


def filename(name):
    return name + ".jsonl"


def header(name):
    with (ARCHIVE / filename(name)).open("rb") as source:
        raw = source.readline(cli.LIMIT+1)
    require(hashlib.sha256(raw).hexdigest() == HEADERS[name], "Changed identity reference")
    return json.loads(raw)


def candidate_version(binary):
    # Never infer a new version from a recorded label. All five streams
    # must independently match the version for this executable identity.
    if binary["sha256"] == ALPHA12["sha256"]:
        require(binary == ALPHA12, "Wrong size for the alpha.12 executable")
        return "bh 5.0.0-alpha.12"
    if binary["sha256"] == ALPHA11["sha256"]:
        require(binary == ALPHA11, "Wrong size for the alpha.11 executable")
        return "bh 5.0.0-alpha.11"
    return VERSION


def expected(name, bolt, rounds, *, archived=False):
    """Reuse exact package and Linux launcher pins, replacing only the pinned candidate."""
    data = header(name)
    del data["host"], data["start"]
    data["cycles"] = rounds
    data["binaries"]["pi"]["modules"] = PI_TREE
    data["binaries"]["bolt"] = dict(bolt)
    if name == "commands":
        data["binaries"]["bolt"]["version"] = candidate_version(bolt)
    else:
        data["versions"]["bolt"] = candidate_version(bolt)
    if name in ("terminal", "pss"):
        data["markers"]["bolt"] = EDITOR
    if name in ("read-task", "edit-task"):
        data["drivers"]["local"] = (archived10.recorder if archived else cli.digest)(read.LOCAL)
    if name == "edit-task":
        data["drivers"]["edit_worker"] = cli.digest(edit.WORKER)
    return data


def registration(binary, rounds, *, archived=False):
    require(type(rounds) is int and rounds in (1, 100) and set(binary) == {"sha256", "bytes"}
            and type(binary["bytes"]) is int and binary["bytes"] > 0
            and type(binary["sha256"]) is str and len(binary["sha256"]) == 64
            and all(c in "0123456789abcdef" for c in binary["sha256"])
            and binary["sha256"] != header("terminal")["binaries"]["bolt"]["sha256"], "Invalid candidate")
    inputs = [HERE, read.LOCAL, cli.SOURCE, tty.SOURCE, tty.PSS_HEADER, read.PEER, edit.WORKER,
              *(Path(m.__file__) for m in (cli, tty, read, edit, read.oracle, edit.oracle, edit.revisions,
                                           historical)), *(HERE.with_name(s) for s in (
                  "compare.py", "measure_cli.py", "compare_phases.py"))]
    digest = archived10.recorder if archived else cli.digest
    return dict(schema=SCHEMA, version=candidate_version(binary), rounds=rounds, candidate=binary,
                drivers={p.name: digest(p) for p in inputs}, pi_lock=PI_LOCK,
                pi_modules=PI_TREE, markers=EDITOR, reference=HEADERS)


def verify_stage(paths, node, stage, rounds):
    """No package or runtime is launched until all preflight identities match."""
    bolt = cli.pinned(paths["bolt"])
    planned = expected("terminal", bolt, rounds)
    tools = {arm: cli.pinned(p) for arm, p in paths.items()}
    tools["pi"].update(node=cli.pinned(node), modules=cli.modules(paths["pi"]))
    tools["codex"]["package"] = {k: cli.pinned(p) for k, p in tty.codex_files(paths["codex"]).items()}
    drivers = planned["drivers"]
    require(tools == planned["binaries"] and cli.digest(stage/"pi/package-lock.json") == PI_LOCK,
            "Wrong CLI, package, runtime or lockfile")
    require(cli.digest(cli.BWRAP) == drivers["bwrap"]
            and {k: cli.digest(Path(k)) for k in cli.LIBRARIES} == drivers["libraries"],
            "Different Linux sandbox image")
    return registration(bolt, rounds)


def regular(path):
    require(stat.S_ISREG(path.lstat().st_mode), "Expected regular evidence file")
    return path


def read_record(path):
    with regular(path).open("rb") as source:
        raw = source.read(cli.LIMIT+1)
    require(0 < len(raw) <= cli.LIMIT, "Empty or oversized receipt")
    value = json.loads(raw)
    require(type(value) is dict and cli.encode(value) == raw, "Invalid receipt")
    return value


def save(path, record):
    with path.open("xb") as out:
        data = cli.encode(record)
        require(out.write(data) == len(data), "Short evidence write")
        out.flush()
        os.fsync(out.fileno())


def assess(name, path, plan, *, archived=False):
    check = tty.audit_pss if name == "pss" else DRIVERS[name].audit
    with controls():
        head, summary = check(regular(path))
    host, state = head["host"], head["start"]
    require(set(host) == {"os", "kernel", "machine", "cpu", "affinity", "quota", "python"}
            and all(type(host[k]) is str and host[k] for k in ("kernel", "cpu", "python"))
            and type(host["affinity"]) is list and host["affinity"]
            and all(type(cpu) is int and cpu >= 0 for cpu in host["affinity"])
            and host["affinity"] == sorted(set(host["affinity"]))
            and (host["quota"] is None or type(host["quota"]) is str)
            and set(state) == {"pressure", "cpu", "memory_events", "memory_limit", "io", "load", "time_ns"}
            and type(state["time_ns"]) is int and state["time_ns"] > 0
            and type(state["load"]) is list and len(state["load"]) == 3
            and all(type(v) in (int, float) and v >= 0 for v in state["load"]), "Incomplete host evidence")
    config = {k: v for k, v in head.items() if k not in ("host", "start")}
    require(cli.encode(config) == cli.encode(expected(name, plan["candidate"], plan["rounds"], archived=archived)),
            "Wrong program, profile, scope or driver")
    return head, summary


def capture(binary, stage, codex, directory, rounds):
    """No resumption or selection of prior successful rows. Keep failures for diagnosis."""
    directory.mkdir(mode=0o700)
    current, completed = "preflight", {}
    try:
        paths, node = locations(binary, stage, codex)
        plan = verify_stage(paths, node, stage, rounds)
        save(directory/"plan.json", plan)
        partial = False
        for current in DRIVERS:
            path = directory/filename(current)
            print(f"{current} · {rounds} measured rounds", file=sys.stderr, flush=True)
            missing = False
            try:
                conduct(current, paths, node, rounds, path)
            except SystemExit as error:
                # Only the documented unavailable-PSS exit may retain later stages.
                if current != "pss" or type(error.code) is not int or error.code != 5:
                    raise ValueError("Driver exited without completing its audit") from error
                missing = True
            _, summary = assess(current, path, plan)
            if current == "pss":
                require(missing == any(v["missing"] for v in summary.values()), "Inconsistent PSS status")
                partial = missing
            completed[current] = cli.digest(path)
        current = "join"
        require(verify_stage(paths, node, stage, rounds) == plan, "Changed experiment inputs")
        result = join(directory, plan)
        require(partial == (result["status"] == "partial"), "Changed coverage")
        save(directory/"receipt.json", receipt(directory, completed, result))
    except BaseException as error:
        # Never store child stderr, external paths, provider data or raw exception text.
        trace = error.__traceback__
        calls, case = [], {}
        while True:
            frame = trace.tb_frame
            # A shared require() line alone cannot identify the failed check.
            # Record only source positions and bounded benchmark coordinates.
            if frame.f_globals.get("__name__") in {mod.__name__ for mod in DRIVERS.values()}:
                calls.append({"module": Path(frame.f_code.co_filename).name, "line": trace.tb_lineno})
            if frame.f_code is cli.benchmark.__code__:
                fields = frame.f_locals
                for key, choices in (("arm", cli.ARMS), ("flag", cli.FLAGS)):
                    if type(fields.get(key)) is str and fields[key] in choices:
                        case[key] = fields[key]
                for key in ("cycle", "position"):
                    if type(fields.get(key)) is int and 0 <= fields[key] <= 500:
                        case[key] = fields[key]
            if not trace.tb_next:
                break
            trace = trace.tb_next
        save(directory/"failure.json", dict(stage=current, kind=type(error).__name__, completed=completed,
                                            calls=calls[-4:], case=case,
                                            module=Path(trace.tb_frame.f_code.co_filename).name,
                                            line=trace.tb_lineno))
        raise


def task_phases(path, rounds, last):
    # The driver-specific audit has already checked every exact source, answer
    # and edit. Keep same-round differences, including negative shutdown gaps.
    samples = {k: {} for k in read.ARMS}
    fallback = dict.fromkeys(read.ARMS, 0)
    checker = None
    with path.open("rb") as source:
        next(source)
        for _ in range((rounds+1)*len(read.ARMS)):
            row = json.loads(source.readline(cli.LIMIT+1))
            i, arm = row["cycle"], row["arm"]
            if i:
                samples[arm][i] = elapsed(row, last)
                fallback[arm] += row["metadata_fallback"]
                if last == "result_ns" and arm == "bolt":
                    checker = row["artifact"]["receipt"]["checker"]
    return summarize(samples), fallback, checker


def closest(metrics, kinds):
    """Select the fastest eligible peer by median separately at each endpoint."""
    result = {}
    for label in ("version_ns", "help_ns", "screen_ns", "pss_kib", "read_evidence_ns",
                  "read_answer_ns", "edit_result_ns", "edit_artifact_ns"):
        values = metrics[label]
        peers = [k for k in values if k != "bolt" and
                 (label not in ("screen_ns", "pss_kib") or kinds[k] == "editor")]
        require(peers and all(values[k] for k in ["bolt", *peers]), "Missing control")
        p50 = min(values[k]["p50"] for k in peers)
        result[label] = [k for k in peers if values[k]["p50"] == p50]
    return result


def join(directory, plan, *, archived=False):
    rounds = plan["rounds"]
    headers, tables = {}, {}
    for name in DRIVERS:
        headers[name], tables[name] = assess(name, directory/filename(name), plan, archived=archived)
    commands = headers["commands"]
    historical.check_commands(commands)
    for name, header_ in headers.items():
        require(header_["host"] == commands["host"], "Changed host or CPU allowance")
        if name != "commands" and rounds == 100:
            historical.same_tools(header_, commands)
    historical.same_runtime(*(headers[k] for k in ("terminal", "pss", "read-task", "edit-task")))
    memory = tables["pss"]
    complete = all(row["complete"] for row in memory.values())
    kinds = {arm: row["kind"] for arm, row in memory.items()}
    metrics = {}
    for flag in cli.FLAGS:
        for stat, field in (("wall_ns", "ns"), ("maxrss_kib", "rss_kib")):
            metrics[flag[2:]+"_"+field] = {arm: row[stat] for arm, row in tables["commands"][flag].items()}
    for stat in ("first_byte_ns", "screen_ns", "diagnostic_ns", "wait4_maxrss_kib"):
        metrics[stat] = {k: v[stat] for k, v in tables["terminal"].items()}
    metrics["pss_kib"] = {k: v["pss_kib"] if v["complete"] else None for k, v in memory.items()}
    for key in ("read", "edit"):
        for stat, label in (("first_ns", "first_ns"), ("evidence_ns", "evidence_ns"),
                            ("wall_ns", "exit_ns"), ("maxrss_kib", "rss_kib")):
            metrics[key+"_"+label] = {k: v[stat] for k, v in tables[key+"-task"].items()}
    for label, name, stat in (("read_answer_ns", "read-task", "answer_ns"),
                              ("edit_result_ns", "edit-task", "result_ns"),
                              ("edit_artifact_ns", "edit-task", "artifact_ns")):
        metrics[label] = {k: v[stat] for k, v in tables[name].items()}
    reads, read_fallback, _ = task_phases(directory/"read-task.jsonl", rounds, "answer_ns")
    edits, edit_fallback, checker = task_phases(directory/"edit-task.jsonl", rounds, "result_ns")
    controls_ = closest(metrics, kinds) if complete and rounds == 100 else {}
    quality = {arm: dict(commands=2*rounds, screen=kinds[arm], recognized=rounds,
                         pss=memory[arm]["counts"], read=rounds if arm in read.ARMS else None,
                         edit=rounds if arm in read.ARMS else None) for arm in cli.ARMS}
    return dict(status="complete" if complete else "partial", study="smoke" if rounds == 1 else "100-round",
                rounds=rounds, binaries=commands["binaries"], checker=checker, host=commands["host"],
                pi_restaged=True, historical_pi=header("terminal")["binaries"]["pi"]["modules"],
                quality=quality, metrics=metrics, paired=dict(read=reads, edit=edits),
                metadata_fallback=dict(read=read_fallback, edit=edit_fallback), closest=controls_,
                omissions=["Antigravity read and edit lack a matching offline provider.",
                           "FX has no registered product identity or offline adapter.",
                           "No live models, sign-in, account performance, spend, token or quality comparison."])


def hashes(directory):
    return {name: cli.digest(regular(directory/filename(name))) for name in DRIVERS}


def receipt(directory, completed, result):
    require(completed == hashes(directory), "Changed file during replay")
    return dict(schema=SCHEMA, plan=cli.digest(directory/"plan.json"), files=completed,
                status=result["status"], result=hashlib.sha256(cli.encode(result)).hexdigest())


def audit(directory, rounds, binary=None):
    require(stat.S_ISDIR(directory.lstat().st_mode), "Invalid capture directory")
    require({p.name for p in directory.iterdir()} == {"plan.json", "receipt.json", *map(filename, DRIVERS)},
            "Incomplete, failed or mixed capture")
    plan = read_record(directory/"plan.json")
    archived = (plan["candidate"]["sha256"] == archived10.LINUX
                and plan["drivers"][HERE.name] == archived10.pinned(HERE))
    reviewed = registration(plan["candidate"], rounds, archived=archived)
    if plan["candidate"] == ALPHA11 and plan["drivers"][HERE.name] != reviewed["drivers"][HERE.name]:
        # Only this driver changed since .11. The other inputs and the
        # executable identity still have to match the recorded plan.
        reviewed["drivers"][HERE.name] = archived11.recorder(HERE)
    require(cli.encode(plan) == cli.encode(reviewed)
            and (not binary or cli.pinned(binary) == plan["candidate"]), "Changed candidate, drivers or profile")
    terminal = read_record(directory/"receipt.json")
    completed = hashes(directory)
    require(terminal["files"] == completed and terminal["plan"] == cli.digest(directory/"plan.json"),
            "Changed evidence after capture")
    result = join(directory, plan, archived=archived)
    require(cli.encode(terminal) == cli.encode(receipt(directory, completed, result)),
            "Missing or changed result")
    return result


def render(result):
    rounds = result["rounds"]
    build = result["binaries"]["bolt"]
    title = f"{build['version']} · {result['study']} · {result['status']} · Linux x86-64"
    lines = [title, f"Bolt SHA-256 {build['sha256']}", f"Checker {result['checker']}",
             "Pi was restaged. Its module hash differs from the alpha.9 archive.",
             "Each value is p50 / p95. Times in ms, memory in MiB. A dash means unavailable."]
    if rounds == 1:
        lines.append("One measured launch per condition. Setup check only. Do not rank the CLIs.")
    names = historical.NAMES
    for arm in cli.ARMS:
        entry = result["quality"][arm]
        label = names[arm]
        ok = entry["pss"]["sampled"]
        file_status = f"{entry['read']}/{rounds} reads and {entry['edit']}/{rounds} edits passed" \
            if entry["read"] is not None else "no file tasks"
        lines.append(f"{label} · {result['binaries'][arm]['version']} · {entry['commands']}/{rounds*2} commands "
                     f"· {entry['screen']} {entry['recognized']}/{rounds} · PSS {ok}/{rounds} · {file_status}")
    lines.extend(["", "Endpoint".ljust(22)+"".join(f"{names[arm]:>19}" for arm in cli.ARMS)])

    def cell(value, divisor):
        if value is None:
            return "—"
        return "/".join(f"{value[k]/divisor:.3f}" for k in ("p50", "p95"))

    for key, values in result["metrics"].items():
        scale = 1_000_000 if key.endswith("_ns") else 1024
        title = key.rsplit("_", 1)[0].replace("_", " ")
        if key == "screen_ns":
            for kind in ("editor", "sign-in"):
                selected = {a: v for a, v in values.items() if result["quality"][a]["screen"] == kind}
                lines.append(kind.ljust(22)+"".join(f"{cell(selected.get(a), scale):>19}" for a in cli.ARMS))
        else:
            lines.append(title.ljust(22)+"".join(f"{cell(values.get(a), scale):>19}" for a in cli.ARMS))
    if result["closest"]:
        lines.extend(["", "Fastest eligible peer by median at each endpoint"])
        for key, arms in result["closest"].items():
            lines.append(f"  {key.rsplit('_', 1)[0].replace('_', ' ')} · " + ", ".join(names[a] for a in arms))
    warning = result["metadata_fallback"]
    lines.extend(["", f"Codex fallback metadata in {warning['read']['codex']}/{rounds} reads "
                  f"and {warning['edit']['codex']}/{rounds} edits.",
                  "Only Bolt and Pi reached an editor. Codex and Antigravity reached sign-in.",
                  "Claude Code reached an offline warning. PSS is sampled separately at recognition.",
                  "Bolt exported a checked private patch. Other clients edited a disposable file.",
                  "The alpha.9 archive supplies identity references only. Timings here are new.",
                  *result["omissions"]])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path, help="New private directory for one complete attempt.")
    group.add_argument("--audit", type=Path, help="Replay a capture without launching any program.")
    parser.add_argument("--binary", type=Path, help="Trusted Bolt binary. Optional on replay.")
    parser.add_argument("--stage", type=Path, help="Private clis10 directory with agy, claude and pi.")
    parser.add_argument("--codex", type=Path, help="Codex package root. Default /opt/codex.")
    parser.add_argument("--smoke", action="store_true", help="One measured round after one warm-up.")
    parser.add_argument("--json", action="store_true", help="Machine-readable report with paired differences.")
    args = parser.parse_args()
    rounds = 1 if args.smoke else 100
    if args.out:
        if not args.binary or not args.stage or not __debug__ or sys.platform != "linux" \
                or os.uname().machine != "x86_64":
            parser.error("Capture requires Linux x86-64, enabled assertions, --binary and --stage.")
        os.umask(0o077)
        capture(args.binary, args.stage, args.codex or CODEX, args.out, rounds)
    elif args.stage or args.codex:
        parser.error("Use --audit without live package paths.")
    data = audit(args.out or args.audit, rounds, args.binary)
    print(json.dumps(data, sort_keys=True, allow_nan=False) if args.json else render(data))
    return 0 if data["status"] == "complete" else 5


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        raise SystemExit(f"CLI study incomplete ({type(error).__name__}). "
                         "Inspect the private run directory and retain failed attempts.") from None
