"""Add the independently checked alpha.12 installer without changing the frozen app ZIP."""
import hashlib
from pathlib import Path
import stat

PKG = "Bolt-5.0.0-alpha.12-macos-universal.pkg"
SHA = "674d57cc32228e197450a677add24c3947deefcfdbe80d2c9b39c014871480d8"
PORTABLE = "Bolt-5.0.0-alpha.12-preview-app-macos-universal.tar.gz"

INTRO = """<p><strong>On macOS</strong>, download the <a class="inline" href="#download">universal installer</a>. Check its SHA-256, open the .pkg and follow Apple Installer. Open Terminal in your project and run <code>bh</code>. This preview is unsigned and unnotarized. If macOS blocks it, leave your security settings intact.</p>
            <p><strong>Using an archive?</strong> Extract the download outside your project. Run the extracted <code>bh</code> or <code>bh.exe</code> from your project’s terminal using its full path.</p>
            <p>In Bolt, type <code>/login</code> for ChatGPT, or see <a class="inline" href="#bedrock">Amazon Bedrock setup</a>. Ask a question or describe a change, then choose your project permissions.</p>"""

BEDROCK = '''          <details id="bedrock">
            <summary>How do I use Amazon Bedrock?</summary>
            <p>Choose a model in your AWS account and generate a short-term Bedrock API key. AWS bills your usage separately. Follow the <a class="inline" href="bedrock.html">Bedrock setup guide</a> for Mac Terminal or a secret manager. Keep the key out of chat.</p>
          </details>
'''

CSS = """
#bedrock { scroll-margin-top: 6rem; }
.questions code, .support code { overflow-wrap: anywhere; }
#download .support + .support { margin-top: .75rem; }
.bedrock-guide { max-width: 48rem; padding: 2rem 0 6rem; overflow-wrap: anywhere; }
.bedrock-guide nav { display: flex; align-items: center; justify-content: space-between; }
.bedrock-guide h1 { font-size: clamp(2.5rem, 5vw, 4.25rem); margin: clamp(3rem, 7vw, 6rem) 0 1.2rem; }
.bedrock-guide h2 { font-size: clamp(1.65rem, 3vw, 2.15rem); margin: 2.65rem 0 1rem; }
.bedrock-guide p { color: var(--quiet); font-size: 1.1rem; margin: 1rem 0; line-height: 1.6; }
.bedrock-guide aside { background: #fff1e7; border-radius: 1rem; padding: 1.2rem 1.4rem; margin: 1.6rem 0; }
.bedrock-guide pre { margin: 1.2rem 0; padding: 1.25rem; color: #e8f1fa; background: #101d2b;
  border-radius: .875rem; white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.65; }
.bedrock-guide pre code { color: inherit; font-size: .9rem; background: none; padding: 0; }
"""

JS = """
function showBedrockHelp() {
  if (location.hash === "#bedrock") document.getElementById("bedrock").open = true;
}
showBedrockHelp();
window.addEventListener("hashchange", showBedrockHelp);
"""


def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError("Expected exactly one matching help or download section")
    return text.replace(old, new)


def home(text):
    text = once(text, 'downloads/' + PORTABLE, 'downloads/' + PKG)
    text = once(text, 'download>Apple Silicon &amp; Intel ', 'download>Installer · Apple Silicon &amp; Intel ')
    text = once(text, '<div class="extras">', f'''<div class="extras">
          <a href="downloads/{PORTABLE}" download>Portable Mac archive</a>''')
    text = once(text, '<p class="support">Unsigned preview builds.', '''<p class="support"><strong>Mac installer</strong> · Open the .pkg, then launch <code>bh</code> in Terminal. It installs <code>/usr/local/bin/bh</code> and stops if that command already exists. The package is unnotarized and may be blocked by macOS.</p>
        <p class="support">Unsigned preview builds.''')
    text = once(text, '<p>Download and extract the preview. Open Bolt in your project’s terminal and type <code>/login</code> to sign in with ChatGPT. Ask a question or describe a change in plain language, then choose your project permissions.</p>', INTRO)
    marker = '          <details>\n            <summary>Can I work in two folders at once?'
    return once(text, marker, BEDROCK + marker)


def overlay(items, installer):
    meta = installer.lstat()
    if not stat.S_ISREG(meta.st_mode) or meta.st_size != 7638256 or installer.name != PKG:
        raise ValueError("Expected the released Mac package")
    data = installer.read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA:
        raise ValueError("Installer differs from the verified payload")
    expected = {"index.html", "styles.css", "bolt.js", "downloads/SHA256SUMS"}
    for name, body in items:
        if name in expected:
            expected.remove(name)
            if name == "index.html":
                body = home(body.decode()).encode()
            elif name == "styles.css":
                body = body.rstrip() + CSS.encode()
            elif name == "bolt.js":
                body += JS.encode()
            else:
                if PKG.encode() in body or not body.endswith(b"\n") or PORTABLE.encode() not in body:
                    raise ValueError("Unexpected checksum list")
                body += f"{SHA}  {PKG}\n".encode()
        yield name, body
    if expected:
        raise ValueError("Incomplete app or help page")
    yield "bedrock.html", Path(__file__).with_name("bedrock-template.html").read_bytes()
    yield "downloads/" + PKG, data
