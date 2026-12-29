"""Add the user-local preview alongside the frozen portable release."""

BLOCK = '''        <div class="bash-install">
          <div>
            <h3>macOS &amp; Linux</h3>
            <p>Run this command in Terminal to install or update Bolt.</p>
          </div>
          <a class="bash-get" href="https://github.com/natanelia/bolt-harness/blob/main/install.sh">Inspect script <svg class="ico" aria-hidden="true"><use href="#down"/></svg></a>
          <div class="bash-command"><code id="bash-line">curl -fsSL https://raw.githubusercontent.com/natanelia/bolt-harness/main/install.sh | bash</code><button id="copy-install" type="button" hidden>Copy</button></div>
          <p class="bash-note">Launch with <code>~/.local/bin/bh</code> in your project. No sudo, Node.js or GitHub CLI required.</p>
        </div>
        <p class="support">For macOS 13+ and Linux on x86-64 or ARM64. Downloads are checked against SHA-256. The Mac build is unsigned and unnotarized, so macOS may block it.</p>
        <h3 class="previous">Other downloads · alpha.14</h3>'''
CSS = """
.bash-install { display:grid; grid-template-columns:minmax(0,1fr) auto; align-items:center; gap:20px; margin:32px 0 16px; padding:clamp(18px,3vw,38px); border:1px solid var(--line); border-radius:22px; background:#edf5fa }
.bash-install p { margin-top:6px; font-size:16px; color:#344e63 }
.bash-get,.bash-command button { display:inline-flex; align-items:center; gap:10px; padding:14px 20px; border-radius:30px; background:var(--ink); color:white; font-weight:580 }
.bash-get:hover { background:#194e78 }
.bash-command { grid-column:1/-1; display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px; background:#0c2035; color:#fafcff; border-radius:14px; padding:14px 18px; font-size:clamp(13px,1.08vw,16px); overflow-wrap:anywhere }
.bash-command code { flex:1 1 390px; min-width:0; white-space:normal }
.bash-command button { background:#254662; font-size:14px; padding:9px 16px }
.bash-command button:hover { background:#345c7c }
.bash-install .bash-note { grid-column:1/-1; font-size:15px; margin:0; overflow-wrap:anywhere }
.previous { margin-top:48px }
.previous + .systems { margin-top:22px }
@media (max-width:680px) { .bash-install { grid-template-columns:minmax(0,1fr); gap:14px } .bash-get { justify-self:start } }
"""
COPY = """
(() => {
  const button = document.getElementById("copy-install");
  if (!button || !navigator.clipboard) return;
  button.hidden = false;
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(document.getElementById("bash-line").textContent);
      button.textContent = "Copied";
    } catch {
      button.textContent = "Select text to copy";
    }
    setTimeout(() => {button.textContent = "Copy";}, 2200);
  });
})();
"""


def overlay(items):
    for name, data in items:
        if name == "index.html":
            page = data.decode()
            first = page.index('            <p><strong>On macOS</strong>')
            last = page.index('            <p><strong>Using an archive?', first)
            page = page[:first] + '            <p>On macOS and Linux, use the <a class="inline" href="#download">Bash installer</a> and run <code>~/.local/bin/bh</code> in your project.</p>\n' + page[last:]
            page = page.replace('Unsigned preview · 5.0.0-alpha.14', 'Unsigned preview · alpha.16')
            page = page.replace('data-download>5.0.0-alpha.14', 'data-download>5.0.0-alpha.16')
            page = page.replace('        <p class="intro">Download the preview for macOS, Windows or Linux.</p>', BLOCK)
            if page.count('id="bash-line"') != 1:
                raise ValueError("Missing Bash command")
            data = page.encode()
        elif name == "styles.css":
            data += CSS.encode()
        elif name == "bolt.js":
            data = data.replace(b'if (!device && matches.length) {', b'''if (!device && (os === "macOS" || os === "Linux")) {
    primary.querySelector("span").textContent = "Install Bolt";
  } else if (!device && matches.length) {
    document.getElementById("preview-build").firstChild.textContent = "Unsigned preview \xc2\xb7 alpha.14";''')
            data = data.replace(b'chip.textContent = link.textContent.trim();', b'chip.textContent = link.textContent.trim() + " (alpha.14)";')
            data += COPY.encode()
        yield name, data
