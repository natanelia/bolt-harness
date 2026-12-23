#!/usr/bin/env python3
"""Generate a compact review of the checked-in paired samples without rerunning tasks."""
import argparse
from collections import Counter
from pathlib import Path

from check_performance import DIR, ORDER, audit_pairs, audit_support, audit_capture, audit_examples, read
from compare import ARMS, CASES, SUCCESS, distribution, require


LABELS = {
    "doctor":"Local readiness", "ask":"Search and cite · 61 files", "reads":"Cite nine 11 KB spans",
    "text":"Check an external text diff", "small":"Repair · one file", "context":"Repair · 61 files",
    "review":"Reopen a 61-file repair", "codex":"Codex app-server · start to exit",
    "agent":"Python · scripted fix", "javascript":"JavaScript · check",
    "typescript":"TypeScript · check"
}


def total(values, scale, decimals):
    if not values:
        return "—"
    return " / ".join(f"{values[k]/scale:,.{decimals}f}" for k in ("p50","p95"))


def rows_for(samples,arm):
    return [r for r in samples if r["arm"]==arm and r["status"] in SUCCESS]


def completed_pairs(rows):
    for i in range(0,len(rows),2):
        pair = {r["arm"]:r for r in rows[i:i+2] if r["status"] in SUCCESS}
        if len(pair)==2:
            yield pair["control"], pair["candidate"]


def vm_us(row,field):
    return sum(s["metrics"][field] for s in row["spans"])


def mean_differences(pairs):
    """Seconds per completed pair. Never subtract unsynchronized guest timestamps."""
    def difference(metric):
        return sum(metric(b)-metric(a) for a,b in pairs)/len(pairs)/1_000_000
    wall = difference(lambda r:r["process_us"])
    vm = difference(lambda r:vm_us(r,"qemu_elapsed_us"))
    cpu = difference(lambda r:vm_us(r,"qemu_cpu_us"))
    return wall, vm, wall-vm, cpu


