#!/usr/bin/env python3
"""Verify Bolt's saved developer measurements and render a self-contained report."""
import argparse
import contextlib
from html import escape
import io
from pathlib import Path
import statistics

import bench_build as builds
import bench_suites as suites
from package import ROOT, require

AREA = ROOT/"evidence/development/build"
BEFORE = "1f9a1a2df355b77411e3266aaf9926032b6ae437"
AFTER = "77421822c0696d76597a76b4efa5d5d109a14bde"
VIEWS = (("edit", "After an edit"), ("cold", "Empty target"),
         ("repeat", "Unchanged"), ("disk", "Build files"))


def read(area, name, action, arms, leaf, revision=AFTER):
    with contextlib.redirect_stdout(io.StringIO()):
        header, rows = builds.audit(area/f"{name}.jsonl")
    require(header["action"] == action and header["revision"] == revision and header["count"] == 5
            and set(header["arms"]) == set(arms) and header["leaf"] == leaf and header["jobs"] == 4
            and header["host"] == "Linux" and header["arch"] == "x86_64"
            and header["rustc"].startswith("rustc 1.100.1 "), f"Incompatible measurement in {name}")
    output = {}
    for arm in arms:
        initial, repeat, *changed = [r for r in rows if r["arm"] == arm]
        times = [r["wall_ns"]/1e9 for r in changed]
        output[arm] = dict(cold=initial["wall_ns"]/1e9, repeat=repeat["wall_ns"]/1e9,
                           edit=statistics.median(times), raw=times,
                           disk=initial["target_bytes"]/1048576)
    return output


def load(area):
    before = read(area, "unit-before", "unit", ["quick"], builds.LEAF, BEFORE)
    after = read(area, "unit-after", "unit", ["quick"], builds.CORE)
    check = read(area, "controller-check", "check", ["quick", "stock"], builds.CONTROLLER)
    old = read(area, "controller-before", "build", ["quick"], builds.CONTROLLER, BEFORE)
    new = read(area, "controller-after", "build", ["quick"], builds.CONTROLLER)
    with contextlib.redirect_stdout(io.StringIO()):
        _, layout = suites.audit(area/"families.jsonl")
        h, stock = builds.audit(area/"stable.jsonl")
        _, nightly = builds.audit(area/"nightly.jsonl")
    require(len(layout) == 16 and len(layout[0]["passed"]) == 245 and h["count"] == 5,
            "Unexpected control inventory")
    groups = [
        ("Run a focused unit test", "Same one-line change and status assertion, with the quick profile.",
         [("Original package", before["quick"]), ("Core library", after["quick"])]),
        ("Type-check the agent", "Controller diagnostic changed in the split workspace. Cargo check skips final linking.",
         [("Default profile", check["stock"]), ("Quick profile", check["quick"])]),
        ("Build a runnable CLI", "Same agent-only edit, with the quick profile. Checked version, text and source ID.",
         [("Original package", old["quick"]), ("Split workspace", new["quick"])]),
    ]
    return groups, layout, stock, nightly


def label(field, value):
    return f"{value:,.1f} MiB" if field == "disk" else f"{value:.2f} s"


def chart(index, title, description, items):
    rows = []
    for n, (name, measurements) in enumerate(items):
        values = []
        for field, _ in VIEWS:
            value = measurements[field]
            maximum = max(v[field] for _, v in items)
            values.append(f'<div class="metric {field}"><span class="track">'
                          f'<span style="width:{100*value/maximum:.3f}%"></span></span>'
                          f'<b>{label(field, value)}</b></div>')
        rows.append(f'<div class="series color{n}"><span>{escape(name)}</span>{"".join(values)}</div>')
    samples = "".join(f'<tr><th scope="row">{escape(name)}</th>'
                      f'{"".join(f"<td>{x:.3f}</td>" for x in data["raw"])}</tr>' for name, data in items)
    return f"""<section>
        <div class="topic"><span class="n">{index:02}</span>
        <div><h2>{escape(title)}</h2><p>{escape(description)}</p></div></div>
        <div class="plots">{''.join(rows)}
        <details><summary>Five edit times in seconds</summary>
        <div class="scroll"><table><thead><tr><th scope="col">Build</th>
        <th>1</th><th>2</th><th>3</th><th>4</th><th>5</th></tr></thead>
        <tbody>{samples}</tbody></table></div></details></div></section>"""


def med(rows, field, **filters):
    return statistics.median(r[field] for r in rows if all(r[k] == v for k, v in filters.items()))/1e9


