# Bolt

**A coding agent for your terminal.** Ask why a test fails, describe a fix and review the diff in the same chat. Bolt finds the relevant code, edits it and runs the checks you’ve authorized. You choose the model and where it can work.

[Start a chat](#start-a-chat) · [Choose a build](#choose-a-build) · [See the measurements](evidence/alpha12/RESULTS.md) · [Release status](docs/STATUS.md)

![Bolt showing a private diff that changes shipping from $5.50 to $6 in a neighboring folder. Neither project was saved.](website/assets/terminal/desktop/draft.svg)

*Sandboxed in Bolt 5.0.0-alpha.14. This terminal capture used scripted model replies. No tests ran.* [Narrow terminal](website/assets/terminal/phone/draft.svg) · [Saved edit](website/assets/terminal/desktop/patch.svg)

## Start a chat

**macOS 13+ and Linux · Apple Silicon, Intel and ARM64**
Install or update Bolt from Terminal.

```bash
curl -fsSL https://raw.githubusercontent.com/natanelia/bolt-harness/main/install.sh | bash
```

Launch `~/.local/bin/bh` in your project, or `bh` if that directory is on your PATH. Type `/login` to choose ChatGPT or Amazon Bedrock. No sudo, Node.js or GitHub CLI required.

[Inspect the installer](install.sh) · [Verification, updates and removal](docs/BASH_INSTALL.md)

This alpha.16 preview is unsigned. Apple notarization is pending and macOS may block launch.

**Portable preview.** [Verify and extract the app for your OS](docs/NATIVE_VALIDATION.md#verify-and-unpack) into a new folder outside your projects. Open a terminal there and run `./bh` on Linux or macOS, or `.\bh.exe` in Windows PowerShell. [Build from source](#choose-a-build)

### Find a bug without signing in

A $30 voucher wipes out the shipping fee on a $24 cart in the bundled checkout. Enter these lines one at a time at the Bolt prompt.

```text
/read examples/checkout/shop/pricing.py
/view examples/checkout/shop/pricing.py
/exit
```

Look at [line 7](examples/checkout/shop/pricing.py#L7). The code adds [$5.50 for shipping](examples/checkout/shop/shipping.py#L7) before applying the voucher. That leaves a **$0** bill. Under the store’s [merchandise-only rule](examples/checkout/shop/pricing.py#L5), the customer owes **$5.50**. The preview runs locally without a model or test runner. [More offline examples](docs/QUICKSTART.md)

### Ask for a fix

Start Bolt in a project folder using the full path to the executable. To try the same bug, use the extracted `examples/checkout` folder as your project.

**Before sending a message**, check the selected model. Even with Sandboxed access, the model can receive your message, recent conversation, permitted source (including untracked code), paths and tool results. Cloud requests can use quota or credits. [Account and data details](docs/CHATGPT.md#what-the-direct-provider-sends)

1. Type `/login` to choose **Amazon Bedrock** or **ChatGPT**. In the alpha.14 preview, you can also type `/bedrock` to [choose your AWS profile](docs/BEDROCK_START.md) or `/openai` to sign in with your ChatGPT plan. AWS charges apply to Bedrock model calls.
2. Enter `/permissions`, type **r** and press Enter for **Read only**. Check the folder and model with `/show`.
3. Ask in plain language.

> Why does a $30 voucher cover shipping on a $24 cart? Show me the calculation.

For a private draft, use `/permissions` again, type **s** and press Enter for **Sandboxed**. Then describe the change.

> In shop/pricing.py, apply vouchers to items only. Keep shipping free when the original subtotal reaches $50.

Use `/review` for the diff and `/why` for the evidence and timing. In [Sandboxed](docs/TERMINAL_GOALS.md#work-across-folders), you can keep editing the draft, set it aside with `/base` or confirm `/export DIR` to write a patch into a new directory outside the affected folders. Your original files stay in place.

### Work across folders

Choose **Sandboxed** to keep your project open and work with source elsewhere on the same computer. Try a request like this.

> Compare @./cart.ts:12 with @../billing/fees.ts:3-7 and draft a fix for the mismatch.

Bolt can send those lines and related source to the model you chose. The originals stay untouched. Use `/find @../billing fee` or `/view ../billing/fees.ts:3-7` to look locally without sending a message. Hidden files, links, sensitive paths and unsupported files are excluded. [How private drafts and isolated runs work](docs/TERMINAL_GOALS.md#work-across-folders)

**Find a file as you type.** In Sandboxed, type `@../billing/` and press Tab. Choose a name with the arrow keys and press Tab to fill in the reference. Check the message before you press Enter. [See what the picker looks like](evidence/alpha14/access/README.md)

## What can Bolt change?

For ordinary ChatGPT or [local model](integrations/local/README.md) chat, choose once when prompted. Bolt selects files and tools as it works. Use `/permissions` between messages to change access.

| Choice | Where Bolt can work | What it can change |
| --- | --- | --- |
| **r · Read only** | Eligible source in this project | Nothing in the project. No project tests or shell commands. |
| **y · Trusted** | This project | Can save eligible existing source files directly on Linux and macOS, **even without tests**. A failed required check blocks the save. |
| **s · Sandboxed** | Eligible source across folders, including `../billing/fees.py` | Private copies only. Supported scripts run in an offline guest. No host commands or direct saves. |
| **f · Full access** | Any folder your OS account can reach | Commands run as you. They can use the network or **change and delete files without another prompt**. No guaranteed undo. |

Read only and Trusted are remembered for the project and model while the account, policy and add-ons still match. `/untrust` revokes saved access. Sandboxed and Full access last for this chat only and are unavailable under a managed policy.

Changing permissions keeps your conversation, sign-in and usage totals. Bolt enforces the new access on the next request. Leaving Sandboxed ends automatic draft reuse. Bolt cannot recall data already sent or guarantee a provider cache hit. [How follow-ups and cache reuse work](docs/TERMINAL_GOALS.md#project-permissions)

**Verified** means the exact revision passed the selected checks. Saving a file or running a script successfully does not establish that. Inspect an **Unverified patch** before relying on it. [How Bolt grades a patch](docs/CONTRACTS.md) · [Trusted saves and recovery](docs/TERMINAL_GOALS.md#direct-changes-in-trusted)

Isolated Python, JavaScript and TypeScript checks require the [separate Linux x86-64 guest](docs/APP.md#optional-guest-for-linux-x86-64). If it’s missing, Bolt stops a required run. Reading, drafting, reviewing and [exact text checks](docs/CONTRACTS.md#exact-text-checks-on-any-platform) work without it.

## Keep working in the terminal

- **Use the keyboard.** Press `?` in an empty prompt for shortcuts, `/` for commands or Ctrl+J for another line. Use normal terminal scrollback. [`/statusline`](docs/TERMINAL_GOALS.md#customize-the-bottom-bar) lets you choose fields such as checks, elapsed time and cache usage.
- **Stay in control.** Chat has no preset time, decision or edit limit. Resource, spending and policy limits still apply. Ctrl+C stops work. `/edit` recalls the request. `/forget` clears chat memory. [Terminal guide](docs/TERMINAL_GOALS.md)
- **Point to code.** Try `Explain @src/cart.py:14-31` in project chat. To narrow access explicitly, use `/read PATH` or `/context DIR` for reading, `/file PATH` or `/scope DIR` for private editing. Selections stay active and take precedence over project access. `/clear` removes them along with selected checks and add-ons. [File tools and limits](docs/FILE_TOOLS.md) · [Project scope](docs/TERMINAL_GOALS.md#scope-and-limits)
- **Keep a chat.** `/session new` saves references to future tasks. Type `/sessions` to list chats, then `/session open 1` to open the first with fresh model context.
- **Pick up earlier work.** `/tasks` lists recent tasks. `/review ID` shows one result. `/resume ID` continues unfinished private work under fresh permissions. [Sessions and branches](docs/SESSIONS.md) · [Local storage](docs/RETENTION.md)

## Connect a model or tool

| Goal | Start here |
| --- | --- |
| Sign in with ChatGPT | `/login status` checks local state. [Profiles, browser sign-in and troubleshooting](docs/CHATGPT.md) |
| Run a local model | Start the [local peer](integrations/local/README.md) separately on Linux or macOS. Select it with `--provider local --local-profile PATH`. |
| Use Amazon Bedrock | Enter `/login bedrock`. Choose your [AWS profile, SSO or a Bedrock API key](docs/BEDROCK_START.md). AWS bills model calls separately. |
| Bring project conventions | Select a reviewed [skill](docs/SKILLS.md) with `/skill PATH`. `/help-level guided` enables extra guidance. [How Bolt adapts](docs/LEARNING.md) |
| Give the agent a reusable lookup | [Extensions](docs/EXTENSIONS.md) name read-only programs. [Code Mode](docs/CODE_MODE.md) combines several lookups in one model turn. [Try all four add-ons](docs/ADDONS.md) |
| Connect other tools | [Use a local MCP tool in Bolt](docs/MCP_CLIENT.md) or [use Bolt from another client](docs/MCP_QUICKSTART.md). [Connect an existing Codex conversation](docs/CODEX.md) |

<details>
<summary>Bedrock setup and billing</summary>

Select an enabled [Converse](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Converse.html) model with named tool choice in a [supported region](src/provider/bedrock.rs). Bolt signs requests with the chosen AWS credentials. You can also paste a Bedrock key into a hidden prompt. Check the account before confirming. The model chooser cannot verify entitlement or cap your AWS bill. Inference profiles can route requests across regions.

Each request can send selected excerpts and tool results to AWS. Each decision requests up to 4,096 output tokens. A lost reply can still incur charges. Check provider usage before retrying. Continuing or forking a Bedrock task requires the original credentials. [Budget and cache accounting](docs/BEDROCK_BUDGET.md)

</details>

## Choose a build

[App downloads and first run](evidence/alpha14/README.md#downloads) · [Linux local model option](evidence/alpha12/downloads/local/README.md)

For the smallest download, choose the `Bolt-5.0.0-alpha.14-preview-app-` archive for your computer. [Check its SHA-256 and extract it](docs/NATIVE_VALIDATION.md#verify-and-unpack) into a new folder outside your projects. Use an independently trusted copy of `SHA256SUMS` and respect your OS security warnings.

| Computer | App archive ending | Tested in this preview |
| --- | --- | --- |
| Linux x86-64 | `linux-x86_64.tar.gz` | Native installation, terminal and isolated project checks |
| Linux ARM64 | `linux-arm64.tar.gz` | Emulated Linux |
| macOS 13+ on Apple Silicon or Intel | `macos-universal.tar.gz` | Both architectures checked in the binary, no native run |
| Windows x64 | `windows-x86_64.zip` | Wine on Linux |
| Windows ARM64 | `windows-arm64.zip` | ARM Wine on emulated Linux |

**Building from source** requires Rust 1.91 or later, Cargo, a C toolchain and a linker. In the repository root, run `cargo build --locked --release --features checkpoint`. Start `./target/release/bh` or `.\target\release\bh.exe` from that same folder. [Build instructions and faster development builds](docs/BUILD.md)

The full developer packages include the source, tests, docs and evidence. In the combined archive use the matching executable under `bin/`, such as `bin/macos-universal/bh` or `bin/windows-x86_64/bh.exe`. The source ZIP has no executable. [Platform checks](evidence/alpha14/README.md#platform-checks) · [Installation checks](docs/BUILD.md#compact-app-downloads)

## For developers

| Task | Reference |
| --- | --- |
| Check readiness | `bh doctor` works offline. [Check an account](docs/CHATGPT.md#test-account-access) · [Probe the guest](docs/RUNNER.md#probe-the-installed-guest) |
| Find a caller or read a large file | `bh files`, `bh search` and `bh read` work without login. [Group searches](docs/FILE_TOOLS.md#ask-several-local-questions-together) · [Keep a revision](docs/FILE_TOOLS.md#keep-a-revision-across-reads) |
| Run a bounded task | `bh ask`, `bh fix`, `bh run --json`. [Task controls](docs/RUNTIME.md) · [Managed policy](docs/POLICY.md) · [Reviewed recipes](docs/RECIPES.md) |
| Check a diff from any editor | `bh check --patch` uses the same checker as `bh fix`. [Check types](docs/CONTRACTS.md#choose-the-check) · [Judge a retained revision](docs/CONTRACTS.md#independently-check-a-retained-private-revision) |
| Review or recover | `bh review`, `bh explain` and `bh recover`. [Receipts and exit codes](docs/CONTRACTS.md#receipt-review-and-cost) · [Export and undo](docs/CONTRACTS.md#publication-preflight) · [Recovery](docs/SESSIONS.md#recovery-guarantees) |
| Build and test | [Quick builds](docs/BUILD.md#during-development) · [Automated tests](docs/BUILD.md#automated-checks) · [LLVM IR](docs/LLVM.md) · [TLA+ and tla-ts](formal/README.md) · [Release checks](docs/RELEASE12_CHECKS.md) |

### What we measured

On one Linux x86-64 host running alpha.12, the default [editable prompt](evidence/alpha12/interactive/README.md) took **0.76 ms** at the median and **1.44 ms** at p95. Median proportional memory was **1,760 KiB**. During 100 competing 500 MiB terminal floods, key-to-echo was **1.06 ms at p95**.

[Search and reading trials](evidence/alpha12/files/README.md) found that four grouped queries took **124.05 ms** at the median on 8,192 files. Codex with four ripgrep workers took **71.06 ms**. Bolt’s optional `/find-all --parallel` took **70.46 ms**, split the 100 pairs evenly with Codex and had a slower p95. For eight excerpts from a 32 MiB file, Bolt took **41.68 ms**, Codex **77.75 ms** and direct `sed` **38.00 ms**.

Replay the [CLI comparison](docs/CLI_LAB12.md) with `./compare.sh --recorded` from a source or developer package on Linux with Python 3.11+. Four clients completed the scripted tasks. Antigravity lacked a matching offline route. This measures client overhead with fixed responses. Live model quality, cost and native performance on other systems remain open.

[Results and limitations](evidence/alpha12/RESULTS.md) · [Interactive charts](website/measurements.html) · [Historical studies](evidence/README.md) · [Product requirements](docs/PRD.md) · [Open work](docs/STATUS.md)