def generate():
    support = audit_support()
    measurements, stats, headers = {}, {}, {}
    for name in ORDER:
        data = read(DIR/(name+".jsonl"))
        stats[name] = audit_pairs(name,data,support)
        if name in CASES:
            audit_capture(name,data)
            audit_examples(name,data,support)
        headers[name] = data[0]
        measurements[name] = data[3:-1]
    info = headers["small"]
    require(all(all(info[k] == header[k] for k in ("arch","model","os","kernel","quota","python","binaries"))
                for header in headers.values()), "More than one host or build pair")
    out = ["# Bolt CLI measurements", "",
           "Each row includes 100 trials per build except TypeScript, where we stopped at pair 40 of 100 to limit the runtime. "
           "TypeScript percentiles are exploratory. Each row excludes a separate warm-up pair. "
           "Select the row name to see the original attempts. Times show the median and 95th percentile "
           "of successful commands. Readiness and investigations require an answer. All repairs and patch checks require verification. "
           "The review command must reopen a verified receipt against current sources.", "",
           f"{info['os']} {info['kernel']} · {info['arch']} · {info['model']} · CPU quota `{info['quota']}` · Python {info['python']} benchmark driver",
           "", "## Process elapsed time", "",
           "| Workload | Unit | Alpha.3 p50 / p95 | Preview p50 / p95 | Median change | Completed old / new |",
           "| --- | --- | ---: | ---: | ---: | ---: |"]
    link = lambda k:f"[{LABELS[k]}]({k}.jsonl)"
    for name in ORDER:
        v = [stats[name][arm]["process_us"] for arm in ARMS]
        a,b = v
        accepted = " / ".join(str(x["n"] if x else 0) for x in v)
        scale,unit = (1_000_000,"s") if name in CASES else (1000,"ms")
        delta = f"{(b['p50']/a['p50']-1):+.1%}" if a and b else "—"
        out.append(f"| {link(name)} | {unit} | {total(a,scale,3)} | {total(b,scale,3)} | {delta} | {accepted} |")
    out += ["","Lower elapsed time is better. Each percentage compares the two medians. "
            "A median change does not describe paired uncertainty or quality on unfamiliar tasks. "
            "The [method](../../docs/OPTIMIZATION.md) describes the client, fixtures, time limits and exclusions.",
            "", "## Memory by process", "",
            "Median and p95 of per-run peaks in MiB for completed runs. "
            "Controller PSS is sampled. QEMU peak RSS includes the guest. The worker is inside the guest. "
            "The Codex app-server high-water mark is approximate. These peaks occur at different times and must remain separate. "
            "A dash means unavailable or inapplicable.", "",
            "| Workload | Process and measure | Alpha.3 p50 / p95 | Preview p50 / p95 |",
            "| --- | --- | ---: | ---: |"]
    for name in ORDER:
        for key, label in (("pss_sample_kib","Controller PSS"),("client_hwm_kib","Codex VmHWM"),
                           ("qemu_peak_kib","QEMU RSS"),("worker_peak_kib","Guest worker RSS")):
            a,b = [stats[name][arm].get(key) for arm in ARMS]
            if a or b:
                out.append(f"| {link(name)} | {label} | {total(a,1024,3)} | {total(b,1024,3)} |")
    out += ["","## Client intervals", "",
            "The official local Codex app-server uses an empty profile and an ephemeral thread. "
            "The four tool calls cover startup, inspection, one rejected edit and the correction. "
            "No credentials or inference are used. Components overlap the whole-run timer. "
            "Do not sum percentiles.", "",
            "| Interval | Alpha.3 p50 / p95 in ms | Preview p50 / p95 in ms |", "| --- | ---: | ---: |"]
    for key,label in (("discovery_us","Launch through tool discovery"),("thread_us","Open thread"),
                      ("tools_us","All four tool calls"), ("to_terminal_us","Launch to terminal response"),
                      ("shutdown_us","Shutdown and final checks")):
        a,b = [stats["codex"][arm][key] for arm in ARMS]
        out.append(f"| {label} | {total(a,1000,3)} | {total(b,1000,3)} |")
    for i, label in enumerate(("Start task and baseline","Inspect source","Reject first change","Verify correction")):
        a,b = [distribution(r["roundtrips_us"][i] for r in rows_for(measurements["codex"],arm)) for arm in ARMS]
        out.append(f"| Tool · {label} | {total(a,1000,3)} | {total(b,1000,3)} |")
    out += ["","## Checks that execute project code", "",
            "Whole-run time includes the creation and teardown of two private guests on completed tasks. "
            "The exploration of a reported failure uses three prewritten client decisions. "
            "The check commands use zero decisions. The VM column shows the sum of two serial QEMU host intervals per completed run. "
            "The controller clock starts within the process and records the first eligible private patch.", "",
            "| Workload | Build | Eligibility p50 / p95 in s | VM p50 / p95 in s | Observed durations p50 / p95 in s | Mean with deadline penalty in s |",
            "| --- | --- | ---: | ---: | ---: | ---: |"]
    names = [k for k in ORDER if k in CASES]
    problems = []
    for name in names:
        for arm,build in zip(ARMS,("Alpha.3","Preview")):
            v = stats[name][arm]
            vm = distribution(vm_us(r,"qemu_elapsed_us") for r in rows_for(measurements[name],arm))
            out.append(f"| {link(name)} | {build} | {total(v['to_eligible_us'],1e6,3)} | "
                       f"{total(vm,1e6,3)} | {total(v['all_elapsed_us'],1e6,3)} | "
                       f"{v['charged_us']/v['attempts']/1e6:.3f} |")
            failed = Counter(r["status"] for r in measurements[name] if r["arm"]==arm and r["status"] not in SUCCESS)
            if failed:
                problems.append(f"- {link(name)} · {build} · "+", ".join(f"{v} {k}" for k,v in sorted(failed.items())))
    out += ["","An unsuccessful guest task contributes its full 180-second task deadline to the penalty mean. "
            "Observed durations include all known times, including failures. Successful-only timings can hide unreliable completion.", ""]
    out += problems or ["Every measured command completed with the required outcome."]
    out += ["","The [interruption record](interruption/) covers pair 11 of the TypeScript run. "
            "The preview finished first. The alpha.3 controller stopped before recording a result. "
            "Local events confirm guest destruction. The pending task has no verdict or elapsed time. "
            "That attempt counts toward the penalty mean and has no entry in the duration percentiles. "
            "The run continued with pair 12, without retrying the missing result.",
            "", "In [TypeScript control 20](blocked/typescript-control-20.jsonl) the baseline reproduced "
            "the assertion. The supervisor blocked the candidate run. The receipt reports no candidate grade. "
            "The supervisor also blocked the baseline for controls [26](blocked/typescript-control-26.jsonl) "
            "and [36](blocked/typescript-control-36.jsonl). The detailed causes are unknown. "
            "These measured durations are in the observed column. Each incurs the full deadline penalty."]
    out += ["","A [separate pass](examples/) used the exact measured revisions and new guests. "
            "Both builds passed five function examples each for Python and JavaScript. "
            "The preview also passed all seven TypeScript examples. "
            "The [additional alpha.3 TypeScript check](examples/typescript-control.trace.jsonl) reproduced "
            "all seven baseline observations, then ran out of time checking the patch. "
            "There is no independent after-result for that control. "
            "The audit recomputes the expected outputs and argument values "
            "from the example contracts. These public fixtures overlap the test suites. "
            "The additional checks were outside all performance samples."]
    out += ["","## Where project check time changed","",
            "Mean seconds per completed pair, preview minus alpha.3. Negative values indicate a reduction. "
            "For each command, subtract both serial host QEMU intervals from process time. "
            "The remainder includes carrier setup, transport, cleanup, controller work and scheduling. "
            "The changes inside and outside QEMU add up to the total wall-time change before rounding. "
            "The CPU column measures emulator work separately. Guest clocks do not enter these differences.", "",
            "| Workload | Pairs | Total wall time | In QEMU | Outside QEMU | QEMU CPU time |",
            "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for name in names:
        pairs = list(completed_pairs(measurements[name]))
        change = " | ".join(f"{v:+.3f}" for v in mean_differences(pairs)) if pairs else "— | — | — | —"
        out.append(f"| {link(name)} | {len(pairs)} | {change} |")
    out += ["","## Paired comparisons","",
            "An entry counts only pairs where both commands completed with the required result. "
            "A negative difference means the preview took less time. "
            "Every pair uses the same selected bytes and requires the same output. "
            "The original schedules put each build first 50 times. Stopping early or losing an outcome can unbalance completed pairs.", "",
            "| Workload | Completed pairs | Preview faster | Median paired difference in ms |",
            "| --- | ---: | ---: | ---: |"]
    for name in ORDER:
        changes = [b["process_us"]-a["process_us"] for a,b in completed_pairs(measurements[name])]
        median = f"{distribution(changes)['p50']/1000:+,.3f}" if changes else "—"
        out.append(f"| {link(name)} | {len(changes)} | {sum(d<0 for d in changes)} | {median} |")
    out += ["","## Build identity", "", f"- Alpha.3 Linux SHA-256 `{support['binaries']['control']}`",
            f"- Preview Linux SHA-256 `{support['binaries']['candidate']}`",
            f"- Local protocol client `{support['codex_version']}`", "",
            "Recompute with `python3 scripts/report_performance.py`. "
            "No human review, live model response, token savings or production reliability is measured here."]
    return "\n".join(out)+"\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path)
    opts = parser.parse_args()
    report = generate()
    if opts.out:
        with opts.out.open("x",encoding="utf-8",newline="\n") as file:
            file.write(report)
    else:
        print(report,end="")
