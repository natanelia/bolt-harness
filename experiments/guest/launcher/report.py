#!/usr/bin/env python3
"""Summarize one complete alpha.8 paired repair study. No CLI, service or guest."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median

ARMS = ("per_check", "per_task")
BINARY = "ebd4969983dbe97f950e5fa88b96e35671a4c417b6f7290eb1f7d41b236260f8"
SCHEMAS = {"bolt.lanes.launcher/1": "lanes", "bolt.checkout-launcher/1": "checkout", "bolt.launchers/1": "cpython"}
# These are digests of stable evidence, including every grade and the rejected edits.
# See pins.py for the derivation using the independently reviewed reference records.
PINS = {
    "checkout-fix": "eae0e5f9d5dc7cba657a5007b210dddee796c5a8e1755e13ead4d2ebc229eaef",
    "checkout-check": "a00f3db69b3590bf9b73ca271012f12c02b8cda153615752398514bbc1e28b7b",
    "lanes-run": "7967b10615ca803723142d10405a03b19e8aeeb73f860203c7f36cb0d3f83b04",
    "cpython-run": "ba59316fbe1f5ce73a8ca1ba8a3f719e849c10d3759978b0eb519d27ab0ebb6d",
}
# Known capture scripts at the measured build and with historical input routing.
DRIVERS = {
    "lanes": ("63be7c3385313fa4d74ba922654f6211c22c93ba94af53133b571b22434013d4",
              "672f3ca7d53f3b4bb423808fe0cf5dfd160aef7f6d138904489d123c2469bb49"),
    "checkout": ("5527fed78052a1c845c8c8815192fefc2119c2333c50e3bdc156acbe1ebe9251",
                 "660cd02dcb4dd4a56467d868c60565821c1b754b5d359b2daacebfff40dd639f"),
    "cpython": ("62ae5292c9068f8b890342f19739027a3914663390ce9c5737fbe54e1939f8fa",),
}
EXPORT = "617fa95161217b3f3a5398d06d16d669e971126e33b7308fab3b803aacdfa95c"
PHASES = ("pack_us", "engine_check_us", "create_us", "restart_check_us", "attach_us", "cleanup_us")
SPLIT = PHASES + ("guest_other_us", "non_guest_us", "outside_receipt_us")
GUEST = ("isolation", "launcher_open", "launcher_cleanup", "baseline", "candidate")
ERRORS = (KeyError, ValueError, TypeError, IndexError, OSError, RecursionError, AttributeError, OverflowError)


class Invalid(ValueError):
    pass


def need(condition, reason):
    if not condition:
        raise Invalid(reason)


def positive(n, zero=False):
    need(type(n) is int and int(not zero) <= n < 2**63, "invalid counter")
    return n


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def records(path, hashes=None):
    need(path.is_file() and not path.is_symlink(), "missing or linked input")
    limit = 8 * 1024 * 1024 if path.name == "results.jsonl" else 131072
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    need(len(raw) <= limit
         and raw.endswith(b"\n"), "incomplete input")
    if hashes is not None:
        need(hashes[path.name] == sha256(raw).hexdigest(), "changed stream")

    def unique(pairs):
        value = dict(pairs)
        need(len(value) == len(pairs), "ambiguous JSON")
        return value

    rows = [json.loads(line, object_pairs_hook=unique) for line in raw.splitlines()]
    digest(rows)  # Reject NaN and infinity.
    return rows


def events(folder, name, hashes):
    rows = records(folder / (name + ".jsonl"), hashes)
    need(all(e["schema"] == "bolt.event/1" and e["task"] == rows[0]["task"]
             and e["seq"] == n and (e["event"] == "terminal") == (n == len(rows))
             for n, e in enumerate(rows, 1)), "bad event sequence")
    return rows


def outcome(r, grades):
    stable = ("status exit review history intent provider base candidate checker runner contract guest_profile "
              "scope inventory policy patch_digest patch_bytes before after answer references usage "
              "host_changes unresolved_effects").split()
    fixed = {k: r[k] for k in stable}
    fixed["limits"] = {k: v for k, v in r["limits"].items() if k not in ("policy_id", "task_launcher")}
    return digest([fixed, grades, r.get("addons")])


def duration(s):
    return positive(s["finish_us"], True) - positive(s["start_us"], True)


def intervals(r, spans, held, grades, wall, explained):
    """The pilot is serial. Reject any other dependency graph instead of summing it."""
    path, mem = r["critical_path"], r["memory"]
    elapsed, eligible = positive(r["elapsed_us"]), positive(r["first_eligible_us"])
    need(eligible <= elapsed <= positive(wall) and path["elapsed_us"] == elapsed
         and elapsed <= r["limits"]["seconds"]*1_000_000, "impossible elapsed times")
    ops = [s["operation"] for s in spans]
    ids = [i for i, op in enumerate(ops) if op in ("baseline", "candidate")]
    want = ["isolation"] + ["launcher_open"] * held + ["baseline"] + ["candidate"] * (len(grades) - 1)
    need([op for op in ops if op in GUEST] == want + ["launcher_cleanup"] * held, "missing guest stage")
    previous = gaps = 0
    for i, s in enumerate(spans):
        need(s["seq"] == i+1 and s["task"] == r["task"] and s["parents"] == ([i] if i else [])
             and s["queue_us"] == previous <= s["start_us"] <= s["finish_us"] <= elapsed
             and s["decision_gap_us"] == s["start_us"]-previous and s["metrics"]["truncated"] is False,
             "incomplete, overlapping or reordered span")
        previous = s["finish_us"]
        gaps += s["decision_gap_us"]
    busy = sum(map(duration, spans))
    guest = sum(duration(s) for s in spans if s["operation"] in GUEST)
    need(path["span_ids"] == list(range(1, len(spans)+1)) and path["guest_stages_us"] == guest
         and path["dependent_work_us"] == busy and path["outside_path_us"] == elapsed-busy
         and path["decision_gaps_us"] == gaps and path["post_eligible_us"] == elapsed-eligible
         and sum(positive(path[k], True) for k in ("model_request_us", "client_wait_us", "controller_us")) == busy-guest,
         "receipt differs from dependent work")
    host = dict.fromkeys(PHASES, 0)
    host["cleanup_us"] = sum(duration(s) for s in spans if s["operation"] == "launcher_cleanup")
    rows, work = [], []
    for n, i in enumerate(ids):
        m = spans[i]["metrics"]
        g, restart = m["guest"], held and n > 0
        need(ops[i+1:i+3] == ["grade", "record_check"] and spans[i]["revision"] == grades[n]["revision"]
             and spans[i]["outcome"] == "complete" and spans[i+2]["finish_us"] <= eligible
             and spans[i+1]["outcome"] == ("Required assertion failed" if grades[n]["failures"] else "complete")
             and spans[i+2]["outcome"] == "complete"
             and m["driver_exit"] == m["command_exit"] == 0
             and g.get("restarted", False) is restart and (g["create_us"] is None) == restart
             and ("restart_check_us" in g) == restart, "missing grade, failed guest or wrong launcher")
        times = dict(g, create_us=0 if restart else g["create_us"],
                     restart_check_us=g["restart_check_us"] if restart else 0)
        need(sum(positive(times[k], True) for k in PHASES) <= duration(spans[i])
             and 0 < positive(m["qemu_elapsed_us"]) <= g["attach_us"]
             and min(g["cleanup_us"], times["restart_check_us" if restart else "create_us"]) > 0,
             "missing or inflated guest interval")
        for k in host:
            host[k] += times[k]
        rows.append(m)
        work.append(sum(map(duration, spans[i:i+3])))
    attempts = [dict(revision=grade["revision"], recorded=True, baseline=n==0, dependent_us=work[n],
                     grade="mismatch" if grade["failures"] else "matched", span_ids=[i+1,i+2,i+3])
                for n,(grade,i) in enumerate(zip(grades, ids, strict=True))]
    expected_work = dict(attempts=attempts, dependent_us=sum(work), rejected_us=sum(work[1:-1]))
    need(digest(explained) == digest(expected_work), "grade timing changed")
    expected = dict(host, samples=len(rows), restarts=(len(rows)-1)*held)
    need(digest(path["guest_host_intervals"]) == digest(expected) and sum(host.values()) <= guest
         and all(path["included_in_guest"][key] == sum(positive(m[field]) for m in rows)
                 for key, field in (("qemu_us", "qemu_elapsed_us"), ("driver_us", "guest_driver_us")))
         and all(mem[key] == max(positive(m[field]) for m in rows)
                 for key, field in (("guest_worker_peak_rss_kib", "worker_rss_kib"), ("qemu_peak_rss_kib", "qemu_rss_kib"))),
         "guest intervals or memory drift")
    # Only these buckets partition observed wall time. All other metrics overlap them or use separate clocks.
    split = dict(host, guest_other_us=guest-sum(host.values()), non_guest_us=elapsed-guest,
                 outside_receipt_us=wall-elapsed)
    return dict(wall_us=wall, receipt_us=elapsed, eligible_us=eligible, guest_us=guest,
                reproduce_through_grade_us=spans[ids[0]+1]["finish_us"], rejected_us=sum(work[1:-1]),
                initial_create_us=rows[0]["guest"]["create_us"], repeated_create_us=host["create_us"]-rows[0]["guest"]["create_us"],
                first_check_us=work[0], last_check_us=work[-1], guest_starts=len(rows),
                qemu_cpu_us=sum(positive(m["qemu_cpu_us"]) for m in rows),
                qemu_wall_us=path["included_in_guest"]["qemu_us"], qemu_peak_rss_kib=mem["qemu_peak_rss_kib"],
                worker_peak_rss_kib=mem["guest_worker_peak_rss_kib"],
                controller_pss_kib=positive(mem["controller_pss_peak_sample_kib"]), **split)

def check_phase(folder, case, arm, phase, wall, hashes, policy, seen):
    hold = arm == ARMS[1] and phase != "check"
    stem = phase+"-" if phase != "run" else ""
    run, trace, recovery = [events(folder, label, hashes if case != "cpython" or label == phase else None)
                            for label in (phase, stem+"explain", stem+"recover")]
    r, h = run[-1]["receipt"], recovery[-1]["result"]
    grades = [x["data"] for x in run if x.get("operation") == "evidence"]
    spans = [x["data"] for x in trace if x.get("operation") == "timing"]
    need(r["schema"] == "bolt.receipt/1" and r["task"] == run[0]["task"] == trace[0]["task"] == h["task"]
         and run[-1]["status"] == trace[-1]["status"] == "verified"
         and run[-1]["exit"] == trace[-1]["exit"] == recovery[-1]["exit"] == 0
         and digest(trace[-1]["receipt"]) == digest(r) and run[0]["limits"] == r["limits"]
         and r["limits"].get("task_launcher", False) is hold and r["limits"].get("policy_id") == policy
         and outcome(r, grades) == PINS[case+"-"+phase], "wrong arm or incomparable outcome")
    history = h["events"]
    need(h["state"] == "complete" and h["recorded"] == "verified" and not h["more"]
         and h["pending"] is h["launcher"] is None and h["effects_replayed"] == h["grants_restored"] == 0
         and h["through"] == h["watermark"] == len(history) and h["revision"] == r["candidate"]
         and [e["sequence"] for e in history] == list(range(1, len(history)+1)), "incomplete recovery")
    intents = [e for e in history if e["kind"] == "intent"]
    need([i["operation"] for i in intents] == (["guest", "local", "mcp", "local", "guest"]
         if phase == "fix" else ["guest"]*len(grades)), "different operations")
    for begin, end, ops, count in (("intent", "settled", {"baseline", "candidate", "local", "code"}, len(intents)),
                                   ("launcher", "retired", {"launcher_open"}, int(hold))):
        ids = [e["effect"] for e in history if e["kind"] == begin]
        need(len(ids) == count and ids == [e["effect"] for e in history if e["kind"] == end]
             == [s["metrics"]["effect_id"] for s in spans if s["operation"] in ops], "unsettled effect")
        if begin == "launcher" and hold:
            closed, = [s for s in spans if s["operation"] == "launcher_cleanup"]
            need(closed["finish_us"] <= r["first_eligible_us"] and closed["metrics"]["effect_id"] == ids[0]
                 and closed["outcome"] == "complete", "retirement mismatch")
        for identifier in ids + ([r["task"]] if begin == "intent" else []):
            need(re.fullmatch("[0-9a-f]{32}", identifier) and identifier not in seen, "repeated task or effect")
            seen.add(identifier)
    def only(name):
        one, = [e["data"] for e in trace if e.get("operation") == name]
        return one
    need(digest(only("critical_path")) == digest(r["critical_path"])
         and digest(only("guest_timing")) == digest(r["critical_path"]["guest_host_intervals"]), "trace drift")
    return r, intervals(r, spans, hold, grades, wall, only("check_work"))


def lane_hashes(streams):
    # The lanes collector keys digests by operation, checkout uses full filenames.
    need(set(streams) == {"run", "explain", "recover"}, "incorrect lanes stream inventory")
    return {name+".jsonl": value for name, value in streams.items()}


def trial(folder, case, arm, row, seen):
    need(folder.is_dir() and not folder.is_symlink(), "missing trial")
    if case != "checkout":
        need(all(not p.is_symlink() and p.is_file() and p.stat().st_size == 0 for p in folder.glob("*.stderr")),
             "unexpected stderr")
        hashes = lane_hashes(row["streams"]) if case == "lanes" else {"run.jsonl": row["command_digest"]}
        r, detail = check_phase(folder, case, arm, "run", row["wall_us"], hashes, None, seen)
        fields = {"task": r["task"]}
        if case == "lanes":
            need(len(hashes) == 3 and positive(row["start"]["time_ns"]) < positive(row["finish"]["time_ns"]),
                 "wrong wall order or streams")
            fields.update(host=r["critical_path"]["guest_host_intervals"],
                          **{k: detail[k] for k in ("eligible_us","guest_us","receipt_us","rejected_us","qemu_wall_us",
                                                    "qemu_cpu_us","qemu_peak_rss_kib","controller_pss_kib")})
        else:
            fields.update(intervals=r["critical_path"]["guest_host_intervals"], patch=r["patch_digest"],
                          controller_us=r["elapsed_us"], first_eligible_us=r["first_eligible_us"],
                          guest_stages_us=detail["guest_us"], controller_pss_kib=detail["controller_pss_kib"],
                          qemu_rss_kib=detail["qemu_peak_rss_kib"], worker_rss_kib=detail["worker_peak_rss_kib"],
                          **{k:r[k] for k in ("base", "checker", "contract", "runner", "status", "candidate", "usage")})
        need(digest(fields) == digest({k:row[k] for k in fields}), "trial summary drift")
        return dict(primary_us=row["wall_us"], fix=detail)
    row, = records(folder / "summary.json")
    policy = row["policy"]
    need(re.fullmatch("[0-9a-f]{64}", policy) and row["arm"] == arm and row["reviewed"] is True
         and row["checkout_unchanged"] is True and len(row["streams"]) == 6
         and row["export"] == EXPORT and positive(row["before"]["time_ns"]) < positive(row["after"]["time_ns"]),
         "different delivery")
    values = {}
    for phase in ("fix", "check"):
        r, values[phase] = check_phase(folder, case, arm, phase, row[phase+"_us"], row["streams"], policy, seen)
        need(row[phase] == r["task"], "task drift")
    gap = positive(row["total_us"])-row["fix_us"]-row["check_us"]-positive(row["review_export_us"])
    return dict(primary_us=row["total_us"], review_export_us=row["review_export_us"],
                between_us=positive(gap, True), policy=policy, **values)


def stats(data):
    ordered = sorted(data)
    return {"p50": median(data), "p95": ordered[(95*len(data)-1)//100]}


def report(folder):
    checkout = (folder/"study.json").exists()
    header, *rows = records(folder / ("study.json" if checkout else "results.jsonl"))
    case = SCHEMAS[header["schema"]]
    n = positive(header["cycles" if case == "cpython" else "pairs"])
    drivers = header["scripts"] if case != "cpython" else [header["script"], header["fixture"]]
    need(header["binary"] == BINARY and header["seed"] == 59250 and n <= 100
         and header["human_review_ms"] is None and checkout == (case == "checkout")
         and digest(drivers) in DRIVERS[case] and (case != "cpython" or header["cases"] == "repair")
         and (not checkout or (n % 2 == 0 and header["inference"] is False)), "wrong study")
    counts = {arm:dict(verified=0, failed=0, missing=0, invalid=0) for arm in ARMS}
    errors, data, seen, order = [], [{} for _ in range(n)], set(), []
    for cycle in range(n):
        for offset in range(2):
            arm = ARMS[(cycle+offset)%2]
            name = f"{cycle}-" + ("repair-" if case == "cpython" else "") + arm
            trial_folder = folder/name
            order.append(name)
            try:
                row = None if checkout else rows[len(order)-1]
                need(checkout or (row["cycle"], row["arm"]) == (cycle,arm), "wrong order")
                data[cycle][arm] = trial(trial_folder, case, arm, row, seen)
                counts[arm]["verified"] += 1
            except ERRORS as error:
                status = "invalid" if trial_folder.exists() else "missing"
                for phase in (("fix","check") if checkout else ("run",)):
                    try:
                        terminal = events(trial_folder, phase, None)[-1]
                        if terminal["exit"] != 0 or terminal["status"] != "verified":
                            status = "failed"
                    except ERRORS:
                        pass
                counts[arm][status] += 1
                errors.append([name, status, str(error) if isinstance(error, Invalid) else type(error).__name__])
    complete = False
    try:
        if checkout:
            stamp, = records(folder/"complete.json")
            complete = not rows and stamp == dict(trials=2*n, pairs=n, identifiers=len(seen)) and all(
                row[ARMS[0]]["policy"] == row[ARMS[1]]["policy"] for row in data)
        else:
            complete = len(rows) == n*2+1 and (rows[-1] == dict(complete=True, samples=2*n)
                      if case == "lanes" else set(rows[-1]) == {"end"} and header["provider_calls"] == 0)
        top = {"study.json","complete.json"} if checkout else {"results.jsonl"}
        complete = complete and set(p.name for p in folder.iterdir()) == top.union(order)
    except ERRORS:
        complete = False
    result = dict(schema="bolt.launcher-attribution/1", case=case, binary=BINARY, scheduled_pairs=n,
                  counts=counts, comparable=complete and not errors, rejected=errors, human_review_ms=None)
    if not result["comparable"]:
        return result

    def numbers(pair, arm):
        row = pair[arm]
        out = {k:v for k,v in row.items() if type(v) is int}
        for phase in ("fix", "check"):
            out.update({phase+"_"+k:v for k,v in row.get(phase,{}).items()})
        return out

    table = {a:[numbers(pair,a) for pair in data] for a in ARMS}
    arm_stats = {arm:{k:stats([v[k] for v in trials]) for k in trials[0]} for arm,trials in table.items()}
    paired = {}
    for key in table[ARMS[0]][0]:
        items = [(a[key], b[key]) for a,b in zip(*table.values(), strict=True)]
        if key in ("primary_us", "fix_wall_us", "check_wall_us", "fix_eligible_us"):
            ratios = [b/a for a,b in items]
            paired[key] = dict(task_over_check=ratios, **stats(ratios))
    # Report additive host buckets independently from overlapping metrics. Never add their medians.
    parts = ["fix_"+k for k in SPLIT]
    if checkout:
        parts += ["review_export_us", "between_us", *("check_"+k for k in SPLIT)]
    need(all(sum(row[k] for k in parts) == row["primary_us"] for rows in table.values() for row in rows),
         "wall partition mismatch")
    largest = {arm:max(parts, key=lambda k: arm_stats[arm][k]["p50"]) for arm in ARMS}
    savings = {k:stats([a[k]-b[k] for a,b in zip(*table.values(), strict=True)]) for k in ["primary_us", *parts]}
    result.update(arm_stats=arm_stats, paired=paired, largest_median_bucket=largest,
                  per_check_minus_per_task=savings)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    try:
        result = report(parser.parse_args().directory)
    except ERRORS as error:
        parser.exit(2, "Study header or inventory unavailable. "+
                    (str(error) if isinstance(error, Invalid) else type(error).__name__)+"\n")
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    raise SystemExit(0 if result["comparable"] else 1)
