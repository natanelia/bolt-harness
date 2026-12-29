"""Build the current script-only site from the audited alpha.14 snapshot."""
from hashlib import sha256
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent

REPO = "https://github.com/natanelia/bolt-harness"
COMMAND = "curl -fsSL https://raw.githubusercontent.com/natanelia/bolt-harness/main/install.sh | bash"
SAMPLES = "32d61a37e30d0bd7dc976cb96ebbed55f28dd0a7535049d14ed62a15cb7ec449"
BLOCK = f'''        <div class="bash-install">
          <p>Install or update Bolt in Terminal on macOS or Linux.</p>
          <div class="bash-command"><code id="bash-line">{COMMAND}</code><button id="copy-install" type="button" hidden>Copy</button></div>
          <p>In your project, run <code>~/.local/bin/bh</code> and type <code>/login</code>.</p>
        </div>
        <p class="support">macOS 13+ and Linux · x86-64 and ARM64. The Mac preview is unsigned and unnotarized, so macOS may block it.</p>
        <div class="extras">
          <a href="{REPO}/blob/main/install.sh">Inspect script</a>
          <a href="{REPO}/blob/main/docs/BASH_INSTALL.md">Installation guide</a>
          <a href="{REPO}">GitHub</a>
        </div>
'''
CSS = """
.bash-install { display:grid; grid-template-columns:minmax(0,1fr); gap:18px; margin:24px 0 16px; overflow-wrap:anywhere }
.bash-install p { font-size:clamp(16px,1.35vw,21px); color:#344e63 }
.bash-command { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:14px; background:#0c2035; color:#fafcff; border-radius:16px; padding:16px 20px; font-size:clamp(13px,1.08vw,16px) }
.bash-command code { flex:1 1 390px; min-width:0; white-space:normal; user-select:all }
.bash-command button { background:#254662; color:white; font-size:15px; padding:11px 19px; border-radius:30px; font-weight:580 }
.bash-command button:hover { background:#345c7c }
"""
COPY = """
(() => {
  const button = document.getElementById("copy-install");
  const line = document.getElementById("bash-line");
  if (!button || !line || !navigator.clipboard) return;
  button.hidden = false;
  let reset;
  button.addEventListener("click", async () => {
    clearTimeout(reset);
    try {
      await navigator.clipboard.writeText(line.textContent);
      button.textContent = "Copied";
    } catch {
      const range = document.createRange();
      range.selectNodeContents(line);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      button.textContent = "Copy selection";
    }
    reset = setTimeout(() => {button.textContent = "Copy";}, 2000);
  });
})();
"""


def metrics(raw):
    if sha256(raw).hexdigest() != SAMPLES:
        raise ValueError("Review the new open-chat measurements before publication")
    rows = json.loads(raw)["samples"]
    # Use the same nearest-rank medians as the downloadable study.
    memory = sorted(sum(r["ten_kib"]) for r in rows)[49] / 1024
    prompt = sorted(r["prompt_ns"] for r in rows)[49] / 1e6
    return f"{memory:.2f}", f"{prompt:.2f}"


def replace_section(text, start, stop, replacement):
    left = text.index(start)
    return text[:left] + replacement + text[text.index(stop, left):]


def home(page, raw):
    memory, prompt = metrics(raw)
    page = replace_section(page, '<meta name="description"', '<link rel="icon"',
                           '<meta name="description" content="Run coding agents side by side in your terminal. Bolt starts in milliseconds and leaves memory for your editor, tests and builds.">\n  ')
    page = replace_section(page, '        <h1 id="headline">', '        <div class="hero-actions">', f'''        <h1 id="headline">More agents.<br>Less RAM.</h1>
        <p>Bolt is an AI coding harness for your terminal. Fix a bug in one tab while another agent reviews a diff.
          <a class="launch-proof" href="measurements.html#open-chats" aria-label="See Linux startup and memory benchmarks">
            <span><b>{memory} MiB</b>10 idle chats combined</span>
            <span><b>{prompt} ms</b>to first prompt</span>
            <span class="proof-link">Linux medians · alpha.14 <svg class="ico" aria-hidden="true"><use href="#arrow"/></svg></span>
          </a>
        </p>
''')
    page = replace_section(page, '        <p class="label">Recorded performance', '        <a class="jump" href="measurements.html">', f'''        <p class="label">Recorded performance · alpha.14</p>
        <h2 id="speed-heading">Quick to open.<br> Light on memory.</h2>
        <div class="figures">
          <p><b>{memory} <small>MiB</small></b>10 idle chats combined</p>
          <p><b>{prompt} <small>ms</small></b>Time to first prompt</p>
        </div>
        <p class="study-line">Medians from 100 warm trials on Linux x86-64. We timed the first chat, then measured shared memory proportionally across all ten idle chats.</p>
        <a class="jump" href="measurements.html#open-chats">See how we measured <svg class="ico" aria-hidden="true"><use href="#arrow"/></svg></a>
''')
    page = replace_section(page, '            <button id="choose"', '          </div>', '')
    page = page.replace('>Download</a>', '>Install</a>', 1).replace('>Get Bolt</span>', '>Install Bolt</span>')
    page = page.replace('Unsigned preview · 5.0.0-alpha.14<span></span>', 'Unsigned preview · alpha.16')
    page = replace_section(page, '            <p><strong>On macOS</strong>', '            <p>In Bolt, type', '''            <p>Use the <a class="inline" href="#download">install command</a> on macOS or Linux. Open your project in Terminal and run <code>~/.local/bin/bh</code>.</p>
''')
    page = page.replace('data-download>5.0.0-alpha.14', 'data-download>5.0.0-alpha.16')
    return replace_section(page, '        <p class="intro">Download the preview', '      </div>\n    </section>', BLOCK)