def comparison(layout, stock, nightly):
    def entry(name, a, b):
        return f'<tr><th scope="row">{escape(name)}</th><td>{a:.2f} s</td><td>{b:.2f} s</td></tr>'

    costs = "".join(entry(name, *(med(layout, "wall_ns", arm=arm, phase=phase)
                                  for arm in ("individual", "families")))
                    for name, phase in [("First integration compilation", "initial"),
                                        ("One test module changed", "single"),
                                        ("Common helper changed", "common")])
    cache = [med(stock, "wall_ns", arm=a, phase="edit") for a in ("session", "lean")]
    backend = [med(nightly, "wall_ns", arm=a, phase="edit") for a in ("cranelift", "llvm")]
    return f"""<div class="other"><article>
        <h2>245 integration tests</h2>
        <p>Compilation time after building the CLI. Edits show the median of three runs.</p>
        <table><thead><tr><th>Work</th><th>31 targets</th><th>4 suites</th></tr></thead>
        <tbody>{costs}</tbody></table>
        <p>Fewer test executables reduced duplicate work. Changing just the acceptance module took longer.</p>
        </article><article>
        <h2>Where caching helped</h2>
        <p>With debug symbols disabled, keeping the incremental cache reduced a median edit from
        <b>{cache[0]:.2f} s</b> to <b>{cache[1]:.2f} s</b>. Cargo enables incremental development builds by default.</p>
        <p>Changing the local test compiler backend on a single nightly gave similar results.
        Cranelift took <b>{backend[0]:.2f} s</b> and LLVM took <b>{backend[1]:.2f} s</b> at the median.</p>
        <p>Both comparisons use the original test layout and five edits per arm.</p>
        </article></div>"""


STYLE = """
:root{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;color:#142d37;background:#f6f5ef;
    font-variant-numeric:tabular-nums;--faint:#cfd6d2;--muted:#455d62;--sea:#006955;--dark:#122f38}
*{box-sizing:border-box}body{margin:0}main{width:min(1128px,93%);margin:0 auto 3rem}
header,section,.other{border-bottom:1px solid var(--faint)}
header{padding:2.1rem 0 2.4rem;display:grid;gap:2.4rem 1rem;grid-template-columns:1.5fr 1fr}
.byline{grid-column:1/-1;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;
    font:600 .78rem/1.3 ui-monospace,monospace;letter-spacing:.08em;text-transform:uppercase;color:var(--muted)}
.brand{display:flex;align-items:center;gap:9px;color:var(--sea)}svg{display:block;width:26px;height:26px}
h1,h2,p{margin:0}h1{max-width:690px;font-size:clamp(2rem,4.2vw,4.45rem);line-height:1.06;letter-spacing:-.045em}
h2{font-size:1.19rem;line-height:1.25;letter-spacing:-.02em}
p{font-size:.95rem;color:var(--muted);line-height:1.56;margin-top:.57rem;max-width:65ch}b{color:var(--dark)}
header p{align-self:end;max-width:41ch;justify-self:end;font-size:1.03rem}
fieldset{border:0;margin:1.8rem 0 0;padding:0;min-width:0}
legend{font-weight:680;margin:0 0 .7rem}label{display:inline-block;font-size:.94rem;line-height:1.4;
    cursor:pointer;border:1px solid #a4b5b2;border-radius:100px;margin:0 .4rem .5rem 0;padding:.55rem 1.04rem}
input{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
input:checked+label{background:var(--dark);border-color:var(--dark);color:white}
label:hover{border-color:var(--dark);box-shadow:inset 0 0 0 1px var(--dark)}
input:focus-visible+label,summary:focus-visible{outline:3px solid #9e5000;outline-offset:4px}
.note{font-size:.88rem;display:none}.metric{display:none;grid-template-columns:1fr 6.45rem;align-items:center;gap:12px}
section{display:grid;grid-template-columns:minmax(0, 1fr) minmax(0, 1.62fr);gap:clamp(1rem,4.5vw,4rem);
    align-items:start;padding:2rem 0}.topic{display:flex;gap:1.1rem}.topic p{max-width:39ch}
.n{font:600 .8rem/1.9 ui-monospace,monospace;color:var(--sea)}
.series{display:grid;align-items:center;grid-template-columns:9.3rem 1fr;gap:9px;font-size:.91rem;margin-bottom:.9rem}
.metric b{text-align:right;font:600 1rem/1.3 ui-monospace,monospace}
.track{display:block;background:#e2e7e2;height:1.02rem}.track span{display:block;height:100%}
.color0 .track span{background:#7b8f97}.color1 .track span{background:var(--sea)}
.plots{min-width:0}details{margin-top:1rem}summary{cursor:pointer;width:fit-content;font-size:.85rem;
    font-weight:600;color:var(--sea)}.scroll{overflow-x:auto}table{width:100%;border-collapse:collapse;margin-top:1rem}
td,th{font-size:.86rem;padding:.55rem .3rem;border-bottom:1px solid var(--faint);text-align:right;white-space:nowrap}
th:first-child{font-weight:520;text-align:left;white-space:normal}
.other{display:grid;grid-template-columns:1fr 1fr;gap:clamp(1rem,5.5vw,5rem);padding:2rem 0 2.5rem}
article table{margin:1.3rem 0}.other p{margin-top:.85rem}footer{padding-top:2rem}
footer p{max-width:96ch}pre{padding:1.3rem;line-height:1.9;background:var(--dark);color:#defff4;
    font-size:.87rem;overflow:auto}code{font-family:ui-monospace,monospace}
@media(max-width:790px){header,section,.other{grid-template-columns:minmax(0,1fr);gap:1.3rem}
header p{justify-self:start;max-width:60ch}header{padding:1.4rem 0 1.5rem}.topic p{max-width:60ch}.other{gap:2rem}}
@media(max-width:490px){.series{grid-template-columns:1fr;gap:4px;margin-bottom:1rem}label{font-size:.89rem;
    padding:.42rem .84rem}.n{display:none}td,th{font-size:.79rem}.byline{font-size:.68rem}.metric{grid-template-columns:1fr 6.3rem}}
@media print{body{background:white}main{width:100%}section,article{break-inside:avoid}.track span{print-color-adjust:exact}}
""" + "".join(f"#{f}:checked~.plots-list .metric.{f}{{display:grid}}"
               f"#{f}:checked~.plots-list .note.{f}{{display:block}}" for f, _ in VIEWS)


