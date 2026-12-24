#!/usr/bin/env python3
"""Render a self-contained latency comparison from the audited alpha.6 local trials."""
import argparse
from html import escape
import json
from pathlib import Path

from check_alpha6 import LAB, audit
from check_evidence import require

CSS = """
*{box-sizing:border-box}
:root{--ink:#102c3a;--dim:#48606a;--fg:#006851;--a:#008365;--b:#576e86;--rule:#dce5e8}
body{margin:0;background:#f6f8f7;color:var(--ink);font:16px/1.5 system-ui,-apple-system,sans-serif}
main{width:min(1040px,95vw);margin:0 auto;padding:3rem 0}
header,section,footer{padding:0 clamp(1rem,4vw,2.9rem)}
.kicker,h2 span{font:bold 12px/1.4 ui-monospace,monospace;letter-spacing:.11em;color:var(--fg);text-transform:uppercase}
.kicker{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.kicker b{background:#103f39;color:white;padding:6px 11px;border-radius:4px}
h1,h2,h3,p{margin:0}
h1{font-size:clamp(2rem,5.5vw,3.5rem);line-height:1.12;letter-spacing:-.043em;margin:1.35rem 0 1rem}
p{max-width:80ch;color:var(--dim)}header p{font-size:1.05rem}strong{color:var(--ink)}
section{background:white;border:1px solid var(--rule);border-radius:14px;margin:1.1rem 0;padding-block:1.8rem}
h2{font-size:1.4rem;line-height:1.25;letter-spacing:-.024em;margin-bottom:.6rem}
h2 span{display:block;margin-bottom:.45rem}
section>p,footer p{font-size:.91rem}
h3{font-size:.98rem;font-weight:640}
fieldset{margin:1.8rem 0 0;border:0;padding:0;min-width:0}
legend{float:left;font-weight:650;padding:.5rem 1rem .5rem clamp(1rem,4vw,2.9rem)}
input{position:absolute;width:1px;height:1px;clip-path:inset(50%);overflow:hidden}
label{display:inline-block;padding:.38rem .95rem;border:1px solid #91a5aa;color:var(--dim);border-radius:99px;cursor:pointer;font-size:.9rem}
input:focus-visible+label{outline:3px solid #eb843e;outline-offset:3px}
input:checked+label{background:var(--ink);border-color:var(--ink);color:white}
#mid:checked~section .p95,#tail:checked~section .p50{display:none}
.caption,.row{display:grid;grid-template-columns:minmax(185px,1fr) minmax(230px,1.55fr) minmax(110px,.64fr);gap:1rem;align-items:center}
.caption{margin-top:1.45rem;background:#eef4f3;padding:.6rem .7rem;font:600 .8rem/1.5 system-ui,sans-serif;color:var(--dim)}
.caption :last-child{text-align:right}
.row{padding:1rem .7rem;border-bottom:1px solid var(--rule)}
.row:last-child{border:0;padding-bottom:.4rem}
small{color:var(--dim);font-size:.8rem;display:block}
.line{display:grid;gap:.5rem;grid-template-columns:1fr 6.7rem;align-items:center}
.track{display:block;background:#f1f4f5;border-radius:10px}
.bar{display:block;height:9px;border-radius:10px;background:var(--a)}
.alt .bar{background:var(--b)}
.value,.compare{font-variant-numeric:tabular-nums;text-align:right}
.value{font-size:.86rem;color:var(--fg);font-weight:640}
.alt .value{color:var(--dim)}
.compare strong{font-size:1.08rem}.win{color:var(--fg)}.loss{color:#98451b}
.compare small{font-size:.77rem}
.line+.line{margin-top:.26rem}
.names{display:flex;flex-wrap:wrap;gap:.4rem 1rem}
.names b:before{content:"";display:inline-block;background:var(--a);height:.65rem;width:.65rem;margin-right:.4rem;border-radius:50%}
.names b+b:before{background:var(--b)}
.sr{position:absolute;width:1px;height:1px;clip-path:inset(50%);overflow:hidden}
nav{margin-top:1.05rem;display:flex;flex-wrap:wrap;gap:.25rem 1.1rem}
a{color:var(--fg);font-size:.92rem;font-weight:550;text-underline-offset:3px}
section{scroll-margin-top:1rem}.back{float:right;font-weight:500;font-size:.8rem;letter-spacing:0}
.decision{display:grid;grid-template-columns:1fr 1fr;gap:1rem;margin-top:1.4rem}
.decision article{background:#f3f8f6;border:1px solid var(--rule);padding:1.1rem;border-radius:8px}
.decision p{font-size:.91rem;margin-top:.35rem}
.decision b{color:var(--fg);font-size:1.3rem;letter-spacing:-.02em}
.decision p b{font-variant-numeric:tabular-nums}
details{margin-top:1rem;font-size:.9rem;color:var(--dim)}
summary{cursor:pointer;font-weight:600;color:var(--fg)}
details p{margin-top:.6rem}
footer{padding-top:1rem}footer p+p{margin-top:.7rem}
@media(max-width:740px){
main{padding:2rem 0}.caption{display:block}.caption>span:not(.names){display:none}
.decision{grid-template-columns:1fr}
.row{grid-template-columns:1fr auto;gap:.65rem;padding:.9rem 0}.numbers{grid-row:2;grid-column:1/-1}
.row small{max-width:40ch}legend{font-size:.9rem;padding-right:.5rem}label{padding:.38rem .6rem}
}
@media print{nav,.back{display:none}body{background:white}main{width:100%;padding:0}section,.row{break-inside:avoid}*{print-color-adjust:exact}}
"""