def companion(page):
    page = replace_section(page, '        <a class="btn download"', '      </div>\n      <div class="window"', f'''        <a class="btn download" href="{REPO}/tree/main/integrations/local/native">Local setup on GitHub</a>
        <p class="file-info">Linux x86-64 · Separate local launcher</p>
''')
    page = page.replace("All downloads", "Install Bolt")
    page = page.replace("The download includes Bolt 5.0.0-alpha.12 and the 0.3.0 launcher.",
                        "This example used Bolt alpha.12 and the 0.3.0 launcher.")
    page = replace_section(page, "After checking the download,", "</p>",
                           "Follow the local setup guide above. Open a terminal in your project and launch <code>bh-local</code>.")
    return replace_section(page, "This companion currently supports", "</p>",
                           'The local launcher requires Linux x86-64. The <a href="index.html#download">Bolt install script</a> supports macOS and Linux.')


def overlay(items):
    # Delay only the landing page until both it and the audited samples arrive.
    index = None
    samples = (ROOT / "open-chats.txt").read_bytes()
    yield "assets/open-chats.txt", samples
    for name, data in items:
        if name == "index.html":
            index = data.decode()
            continue
        if name == "measurements.html":
            anchor = b'    <section class="method" id="prompt" aria-labelledby="prompt-title" tabindex="-1">'
            study = (ROOT / "open-chats.html").read_bytes()
            if data.count(anchor) != 1 or b'id="open-chats"' in data:
                raise ValueError("Review the benchmark sections")
            data = data.replace(anchor, study + anchor)
            data = data.replace(b"We measured alpha.12.", b"CLI comparison on alpha.12. Open chats on alpha.14.")
            data = data.replace(b"Download alpha.14", b"Install Bolt")
        elif name == "local.html":
            data = companion(data.decode()).encode()
        elif name in ("source.html", "guest.html"):
            data = data.replace(b"All downloads", b"Install Bolt")
        elif name == "styles.css":
            css = replace_section(data.decode(), ".get:has(button", ".play {", "")
            css = replace_section(css, ".systems {", ".support {", "")
            css = css.replace(", .systems h3", "").replace(", .get button:hover", "")
            css = css.replace(", .get button", "").replace(", .get:has(button:not([hidden])) #download-now", "")
            data = (re.sub(r"^  (?:\.systems|\.get button|#platform-list|\.get \.ico\.plat).*\n", "", css, flags=re.M) + (ROOT / "open-chats.css").read_text() + CSS).encode()
        elif name == "bolt.js":
            data = (replace_section(data.decode(), "  // Only real release", "  // Assemble one valid", "") + COPY).encode()
        elif name == "downloads/SHA256SUMS":
            data = b"".join(line for line in data.splitlines(True) if line.rstrip().endswith(
                (b"-source.zip", b"-linux-guest.tar.gz", b"bolt-measurements.zip")))
        elif name.startswith("downloads/") and not re.fullmatch(
                r"downloads/(?:(?:source|guest)-[0-9]+[.]bin|bolt-measurements[.]zip|Bolt-Local-startup[.]jsonl)", name):
            continue
        yield name, data
    if index is None or samples is None:
        raise ValueError("Missing homepage or raw samples")
    yield "index.html", home(index, samples).encode()