def render(area=AREA):
    groups, layout, stock, nightly = load(area)
    controls = "".join(f'<input type="radio" name="measure" id="{k}"{" checked" if i == 0 else ""}>'
                       f'<label for="{k}">{name}</label>' for i, (k, name) in enumerate(VIEWS))
    charts = "".join(chart(i, *group) for i, group in enumerate(groups, 1))
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Bolt · Rust build times</title><style>{STYLE}</style></head>
<body><main><header>
<div class="byline"><div class="brand"><svg viewBox="0 0 28 28" aria-hidden="true">
<path fill="currentColor" d="M15 1 3 16h9l-1 11L25 10H15z"/></svg>Bolt / Engineering</div>
<span>Linux x86-64 · 25 Dec 2026</span></div>
<h1>What does one<br>Rust edit cost?</h1>
<p>Compare the wait for a focused test, compiler feedback and a runnable copy of Bolt.
Each row includes Cargo startup. Only the first pair runs a test.</p>
</header>
<fieldset><legend>Choose a measurement</legend>{controls}<div class="plots-list">
<p class="note edit">Median of five distinct edits. Each pair has its own scale. Shorter bars mean less time.</p>
<p class="note cold">One build with an empty target and a populated offline registry. Operating system caches could be warm.</p>
<p class="note repeat">One repeat without any source change. Cargo reused the previous artifacts.</p>
<p class="note disk">Logical target directory size after the first build, in MiB. These files include compilation caches. Process memory is separate.</p>
{charts}</div></fieldset>{comparison(layout, stock, nightly)}
<footer><h2>Try the fast path</h2>
<p>From a trusted copy of Bolt, fetch the locked dependencies once. Pick the command that answers your question. Keep the same profile and target directory. If you only need compiler feedback, the default Cargo check profile also works well.
The first command below runs existing editor tests. The timed comparison used a single temporary assertion in the same library.</p>
<pre><code>cargo test --locked --profile quick -p bolt-core --lib editor::
cargo check --locked --profile quick --bin bh
cargo build --locked --profile quick --bin bh</code></pre>
<p>Rust 1.100.1 · Intel Xeon Platinum 8573C · four Cargo jobs · shared Linux host · private memory-backed storage.
The two package layouts are revisions {BEFORE[:7]} and {AFTER[:7]}.
The quick profile preserves debug assertions, overflow checks and local line tables.
Separate builds ran in series. Short trials cannot establish a general speed ratio.
No agent inference, project execution or release optimization was timed here.</p>
</footer></main></body></html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--inputs", type=Path, default=AREA)
    args = parser.parse_args()
    page = render(args.inputs).encode()
    out = args.out or args.inputs/"report.html"
    if args.check:
        require(out.read_bytes() == page, "The build report is stale")
    else:
        out.write_bytes(page)


if __name__ == "__main__":
    main()
