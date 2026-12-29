"""Generate lightweight HTML at build time. No fetch, chart library or JS needed."""
from pathlib import Path
from chat_study import NAMES, VERSIONS

ROOT = Path(__file__).resolve().parent
CHARTS = {
    "ten": ("Memory for ten open chats", "Combined memory across ten idle terminals · 10 groups per CLI", "MiB"),
    "one": ("Memory for one open chat", "One idle terminal · 10 observations per CLI", "MiB"),
    "start": ("Time to the first prompt", "Warm launches · 100 observations per CLI", "ms"),
}


def plot(key, stats):
    title, subtitle, unit = CHARTS[key]
    ordered = sorted(stats, key=lambda arm: stats[arm][0])
    scale = max(v[0] for v in stats.values())
    bars, ranges = [], []
    for arm in ordered:
        median, low, high = stats[arm]
        bars.append(f'''<li class="row-head {arm}">
          <b>{NAMES[arm]}</b>
          <span class="track" aria-hidden="true"><i style="--size:{100 * median / scale:.5f}%"></i></span>
          <span class="value">{median:,.2f} <small>{unit}</small></span>
        </li>''')
        precision = 3 if f"{low:.2f}" == f"{high:.2f}" else 2
        limits = f"{low:,.{precision}f} – {high:,.{precision}f} {unit}"
        ranges.append(f'<div class="record"><b>{NAMES[arm]}</b><span>{limits}</span></div>')
    return f'''<section class="chart {key}" aria-labelledby="{key}-title">
        <h2 id="{key}-title">{title}</h2>
        <p>{subtitle}</p>
        <ol>{"".join(bars)}</ol>
        <details><summary>Show observed range</summary>{"".join(ranges)}</details>
      </section>'''


def render(template, values):
    frame = template.split('  <script src="measurement-data.js"', 1)[0]
    frame = frame.replace("measurements.css", "terminal-study.css").replace(
        "Compare offline timings and memory for Bolt, Codex, Claude Code, Antigravity and Pi. Explore 100 observations per command and download the raw records.",
        "Compare one chat, ten chats and startup across Bolt, Codex, Claude Code and Pi on Linux.")
    header = template[template.index("</head>"):template.index('    <div class="intro">')]
    header = header[:header.index('        <a href="#compare">')] + '''        <a href="#open-chats">Compare</a>
        <a href="#method">Method</a>
        <a href="history.html">Archive</a>
''' + header[header.index("      </nav>"):]
    page = (ROOT/"terminal-study.html").read_text()
    versions = "".join(f"<dt>{name}</dt><dd>{VERSIONS[key].removeprefix('codex-cli ').split()[0]}</dd>"
                       for key, name in NAMES.items())
    charts = "\n      ".join(plot(k, values[k]) for k in CHARTS)
    return frame + header + page.replace("@CHARTS@", charts).replace("@VERSIONS@", versions)


def archive(template):
    old = template.replace("CLI benchmarks", "Benchmark archive")
    old = old.replace('We measured alpha.12.', 'Historical results from alpha.12 and earlier.')
    old = old.replace('href="index.html#download">Download alpha.14', 'href="measurements.html">Current benchmarks')
    old = old.replace('<section class="method" id="prompt"', '<p class="study"><a class="evidence-link" href="assets/open-chats.txt" download>Download the earlier Bolt-only open-chat samples (alpha.14)</a></p>\n    <section class="method" id="prompt"')
    return old.replace("Find the latest CLI timings", "Find the alpha.12 CLI timings")
