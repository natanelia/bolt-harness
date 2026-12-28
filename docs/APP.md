# Start a chat with Bolt

Bolt is a coding agent for your terminal. It can trace a bug, edit your code and show you what changed.

**This is an unsigned preview.** Check the archive against a trusted copy of `SHA256SUMS`. Respect your operating system’s security warnings. Linux x86-64 has been exercised on a native host. Linux ARM64 and both Windows targets have compatibility checks. The universal Mac build has binary checks only.

## Try it without signing in

1. Extract the archive into a new folder outside your projects. Open a terminal there.
2. On Linux or macOS, run `./bh`. In Windows PowerShell, run `.\bh.exe`.
3. Enter `/read examples/checkout/shop/pricing.py` to select one file.
4. Enter `/view examples/checkout/shop/pricing.py` and look for `invoice_total`. This local preview needs no account or test runner.
5. Press `?` in an empty composer for shortcuts. Press Esc to close them and enter `/exit` to leave.

## Work in your project

Open a terminal in your project and start the extracted executable using its full path. Use `/login` to sign in with ChatGPT. You need an eligible account and an available quota. No Codex CLI is required.

Try asking “Where is the delivery fee calculated? Show me the line.” Then ask for a change in the same chat.

With a model connected, use `/permissions` between requests to choose what Bolt can do. For ordinary work you can just describe the task. Bolt chooses which code to inspect.

| Choice | What happens |
| --- | --- |
| Read only | Inspect eligible project code and answer questions. |
| Trusted | Work in this project and save eligible source changes on supported systems. Changes may be unverified. |
| Sandboxed | Reach across folders, keep edits private and run supported scripts in a disposable offline Linux guest. Use `/review` to inspect the draft and `/base` to return to disk. |
| Full access | Run commands directly as you, including outside the project. Commands can delete files or use the network without further confirmation. |

Only choose access you intend to grant. Sandboxed and Full access are session choices. A cloud model can receive your message, permitted code including untracked files, and tool results. A guest protects local execution. It does not control what you share with a model.

The optional Linux x86-64 guest is a separate download. Without it, Bolt declines guest runs. A successful script alone does not verify a fix. Review the diff and any skipped checks.

## Check the download locally

With Python 3.11 or later, run `python3 -ISB scripts/check_install.py` in the extracted folder. Use `py -3 -ISB .\scripts\check_install.py` in Windows PowerShell. The check exercises the included build and examples in temporary folders. It makes no model requests.

The source ZIP includes full documentation, build scripts and raw measurements. The app archive includes the platform executable identified in `BUILD.json`, examples, local adapters, offline installation checks and license notices.