def line(n, peak, unit, second=False):
    return (f'<div class="line{" alt" if second else ""}">'
            f'<span aria-hidden="true" class="track"><i class="bar" style="width:{100*n/peak:.3f}%"></i></span>'
            f'<span class="value">{n:,.3f} {unit}</span></div>')


def row(title,detail,bolt,other,wins=None,scale=1e6,unit="ms"):
    require(bolt["n"]==other["n"]==100,"Expected 100 measured samples per condition")
    label = f'<div><h3>{escape(title)}</h3><small>{escape(detail)}</small></div>'
    rows = []
    for key in ("p50","p95"):
        x,y = bolt[key]/scale,other[key]/scale
        require(min(x,y)>0,"Nonpositive time or memory")
        peak=max(x,y)
        text = "Equal"
        if x!=y:
            text = f'{abs((x/y-1)*100):.1f}% {"less" if x<y else "more"}'
        decision = "" if wins is None else f"<small>{wins} of 100 quicker</small>"
        rows.append(f'<div class="row {key}">{label}<div class="numbers">{line(x,peak,unit)}'
                    f'{line(y,peak,unit,True)}</div><div class="compare">'
                    f'<strong class="{"loss" if x>y else "win"}">{text}</strong>{decision}</div></div>')
    return "".join(rows)


def series(left,right,contents):
    body = "".join(contents)
    for side, name in (("line",left),("line alt",right)):
        tag = f'<div class="{side}">'
        body = body.replace(tag,tag+f'<span class="sr">{escape(name)} </span>')
    return ('<div class="caption"><span>Operation</span><span class="names">'
            f'<b>{escape(left)}</b><b>{escape(right)}</b></span><span>Difference</span></div>'
            + body)


def section(no,title,blurb,left,right,contents,extra=""):
    return (f'<section id="s{no}"><a class="back" href="#top">Back to top</a>'
            f'<h2><span>{no:02d} / {escape(left)} compared with {escape(right)}</span>'
            f'{escape(title)}</h2><p>{escape(blurb)}</p>'
            + series(left,right,contents)+extra+"</section>")


def decision_examples(cases):
    cards=[]
    for title,initial,optimized in (("Group four searches","single","group"),
                                    ("Supply the starting file","read","focus")):
        a,b=cases[initial],cases[optimized]
        before,after=a["body_bytes"],b["body_bytes"]
        require(0<after<before and 0<b["requests"]<a["requests"],"Unexpected example comparison")
        cards.append(f'<article><h3>{title}</h3><p><b>{a["requests"]} → {b["requests"]}</b> requests</p>'
                     f'<p>{before:,} → {after:,} bytes</p><p><strong>{(1-after/before)*100:.1f}% less data</strong>'
                     ' in request bodies</p></article>')
    return ('<section id="s8"><a class="back" href="#top">Back to top</a>'
            '<h2><span>08 / Direct provider · two scripted examples</span>Requests to the model</h2>'
            '<p>Each pair returned the same answer and cited the same bytes in a Python file. '
            'These are individual counts from a local test service. The percentile control applies only to the charts above.</p>'
            '<div class="decision">'+"".join(cards)+'</div><details><summary>What the byte count includes</summary>'
            '<p>The test counts each serialized Responses request, including instructions, context and the action schema. '
            'It excludes headers, replies and sign-in traffic. Bolt reviewed the saved citations after each task. '
            'A real model may choose different actions. These counts cannot predict billed tokens or speed.</p>'
            '</details></section>')


