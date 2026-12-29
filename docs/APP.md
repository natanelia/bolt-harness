# Start a chat with NymCode

NymCode is a coding agent for your terminal. It can trace a bug, edit your code and show you what changed.

**This guide is for a locally packaged NymCode build.** Published Bolt archives use the old command. For a checkout, run `bash install.sh` and use `~/.local/bin/nymcode`.

**This is an unsigned preview.** Check the archive against a trusted copy of `SHA256SUMS`. Respect your operating system’s security warnings. The earlier platform checks apply to the original Bolt release.

## Try it without signing in

1. Extract the archive into a new folder outside your projects. Open a terminal there.
2. On Linux or macOS, run `./nymcode`. In Windows PowerShell, run `.\nymcode.exe`.
3. Enter `/read examples/checkout/shop/pricing.py` to select one file.
4. Enter `/view examples/checkout/shop/pricing.py` and look for `invoice_total`. This local preview needs no account or test runner.
5. Press `?` in an empty composer for shortcuts. Press Esc to close them and enter `/exit` to leave.

## Work in your project

Open a terminal in your project and start the extracted executable using its full path. Type `/login` and choose your provider.

- **ChatGPT** opens your browser. You need an eligible plan with quota. NymCode connects directly.
- **Amazon Bedrock** lets you choose an existing AWS profile. You can also type `/login bedrock` directly. NymCode reads the region from your AWS config when available. For SSO or an assumed role, use AWS CLI v2. To use a Bedrock API key, paste it only at the hidden prompt. Pick a model and confirm AWS charges. AWS bills your model calls without a hard dollar cap.

Use `/login status` to check the current selection locally. While connected to Bedrock, `/logout` disconnects NymCode and leaves your AWS files unchanged.

Try asking “Where is the delivery fee calculated? Show me the line.” Then ask for a change in the same chat.

With a model connected, use `/permissions` between requests to choose what NymCode can do. For ordinary work you can just describe the task. NymCode chooses which code to inspect.

| Choice | What happens |
| --- | --- |
| Read only | Inspect eligible project code and answer questions. |
| Trusted | Work in this project and save eligible source changes on supported systems. Changes may be unverified. |
| Sandboxed | Reach across folders, keep edits private and run supported scripts in a disposable offline Linux guest. Use `/review` to inspect the draft and `/base` to return to disk. |
| Full access | Run commands directly as you, including outside the project. Commands can delete files or use the network without further confirmation. |

Read only and Trusted can be remembered for a folder and model. Sandboxed and Full access last for one chat. Changing permissions keeps you signed in. It can end access to a draft. Export a patch first if you want to keep the changes.

Even in Sandboxed, NymCode may read untracked source. It skips hidden folders, links, system paths and recognized sensitive files. These filters cannot detect every secret. A cloud model can receive your message, permitted code and tool results. A guest protects local execution. It does not control what you share with a model.

The optional Linux x86-64 guest is a separate download. Without it, NymCode declines guest runs. A successful script alone does not verify a fix. Review the diff and any skipped checks.

### See what Sandboxed changes

After you connect a model, start NymCode in the extracted `examples/checkout/shop` folder. On Linux, try this before sending a message.

1. Enter `/permissions`, type `s` and press Enter. The bottom bar should say **Sandboxed**.
2. Type `Read @../tests/` and press Tab. Use ↑ and ↓ to select a file. Tab fills its path without sending the message. Clear the draft with Ctrl+U.
3. Try `/find @../tests test_voucher`. The test in the neighboring folder starts on line 7.
4. Enter `/view ../tests/test_checkout.py:7-9`. The test expects 550 cents for shipping.
5. Choose **Read only** with `/permissions` and `r`. Try the same `/view`. NymCode now blocks the path outside `shop`.

These steps stay local. Changing permissions keeps your conversation. It cannot recall information already sent to a model. Sandboxed access ends when you leave the chat.

To have the agent investigate instead, choose Sandboxed and ask “Why does @../tests/test_checkout.py:7-9 fail? Keep shipping separate from the voucher.” With a model connected, this sends the question and permitted code. Use `/review` to see what changed. A draft stays private until you export it. Other programs can edit the originals during a search, so repeat important searches once they finish.

## Check the download locally

With Python 3.11 or later, run `python3 -ISB scripts/check_install.py` in the extracted folder. Use `py -3 -ISB .\scripts\check_install.py` in Windows PowerShell. The check exercises the included build and examples in temporary folders. It makes no model requests.

The source ZIP includes full documentation, build scripts and raw measurements. The app archive includes the platform executable identified in `BUILD.json`, examples, local adapters, offline installation checks and license notices.

## Optional guest for Linux x86-64

The guest runs supported project code offline. It needs a local rootless Docker engine with seccomp, API v1.47 and the Docker CLI in `/usr/local/bin` or `/usr/bin`. WSL is unsupported. The host must support `close_range` with close-on-exec. You can use the rest of NymCode without installing the guest.

From the extracted app directory, run `./nymcode --bare doctor --live`. If the matching guest is already installed, skip to the last step. Otherwise put the Linux guest archive and a trusted `SHA256SUMS` from the same release one level above this directory.

1. Compare the archive with its checksum.

   ```sh
   guest=Bolt-5.0.0-alpha.14-preview-linux-guest.tar.gz
   (cd .. && grep -F "  $guest" SHA256SUMS && sha256sum "$guest")
   ```

   Stop unless there is one manifest entry and all 64 digest digits match.

2. Check the engine. NymCode selects the system socket first, then the local user socket. A rootful engine cannot run this guest profile.

   ```sh
   socket=/var/run/docker.sock
   if [ ! -S "$socket" ]; then socket="/run/user/$(id -u)/docker.sock"; fi
   docker --host="unix://$socket" info --format '{{json .SecurityOptions}}'
   ```

   Continue only if both `name=rootless` and `name=seccomp` appear.

3. Load the verified guest into that engine. Check the reported image against the one shown by NymCode.

   ```sh
   docker --host="unix://$socket" image load -i "../$guest" &&
     ./nymcode --bare doctor --live
   ```

4. Run a bundled example to verify execution. This starts disposable guests and checks a specific repair without sending your code to a model.

   ```sh
   ./nymcode --bare doctor --live --probe-guest tests/fixtures/lanes
   ```

If readiness or the probe fails, leave guest execution disabled. The full guide in `docs/RUNNER.md` in the source ZIP covers prerequisites and diagnostics.
