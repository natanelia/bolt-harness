# Bolt

**An agentic coding harness with direct ChatGPT sign-in** · Rust CLI · `bh` · 5.0.0-alpha.10 (unsigned preview)

[Start with the app](docs/APP.md) · [What was measured](evidence/alpha10/RESULTS.md) · [Supported platforms](docs/NATIVE_VALIDATION.md)

**[Start a chat](docs/TERMINAL_GOALS.md)**. Open `bh` in a project and type what you need. One prompt handles questions and changes. Choose **Read only**, **Trusted**, **Sandboxed** or **Full access**. Use `/permissions` between messages. Trusted can save project changes. [Sandboxed](docs/TERMINAL_GOALS.md#work-across-folders) can inspect code across folders, edit private copies and run supported scripts in an offline guest. Full access can run commands as you in any folder, including commands that use the network or delete files. Use `/untrust` to forget the project. Type `/` for commands, `?` for shortcuts or [`/statusline`](docs/TERMINAL_GOALS.md#customize-the-bottom-bar) to choose what stays under the composer.

Chat starts with **No task limit**. Choose a deadline or decision and edit limits when you need them. Managed restrictions, resource and spending controls still apply. Press **Ctrl+C** to stop.

Give Bolt a task, a set of files and a way to check the result. The agent inspects the selected code, proposes a private edit and sees what failed. It can use that evidence to revise the patch. Bolt stops when the selected checks pass or a limit is reached. You get the diff, the evidence and the open risks. Direct project edits update working files. The Git index and refs stay in place.

**[Try Bolt offline](docs/QUICKSTART.md)** — Find a checkout bug, call a reviewed extension and inspect the exact calculation. The examples work from an extracted package without signing in or running project code. Run `./bh tui --bare --base examples/checkout` for the [interactive terminal tour](docs/QUICKSTART.md#try-the-terminal-ui). [Investigate the shipping bug](docs/FIRST_AGENT.md) with two files and an answer you can verify by hand. The guide includes an optional [ChatGPT session](#sign-in-with-chatgpt).

Start with [known files](docs/FILE_TOOLS.md#start-with-known-files) using `--focus PATH,PATH` or [exact lines](docs/FILE_TOOLS.md#start-at-known-lines) using `--focus PATH:START-END`. Include up to eight approved files or exact ranges before the first decision. If you only know a symbol or error message, use [`--focus-query TEXT`](docs/FILE_TOOLS.md#start-with-a-known-symbol-or-message) to search before that decision. The agent can [search for up to four literals together](docs/FILE_TOOLS.md) and use a unique short line to cite an answer or edit an approved file. It can also [inspect up to eight known line ranges](docs/FILE_TOOLS.md#read-known-lines-together) across several files in one decision. Attached clients can also read groups of files during investigations.

[Explore the recorded benchmarks](website/measurements.html) or replay the [alpha.10 comparison](docs/CLI_LAB10.md) of Bolt, Codex, Claude Code, Antigravity and Pi with `./compare.sh --recorded`. The replay starts no clients. Choose `--recorded-alpha9`, `--recorded-alpha8` or `--recorded-alpha7` for an earlier study. For a fresh [Linux diagnostic](docs/FILE_TOOLS.md#run-the-short-diagnostic-without-a-client), run `./compare.sh` for Bolt alone or add `--codex` for paired measurements.

Use `bh doctor` to identify your build and [install the matching guest](docs/RUNNER.md) before running project code. With the checkpoint profile, each Linux x86-64 project check starts in a fresh guest restored from an input-free checkpoint.

A trusted launcher can narrow access with [managed policy](docs/POLICY.md). Use `--bare` to exclude implicit account selection and external CLI discovery.

Type `/tools` in chat to list selected add-ons and `/show` to review your ChatGPT profile alias and model. [Code Mode](docs/CODE_MODE.md) and extensions can search up to four literals together. Bolt checks every function before listing an extension pack. Ctrl-C now takes precedence when a JSON reader stalls, fixing [an exit status mismatch in alpha.8](evidence/alpha8/terminal/README.md#when-the-client-stops-reading). If a client misses the final event, check `bh review TASK` or `bh recover TASK` before continuing.

## Readiness

`bh doctor` runs offline. `bh doctor --live` checks the local login record and installed guest configuration. Pick a single explicit probe for stronger evidence.

| Command | What it establishes |
| --- | --- |
| `bh doctor --live --probe-chatgpt default` | Catalog access for the selected account, with no prompt or project bytes. Session refresh may occur. Inference access and quota remain unknown. |
| `bh doctor --live --probe-local /path/to/profile.json` | Authentication of the configured local model socket without loading a model or requesting inference. |
| `bh doctor --live --probe-guest tests/fixtures/lanes` | The [exact bundled repair](docs/RUNNER.md#probe-the-installed-guest) passed a baseline and a candidate check in the selected guest. Only a verified receipt establishes that outcome. |

## Try all four agent tools

[Trace a checkout bug from a voucher rule to a checked patch](docs/ADDONS.md). The walkthrough combines a skill, a named extension, Code Mode and an MCP service. The first example uses a scripted local model on Linux or macOS. It needs no account or guest. Run this from an extracted single-platform package with Python 3.11 or later.

```sh
python3 -EsB scripts/check_agent_addons.py ./bh
```

The [recorded repair](evidence/alpha10/offline/repair.json) goes further. It reproduces a failing assertion, edits the private copy and independently checks the exported patch.

## Agent skills

Attach a reviewed [SKILL.md](docs/SKILLS.md) as advisory instructions with `--skill PATH` on `ask`, `fix`, `run` or `chat`. Preview the selection offline with `bh skills --base project --skill /path/to/SKILL.md`. Use `/skill PATH`, `/skills` and `/skills clear` in the terminal. Select files outside the project. Bolt checks the content again before each turn. Skills cannot add grants or change the checker.

## Code Mode and extensions

A [Code Mode](docs/CODE_MODE.md) program can follow a search hit to its exact source without a second model request. Run it locally with `bh code` or select `--code-mode` on an agent task. [Extension packs](docs/EXTENSIONS.md) give reviewed read-only programs a name. Select a pack with `--extension FILE` independently of freeform programs.

```sh
./bh code --base examples/checkout --read shop/pricing.py \
  --extension examples/addons/source.json \
  --call source.definition --input '{"query":"def invoice_total"}'
```

Use the optional [review kit](integrations/addons/review-tools/README.md) to compare a calculation with its test in one named tool call. It includes a selectable skill and a short offline check for Linux. The alpha.9 package includes it under `integrations/addons/review-tools/`.

## MCP client and server

- **Use a tool in Bolt.** [Connect a reviewed local service](docs/MCP_CLIENT.md) with `--mcp-server PROFILE.json` and a trusted launcher on Linux or macOS. The agent can make one approved read-only call directly or from Code Mode. To use your own short rule or specification, try the [local reference launcher](integrations/addons/library/README.md).
- **Use Bolt in another CLI.** [Connect Codex, Claude Code, Pi or Antigravity](docs/MCP_QUICKSTART.md) to `bh mcp` over standard input and output. [Try a file from your own project](docs/MCP_QUICKSTART.md#check-one-file-before-you-register) before changing any client profile. From an extracted Linux or macOS package, `python3 -IS integrations/mcp/checkout.py ./bh` checks the complete exchange without changing your client profile. [PowerShell instructions](docs/MCP_QUICKSTART.md#try-it-without-changing-a-client-profile) are included.

Try the included handbook on Linux or macOS with Python 3.10+ and no account. The script launches a local MCP service, compares its policy with two cited checkout spans and removes its temporary session.

```sh
python3 -IS integrations/addons/handbook.py ./bh
```

## Interactive terminal

Run a source build of `bh` in a terminal or start with `bh chat --context src`. The editor uses normal terminal scrollback. It redraws up to six draft rows, updates changed lines in place and writes ordinary typing directly when it fits the current row. Start with `/help` for commands and `/show` for current permissions. Select files with `/read PATH` or `/file PATH`. Choose a named code directory such as `/context src` for inspection or `/scope src` for private edits. A directory can contain spaces. Use `/glob PATTERN` to filter code trees by path. Repeating a grant is safe. Use `/clear` before replacing an overlapping tree. Browse approved names with [`/files` and `/more`](docs/FILE_TOOLS.md#find-a-file-by-name). Use `/find literal` and `/view PATH` for local-only exploration. No model is called until you submit an investigation or repair. Bare requests are read-only investigations. Use `/fix GOAL` for private edits. Choose the acceptance source at startup or in chat. Each submission has its own task budget.

To try the bundled repair, start in the single-platform package root. After [signing in](docs/CHATGPT.md) and [setting up the Linux x86-64 guest](docs/RUNNER.md), run `./bh chat --base examples/checkout`. You can use `/view` with an approved file offline. Submitting `/fix` sends the selected context to your provider.

```text
/scope shop
/test tests/test_checkout.py
/checks
/fix Preserve shipping charges when applying a voucher
/review
/preview
```

Use `/delete PATH` for [private removal of one named file](docs/CONTRACTS.md#private-file-removal). Use `/contract PATH` for JSON examples in place of a test file. A test accepts up to three distinct `/regression PATH` selections. Use [`/fail-fast retry`](docs/CONTRACTS.md) to try a failed regression first on the next edit. Every accepted patch must pass the full group. Each future repair freezes the selected inputs again. Selection itself runs no project code. `/checks clear` removes the acceptance selection and `/clear` also clears source grants, focus and branch selection. A repair without checks can only produce an unverified proposal. `/preview` is a read-only preflight on a verified private result. For an offline terminal exercise with no account, run `python3 scripts/check_chat_repair.py /path/to/bh` on a Unix host with private local sockets.

When a contract is missing one expected result, use [`/witness` and `/expect JSON`](docs/CONTRACTS.md#answer-one-missing-expectation). A local example shows how `bh check` uses the same answer without a model or guest.

Enter submits. Ctrl+J or Alt+Enter inserts a newline. Use arrow keys, Home, End, Ctrl+W and Ctrl+U to edit. Failed requests stay editable. If Bolt needs a selection before starting, set it and use `/edit` to recover the goal. The last submitted goal stays in memory until `/forget` or exit. Ctrl+C or `/stop` cancels active work. `/review` shows the latest task and `/why` shows its trace. Use `/exit` or Ctrl+D to leave. `bh chat --print` uses plain, line-oriented input and output. Use `/edit` to append to the previous request. For automation, use `bh run --json`.

For a large tree, try `/context src` and `/find-all ["shippingRate","applyVoucher"]`. Use `/pick matches` to select the matching lines from a complete search. Use [`/pick src/cart.ts:47-64,src/tax.ts:9`](docs/FILE_TOOLS.md#pick-files-for-the-agent) to preview those lines and replace the tree selection with just those two files. Bolt checks both whole-file revisions on the next task. `/show` displays the resulting permissions.

Use [`/accept`, `/revise` or `/reject`](docs/CONTRACTS.md#receipt-review-and-cost) to record a local decision about the displayed patch. Append a full task ID to choose an earlier patch. The command shows the diff and asks for a fresh confirmation. This keeps your decision separate from the check result.

After reviewing a verified patch, [`/export DIR`](docs/SESSIONS.md#export-a-reviewed-patch-in-chat) confirms a new directory outside the project. The inert package includes the inverse patch.

### Reopen a session

Use `bh chat --session new` to keep a [private list of task references](docs/SESSIONS.md). Find its ID with `bh sessions` or `/sessions`, then reopen it from the same project with `bh chat --session ID`. Use `/session` for recent turns and `/review` for the last task. Files, checks, prior prompts and model context are never selected from the checkpoint. A damaged or unresolved last task blocks the next turn. The latest task stays on recovery hold until another turn or explicit checkpoint removal.

To carry a location from an investigation into the next repair, use [`/follow`](docs/SESSIONS.md#follow-a-cited-location) after an answered `/ask`. Bolt reopens the cited lines with your current file selection. The earlier prompt, answer and permissions stay behind.

### See why Bolt offered help

Use `/help-level guided` in the terminal or `--help-level guided` on a task for one next-turn hint per failure class. `minimal` keeps the required errors, exact conflicts and checks. `auto` starts there until a rule has supporting results. `/show` reports the current setting. `/why` or `bh explain TASK_ID` shows the trigger, revision, decision and incremental context bytes. Optional help cannot grant permissions, schedule a call, add a retry or drop a check. Provider token and price impact remain unknown.

## Local search and large reads

```sh
bh files --context src --glob '*.ts'
bh search --context src "removeLane" "connections" "savedMap"
bh search --context src --glob 'src/**/graph*.ts' "removeLane"
bh search --read src/view.ts "label" --json
bh read src/view.ts --line 12 --bytes 2048
bh read src/large.py --lines 7,400-405,9000 --json
bh read src/large.py --offset 65536 --bytes 32768 --json
```

Use these for local investigation without sign-in, model calls, project execution or saved history. A single approved file or directory in chat also enables the larger read path for `/find` and `/view`. Private revisions continue to use the sealed workspace.

For [several known locations](docs/FILE_TOOLS.md#read-distant-lines-without-a-model), use `--lines 7,400-405,9000` or `/view PATH:7,400-405,9000`. All excerpts share one read limit, a full-file scan and a fresh comparison. In chat, run [`/view PATH` and then `/more`](docs/FILE_TOOLS.md#continue-through-a-large-file) for each following 12 KiB page. Each page ends on a UTF-8 boundary. Bolt checks the full file identity again, including bytes beyond the page. For multi-file workspaces and retained patches it also checks the selection and private revision. A changed selection, new task, branch switch or `/forget` discards the cursor. It holds no source bytes and cannot grant access.

Search checks up to eight distinct UTF-8 literals in one scan. Counts are case sensitive, single-line and non-overlapping per literal. Each query gets eight example hits with one-based lines and zero-based byte offsets. Read pages end at character boundaries.

To continue a JSON read, pass the prior `result.page.next_offset` as `--offset` and the full `result.revision` as `--expected-revision`. This also lets you search the same file or repeat a directory search with different literals. A mismatched selection returns `stale` (exit 5) without releasing results. A directory revision covers the selected tree, so it cannot identify an individual file.

The controller screens each complete file before releasing a page, so a later secret can block an earlier excerpt. Both commands reopen the full selection for a second content and membership pass. The result describes a rechecked live view. Concurrent writers can still prevent a point-in-time guarantee.

Each local input can reach 1 GiB, with 4 GiB total, 250,000 directory entries and a 1 MiB active name budget. The same code extensions and directory exclusions apply as in task selection. Unexpected links, special files, suspicious contents or insufficient capacity stop the operation. For edits or project checks, narrow the selection to the smaller task limits.

### Carry a reviewed scan into a repair

A search for missing callers depends on every eligible file in the selected tree. Use the full `result.revision` when you want the task to stop if that view has changed. These flags are optional on `ask`, `fix`, `run` and `check`. They apply to tasks started in `chat` as well.

```sh
bh search --context src 'oldName' --json
bh read src/view.ts --json
bh fix "Rename the label" --scope src --contract ../labels.json \
  --expect-tree "src=$TREE_REVISION" --expect-read "src/view.ts=$FILE_REVISION"
```

Set `TREE_REVISION` and `FILE_REVISION` from the respective results you reviewed. Use up to eight distinct paths. Each must already be selected. A tree needs the exact directory grant. The checker hashes the sealed contents in scan order, compares path identities, modes and tree membership and rechecks the working view. A mismatch stops before a model, guest, journal or private edit starts. The plan and receipt list `matched_scans`. They describe the match at capture time. A later task must supply its own conditions.

In chat, run `/require` after `/view` or `/find` on one live source grant. A view requires the file. A directory search requires the entire selected tree, even when it found no matches. `/show` lists these conditions. They persist for tasks in this chat until `/require clear` or `/clear`. Neither command removes startup conditions. A later scan cannot replace a required revision silently. This shortcut holds a path and full revision, grants no additional rights and cannot turn a private patch into a working-view requirement.

## Sign in with ChatGPT

In an extracted [single-platform package](#choose-a-build), run these commands in your terminal. In PowerShell replace `./bh` with `.\bh.exe`. Bolt talks directly to OpenAI. You need only `bh` and a browser for sign-in. No Codex CLI, API key, MCP setup or copied token is required.

```sh
./bh login
./bh login status
./bh models
```

Choose your ChatGPT account and workspace in the browser. Review the plan permission before accepting. `bh login status` reads local metadata only. `bh models` asks OpenAI for the visible model IDs. Use `--model ID` on an investigation or repair to select one. Eligible requests can consume your [ChatGPT plan or credits](https://chatgpt.com/settings/usage). Availability depends on the account and workspace.

Bolt keeps its own encrypted profile. It uses the operating system’s credential store where available. On Linux without a desktop key store, create a local vault passphrase when prompted. Keep this separate from your account password. Use `bh logout` to end the session. See [direct sign-in, SSH and troubleshooting](docs/CHATGPT.md) for additional profiles, `--no-browser` and consent recovery.

## Local model preview

On Linux and macOS, `--provider local --local-profile /private/peer/profile.json` selects an authenticated, operator-started model peer. See the [reference peer and offline exercise](integrations/local/README.md). No automatic downloads, socket discovery or network fallback. The Unix fixture is tested on Linux. Native Apple Silicon validation remains open.

## Amazon Bedrock preview

Bolt includes Bedrock. To build from source, use `cargo build --locked --release`. ChatGPT remains the default. Bedrock works independently of ChatGPT sign-in.

Provide a short-lived [Amazon Bedrock API key](https://docs.aws.amazon.com/bedrock/latest/userguide/api-keys.html) through the process environment variable `AWS_BEARER_TOKEN_BEDROCK`. Use a trusted secret manager and restrict the key to the intended model. Keep it out of command arguments, source files and shell history. Bolt does not read AWS profiles, sign requests with IAM credentials or consult endpoint overrides. It cannot identify the AWS account behind a key.

Choose an enabled model that supports [Converse](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Converse.html) with a named tool choice. Replace `MODEL_ID` with its model or inference profile ID. This example authorizes **billable** inference.

```sh
bh ask "Which amount does the voucher reduce?" --base examples/checkout \
  --read shop/pricing.py --focus shop/pricing.py \
  --provider bedrock --region us-east-1 --model MODEL_ID --allow-metered --max-decisions 2
```

The same flags work on `fix` and `run`. Each decision sends the goal, selected paths, available excerpts and check summaries to the regional AWS Bedrock Runtime endpoint. Selected skill bodies, tool descriptions and results from extensions, Code Mode or MCP can also be sent. In chat, check `/show` and `/addons` before you submit. `/addons clear` removes those selections for future tasks. An inference profile can route across regions. The [region allowlist](src/provider/bedrock.rs) covers selected commercial regions. Model access and feature support depend on AWS.

`--allow-metered` applies to this task only. Each call requests at most 4,096 output tokens. There is **no dollar cap**. The receipt records the region, model, attempted calls and reported tokens. A lost response can still incur charges. Bolt retains an unresolved effect and stops without retrying. Check AWS usage before starting another task.

Bedrock continuations and forks require the **same key**. Bolt checks a private task-specific tag before restoring a patch and at client creation. A rotated key, missing key or older task without a tag requires a fresh task. You can still review a saved patch and use the independent checker offline.

For shared estimate limits across tasks and branches, supply an external [Bedrock budget sheet](docs/BEDROCK_BUDGET.md) with `--bedrock-budget FILE`. Inspect outstanding reservations using `bh budget ID`. The limit applies to estimates based on your rates.

To test the integration offline, run the following from the source checkout on a machine with loopback sockets. The fixture uses a fake key and a test-only HTTP server. It exercises a checked private repair, denied access, an unresolved request and durable replay.

```sh
cargo test --locked --bin bh -- --ignored --exact provider::bedrock::tests::converse_and_replay
```

Linux release builds group provider functions into a separate executable section so the OS can page them in on demand. Local search still uses a single executable. No sidecar, runtime plugin or background connection is required. Other targets use the native linker layout.

## Run an investigation or repair

The default `--provider chatgpt` can use subscription quota for each decision. Try these inside your own project. The examples assume a `shop` package and a Python test file.

```sh
bh ask "Where do we calculate the shipping charge?" --context shop

bh fix "Apply vouchers to merchandise only" \
  --file shop/pricing.py --read shop/shipping.py \
  --focus 'shop/pricing.py,shop/shipping.py' \
  --test tests/test_checkout.py --max-decisions 8 --max-edits 3

bh tasks
bh review TASK_ID
bh explain TASK_ID
bh apply TASK_ID --preview
bh export TASK_ID --out /absolute/path/to/new-review-folder
bh verify-export TASK_ID --dir /absolute/path/to/new-review-folder
```

Replace `TASK_ID` with the 32-character ID from the result. [Publication preflight](docs/CONTRACTS.md#publication-preflight) shows the behavior, diff, current preimages and protected inputs. `bh apply TASK_ID` without an explicit preview or export request stops because exclusive checkout access is unavailable.

The export destination must be new and outside the project. It contains `change.patch`, `base.json`, `receipt.json` and a final `COMPLETE` marker. A missing marker means incomplete. For a verified patch, add `--with-undo` to also receive `candidate.json`, `undo.patch` and `undo.json`. After someone installs the exact patch separately, `bh undo TASK_ID --out ABSOLUTE_NEW_DIR` can prepare the [inverse for review](docs/CONTRACTS.md#inverse-patches). It stops on a changed neighbor or a different postimage. Bolt does not modify the checkout, commit or push.

If the required test fails, the model receives the exact assertion and bounded fresh excerpts for the changed files. If no test or contract is supplied, the result is an **unverified proposal**. Use `bh export TASK_ID --unverified --out ABSOLUTE_NEW_DIR` only after reviewing a partial patch. Confirmed failures cannot be exported.

### Continue an unfinished proposal

```sh
bh fix "Keep vouchers separate from shipping, including an oversized voucher" \
  --from TASK_ID --file shop/pricing.py --read shop/shipping.py \
  --test tests/test_checkout.py
```

Repeat the original scope, provider and checks. This creates a child task with its own goal and budget. Restoring the patch takes one edit. Bolt reruns the baseline and candidate checks. It carries no old handles, prompts, grants or check results forward. You can add a contract to an unchecked proposal if its selected inputs remain identical. A previously failed revision that now passes unchanged is treated as inconsistent evidence. The original task remains available.

### Branch or rewind

A human-accepted recipe can become a [local suggestion](docs/LEARNING.md). Use `bh learn propose`, `bh learn compare` and `bh learn revert` to study or remove it. This never activates a global rule.

Use [reviewed import redirects](docs/RECIPES.md) for a deterministic migration with no model turns. `bh recipe imports --old pkg.v1 --new pkg.v2 --scope src --contract ../cases.json --diff` previews the complete private edit before any checks run.

Add `--explain-change` to `fix` or `run` when the delivery needs an explanation. A passing patch is retained immediately. Further edits stop and the remaining decisions can inspect it and cite a changed file. If the budget expires, a new `--from` continuation must retain that requirement. The explanation remains subject to review. Use `--fork` with a named new goal and its own limits for residual risk.

`bh explain TASK_ID` shows each recorded obligation and its evidence. A file read survives an unrelated private edit. A search over all selected files depends on the entire selection, including when nothing matched. Changed spans expire, and a standalone model sees refreshed handles for unchanged files. Checks always bind the complete private revision. A passing example establishes only that example. The developer decides whether the result addresses the goal. Use `--json` for individual evidence digests and scope.

Use `bh explain TASK_ID --json` to inspect the recorded dependency chain. `critical_path.dependent_work_us` sums the longest chain of dependent operation durations. `outside_path_us` is measured elapsed time less that chain. It includes gaps, durability work and other time outside recorded operations. Attached client wait can include both human and model time. First-byte, QEMU and worker intervals overlap their parent operations. No speedup follows just from adding them together. An unknown provider charge is JSON null. See the [timing and memory counters](docs/RUNTIME.md) for scope and sampling limits.

`bh revisions TASK_ID` lists retained patches. Inspect an earlier diff with `bh revisions TASK_ID --at r1`. Use `--fork TASK_ID --at r1` with a new fix or run to branch at that patch. A fork requires a fresh decision even if the seed passes its old checks. An ordinary `--from` continuation can finish mechanically when the supplied contract settles the original task.

To investigate a newly reported risk, supply a separate extended contract with `--fork`. Keep all existing cases and append the new development examples. Bolt checks both the source and the restored patch against the expanded list before it asks for a decision. See [repair under additional checks](docs/CONTRACTS.md#repair-under-additional-checks).

For a one-off investigation use `bh ask "Where is the label?" --read src/view.ts --provider session --no-history`. Bolt emits the answer and its scope to the attached client without opening private state. The client controls its own logging and billing. Local `files`, `search`, `read` and `witness` commands also work without a journal. Other modes reject `--no-history` before dispatch because they require durable recovery or credentials.

Manage private storage with `bh gc` for a preview and `bh pin TASK_ID` to protect a task. Use `bh gc --task TASK_ID --forget` to preview early removal. [Retention and holds](docs/RETENTION.md) describes the separate confirmation step and limits.

Inspect an interrupted task with `bh recover TASK_ID`. It replays control records locally, without executing actions. Use `--after N` with the returned `through` number for the next 32 records. The journal sequence differs from the JSON stream sequence. Each page reports the last intact revision and outstanding effect even when the associated event is outside the page. Incomplete, truncated or corrupt state and unconfirmed effects return exit 6. A successful historical lookup establishes no current verification. Retain the original state for reconciliation. A disappeared writer can still have spent money.

In chat, use `/history [ID]`, `/resume ID`, `/fork ID` or `/rewind ID r1`. After selection, `/view` and `/find` read that private revision. `/fix` creates a new child under a fresh budget. `/ask` still investigates the working selection. Use `/base` to return to the working view. Repeat the original permissions and checks. No old approval or handle is restored. An unresolved effect or a damaged journal blocks reuse.

### Check an existing diff without a model

With the [Linux execution profile](docs/RUNNER.md) installed, try the included Python project from the package directory.

```sh
bh check --base examples/checkout --scope shop \
  --test tests/test_checkout.py \
  --patch evidence/first-session/checkout-patch/change.patch
```

Use `--expected-revision FULL_CANDIDATE_ID` to require the reviewed candidate. A change to the selected sources or the acceptance contract invalidates the previous claim. Use [acceptance contracts](docs/CONTRACTS.md) for independent input/output examples or portable literal checks.

## Connect an existing Codex conversation (optional)

1. Choose the executable for your platform below. Run `bh doctor` to see what works locally. No sign-in probe, inference or project code runs.
2. Point Codex at [the Bolt skill](integrations/codex/bolt/SKILL.md) and the trusted executable. Use your project’s actual paths in a request like this.

> Use the Bolt skill in this conversation. In my store project, fix vouchers incorrectly discounting shipping. You can edit shop/pricing.py privately and read shop/shipping.py. Run tests/test_checkout.py. Show me the failing case, the diff and anything still uncertain. Leave the checkout alone.

The current conversation can provide decisions through local MCP tools or the JSON Lines session protocol. You do not need to copy credentials into Bolt. [Connect Codex](docs/CODEX.md) covers both methods and the optional CLI adapter.

## Choose a build

Developing Bolt from source? Use `cargo check --locked --bin bh` for compiler feedback or `cargo build --locked --profile quick --bin bh` for a runnable CLI. Use `cargo test --locked --profile quick -p bolt-core --lib` for the editor, source screening and model context tests. Reuse the same target directory. If you already use the `quick` profile, pass `--profile quick` to `cargo check` too. See [development builds and focused tests](docs/BUILD.md#during-development) and [measured Rust build times](evidence/development/build/README.md).

In the all-platform archive, executables are under `bin/`. A single-platform package has `bh` or `bh.exe` at its root. Use `./bh` on Unix or `.\bh.exe` in PowerShell when the folder is outside your PATH. Keep the executable and private state outside the checkout you are inspecting. The source archive contains no executable build.

| Platform | All-platform archive | Evidence for this alpha |
| --- | --- | --- |
| Linux x86-64 | `bin/linux-x86_64/bh` | Native CLI and isolated Python, JavaScript and TypeScript checks |
| Linux ARM64 | `bin/linux-arm64/bh` | CLI exercised in emulated ARM Linux |
| macOS 13+ on Apple Silicon or Intel | `bin/macos-universal/bh` | Both slices cross-compiled. Mach-O metadata and ARM code pages inspected. No native Mac run |
| Windows x64 | `bin/windows-x86_64/bh.exe` | CLI exercised under Wine |
| Windows ARM64 | `bin/windows-arm64/bh.exe` | CLI exercised under ARM Wine in an emulated Linux guest |

If ZIP extraction dropped the executable bit on Linux or macOS, verify the file's SHA-256 against its entry in `BUILD.json` after checking the archive. Then restore permission for your user with `chmod u+x` and the path above, for example `chmod u+x bin/macos-universal/bh`.

[Verify the archive and test it on your OS](docs/NATIVE_VALIDATION.md). Check SHA-256 against `SHA256SUMS` before using a package. On Windows use `Get-FileHash`. On macOS use `shasum -a 256`. These are unsigned developer builds without publisher identity or Apple notarization. Follow your platform's trust settings. [Build and validation](docs/BUILD.md) includes a portable offline self-test.

**Execution boundary.** Bolt runs as a native Rust process. The guest runs the Python, JavaScript or TypeScript code and tests from the project you selected. Reading source, proposing a patch and checking literal counts need no guest. Only the Linux x86-64 profile can run project code in this alpha. It requires the separate pinned offline guest. WSL, native macOS, Windows and Linux ARM execution profiles are unavailable. On those hosts use inspection, private proposals, review, export and exact text contracts. Unsupported execution is blocked.

## Select only the necessary code

| Option | Access |
| --- | --- |
| `--base DIR` | Working directory to inspect. Defaults to the current directory. |
| `--file PATH` | One source file that may change privately. |
| `--scope DIR` | Recursively select supported code files. Recognized tests and control files stay read-only. |
| `--glob PATTERN` | [Filter directory grants](docs/FILE_TOOLS.md#work-in-a-large-directory) by filename or project-relative path. Repeat to include more patterns. |
| `--read PATH` or `--context DIR` | Read-only file or code tree. `--read` wins over an edit grant. |
| `--follow TASK_ID` | Reopen up to four cited excerpts from an answered task with the new file permissions. |
| `--focus PATH,…` or `--focus PATH:LINE,…` | Start with the first 100 lines of up to eight approved files or choose exact ranges. Limit 12 KiB total. Adds no access. |
| `--create PATH` | New private file at one exact absent path under an existing parent. |
| `--delete PATH` | [Private removal only](docs/CONTRACTS.md#private-file-removal) for one existing file. `--scope` never grants removal. |
| `--test PATH` | One immutable unittest or node:test file under `--base`. |
| `--contract FILE` | Frozen examples supplied by the operator. Choose this or `--test`. |

Selection includes working bytes, even local edits or untracked code in an approved directory. It does not evaluate ignore rules. Use exact files for sensitive projects. Scope is bounded to 64 files, 128 KiB each and 384 KiB total. No package installation, free-form shell, general build system or hosted worker is enabled.

Use `--timeout`, `--memory-mib`, `--max-decisions` and `--max-edits` to bound a task. Memory limits on the foreground client are admission checks. To coordinate concurrent coding tasks, pass the same [`--pool-mib`](docs/RUNTIME.md#shared-memory-admission) and state directory in each terminal. Guest limits are separate. Bolt reports usage when the provider supplies it. A decision limit cannot cap a subscription or AWS bill.

## Technical guide

- [Alpha.9 results](evidence/alpha9/RESULTS.md) · [Five coding CLIs](evidence/alpha9/cli/README.md) · [Search and large reads](evidence/alpha9/files/README.md) · [Terminal and recovery](evidence/alpha9/terminal/README.md) · [Platform checks](evidence/alpha9/platforms/README.md)
- [Session history and recovery](docs/SESSIONS.md) · [Grouped Code Mode searches](evidence/alpha9/tools/README.md) · [Alpha.8 archive](evidence/alpha8/RESULTS.md) · [Alpha.7 archive](evidence/alpha7/RESULTS.md)
- [Progress against the PRD and remaining release gates](docs/STATUS.md)
- [Sign in with ChatGPT and manage profiles](docs/CHATGPT.md)
- [Optional Codex connections](docs/CODEX.md)
- [Acceptance criteria, revisions and exit codes](docs/CONTRACTS.md)
- [Guest installation, isolation and recovery](docs/RUNNER.md)
- [File search, large reads and repair times against alpha.5 and the Codex client](evidence/alpha6/RESULTS.md) · [Interactive charts](evidence/alpha6/report.html)
- [Grouped reads, citations and the quick Codex benchmark](docs/FILE_TOOLS.md)
- [LLVM IR, function indexes and verification](docs/LLVM.md)
- [Source builds and validation](docs/BUILD.md)
- [TLA+ models checked with tla-ts and TLC](formal/README.md)
- [Recorded sessions, release checks and limitations](evidence/README.md)
- [Bolt 5.0 product requirements, Revision 3](docs/PRD.md)

This is an implementation of the first coding loop and selected safety and recovery features. The PRD also describes future work. Live standalone subscription inference, broad project compatibility, native validation on all platforms and the proposed performance targets have yet to be established.