def page(report,host,cli):
    files,q,s,r,f,p = (report[k] for k in ("files","queries","search","read","focus","paired"))
    workloads = [("search","Find one line","61 selected files"),
                 ("reads","Read nine files","99,000 bytes"),("large","Read one file","128 KiB")]
    title,detail = "Find four lines","Four independent literals"
    direct = [row(name,desc,files[k]["bolt"]["wall_ns"],files[k]["codex"]["wall_ns"],
                  files[k]["codex"]["bolt_wins"]) for k,name,desc in workloads]
    direct.insert(1,row(title,detail,q["group"]["wall_ns"],q["codex"]["wall_ns"],q["codex"]["group_wins"]))
    blocks = [section(1,"Direct tool calls",
        "Bolt has opened a sealed selection. The official Codex app-server is running. Search uses a fixed-string ripgrep command through Codex. File reads use native requests pipelined across files. Timings end when the driver has the requested bytes.",
        "Bolt","Codex",direct)]
    bridge = [row(title,detail,s["mcp"],s["native"],s["mcp_wins"])]
    bridge.extend(row(name,desc,r[k]["mcp"],r[k]["native"],r[k]["mcp_wins"]) for k,name,desc in workloads[1:])
    blocks.append(section(2,"Inside the same Codex client",
        "Each pair uses a fresh task on one warm client. The first measurement includes Bolt’s MCP transport. The second uses Codex’s native file tools. The order changes across trials.",
        "Bolt via MCP","Native tools",bridge))
    blocks.append(section(3,"Doing fewer steps",
        "The search compares the same four answers in one request or four. The repair compares two ways to supply the same starting file. Both deliver the same private patch and must pass the same checks.",
        "Grouped or focused","Separate steps",[
        row("Four searches","Tool time",q["group"]["wall_ns"],q["single"]["wall_ns"],q["single"]["group_wins"]),
        row("Investigation","Full local process",q["group"]["process_ns"],q["single"]["process_ns"]),
        row("Focused repair","Start to checked result in client",f["focus"]["task_ns"],f["explicit"]["task_ns"],f["focus_wins"])]))
    tasks = []
    for k,name,desc in workloads+[
            ("repair","Repair one file","One failed edit and a correction"),
            ("repair-wide","Repair with context","61 selected files"),
            ("session","Read both groups","Local JSON Lines"),
            ("mcp","Read both groups","Local MCP transport")]:
        metric = "process_us" if k.startswith("repair") else "process_ns"
        tasks.append(row(name,desc,p[k]["candidate"][metric],p[k]["control"][metric],
                         p[k]["candidate_wins"],1e3 if metric=="process_us" else 1e6))
    blocks.append(section(4,"Whole local tasks",
        "Paired runs of two releases with the same protocol and outputs. Includes startup, source checks, receipt creation and shutdown. The scripted editor uses local text examples without a language guest or inference.",
        "Bolt alpha.6","Bolt alpha.5",tasks))
    memory = []
    for k,name,desc in workloads+[("repair-wide","Repair with context","61 selected files")]:
        metric = "pss_sample_kib" if k.startswith("repair") else "pss_kib"
        memory.append(row(name,desc,p[k]["candidate"][metric],p[k]["control"][metric],scale=1024,unit="MiB"))
    rss=report["residency"]
    categories=[row(label,"After the search",rss["candidate"]["cited"][field],rss["control"]["cited"][field],
                    scale=1024,unit="MiB") for field,label in
                    (("Pss_Anon","Anonymous memory"),("Pss_File","File-backed memory"))]
    detail=('<details open><summary>Where the extra memory resides</summary>'
         '<p>In a separate comparison we sampled each waiting process after it returned one matching line. '
         'Each sample uses the kernel’s PSS breakdown. File-backed pages include mapped executable code and data.</p>'
         +series("Bolt alpha.6","Bolt alpha.5",categories)+'</details>')
    blocks.append(section(5,"Controller memory",
        "Peak sampled Linux proportional set size (PSS) per controller. Sampling may miss short spikes. The external client, guest and model are outside this metric.",
        "Bolt alpha.6","Bolt alpha.5",memory,detail))
    auth = report["login_ns"]
    blocks.append(section(6,"Checking sign-in status",
        "Each CLI starts with its own empty home, no credentials and an empty executable search path. Bolt emits JSON. Codex prints its local signed-out message. No browser opens and neither process starts a model session.",
        "Bolt","Codex",[row("Local status","Fresh process",auth,auth["codex"],auth["wins"])]))
    links=report["connection"]
    blocks.append(section(7,"Discovering tools inside the active thread",
        "Both paths start a fresh Codex app-server and read the same ten files. The first requests the inventory using the active thread ID. The second requests the global inventory before creating a thread. Both wait for unsubscribe acknowledgement.",
        "Thread lookup","Global lookup",[
        row("Startup","Until the connection is ready",links["scoped"]["connect_ns"],
            links["global"]["connect_ns"],links["scoped_wins"]),
        row("Process lifetime","Includes shutdown",links["scoped"]["process_ns"],links["global"]["process_ns"])]))
    exits=links["abnormal_exit_trials"]
    n=len(report["fresh"]["abnormal_exit_trials"])
    warm=sum(len(report[k]["helper_failures"]) for k in ("read","focus","search"))
    caveat = (f"<p><strong>Shutdown observations</strong> · The first fresh-client series recorded {n} abnormal "
              f"helper exits. A separate paired series recorded {len(exits['global'])} after global discovery and "
              f"{len(exits['scoped'])} after thread discovery. The warm series recorded {warm}. Completed samples "
              "are retained. These counts do not establish the cause or prove reliable shutdown.</p>")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Bolt · File tools and task timing</title><style>{CSS}</style></head>
<body><main id="top">
<header><div class="kicker"><b>BOLT / 5.0.0-alpha.6</b> Linux x86-64 · 100 measured pairs</div>
<h1>Bolt and Codex performance</h1>
<p>Shorter bars mean less time or memory. Each row uses its own scale. The percentage compares the first value with the second. Win counts use the individual pairs. <strong>No model generation was timed.</strong></p>
<nav aria-label="Results"><a href="#s1">File tools</a><a href="#s2">Inside Codex</a>
<a href="#s3">Fewer steps</a><a href="#s4">Full tasks</a><a href="#s5">Memory</a><a href="#s6">Sign-in status</a>
<a href="#s7">Client startup</a><a href="#s8">Model requests</a></nav></header>
<fieldset><legend>Statistic</legend>
<input type="radio" name="quantile" id="mid" checked><label for="mid">Median</label>
<input type="radio" name="quantile" id="tail"><label for="tail">95th percentile</label>
{"".join(blocks)}</fieldset>
{decision_examples(report["decisions"])}
<footer><p><strong>Conditions</strong> · {escape(cli)} · Linux {escape(host['kernel'])} · {escape(host['model'])}
· cgroup CPU quota {escape(host['quota'])}. One warm-up per arm, then 100 measured trials. The median and p95 use nearest ranks 50 and 95. Filesystem caches were left in place.</p>
<p>These generated tasks check matching bytes, source references, patch identity and receipts where applicable. They cannot establish subscription access, model quality or a general coding speed advantage. A TypeScript guest run during compilation produced incomplete observations and was withheld. Guest runs are separate from the charts.</p>
{caveat}</footer></main></body></html>
"""


def render():
    _,report = audit()
    with (LAB/"files.jsonl").open(encoding="utf-8") as f:
        info = json.loads(next(f))
    return page(report,info["host"],info["executables"]["codex"]["version"])


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True,help="Fresh HTML path")
    args = parser.parse_args()
    html = render()
    with args.out.open("x",encoding="utf-8",newline="\n") as stream:
        stream.write(html)
