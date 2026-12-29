# Your first task in NymCode

Open NymCode in a project folder and type a question or describe a change. Use the same prompt for both. Read only stays in this project. Sandboxed works across folders on private copies. Trusted and Full access can write directly to your checkout.

**No task limit** is the default in `nymcode`, `nymcode chat` and `nymcode tui`. Chat has no preset deadline, decision count or edit count. Press **Ctrl+C** to stop. For example, `nymcode chat --timeout 600 --max-decisions 12 --max-edits 4` sets all three limits. Each flag also works independently.

Managed limits, spending controls, memory and storage budgets, context size and individual operation timeouts still apply. NymCode stops on repeated lack of progress. Longer tasks can use more provider quota. A very long task may stop to leave room for its [receipt](RUNTIME.md). Use `/show` to check your settings.

## In the terminal

**Choose a provider.** Starting with the alpha.14 preview, typing `/login` shows `/bedrock` for Amazon Bedrock and `/openai` for your ChatGPT plan. Press Space to show only providers, then type the first few letters or use ↑ and ↓. Tab fills the choice and Enter starts sign-in. You can also type either shortcut directly. The menu uses local hints and makes no network requests.

Press Enter on `/login` to open the numbered picker. The earlier `/login bedrock`, `/login chatgpt` and `/login status` commands still work.

**Save a session from chat.** In alpha.12, `/session new` starts recording future task references. To return, type `/sessions`, inspect a row with `/session 1` and use `/session open 1` to continue there. An open starts with fresh model context. [How session history works](SESSIONS.md#stay-in-the-terminal)

Type `/` for commands. Use ↑ and ↓ to choose, Tab to fill in the command, and Esc to close the list. Enter on a partial name fills it in. Press Enter on a complete command to run it. Type `?` in an empty prompt for keyboard shortcuts. Use Ctrl+J for another line, Ctrl+U to clear the draft and ↑ in an empty prompt to recall a request. Ctrl or Alt plus an arrow moves by word in terminals that send these key sequences.

**Type your next message while NymCode works.** In an ordinary project chat on a Unix terminal, your next line appears below the work in progress. Enter holds it as an unsent draft. When the composer comes back, review it and press Enter to send. Use Ctrl+U to clear it. Ctrl+C stops the task. You can also type /stop on its own line. A pasted command cannot grant access. Commands, confirmations and sign-in always need fresh input at their own prompts.

Keep a draft under 4 KiB. An unfinished paste, unsupported text or an oversized draft stays unsent. A failed task is still available through /edit. The plain interface, Windows console and explicit one-shot task flow support cancellation while busy. Wait for their next prompt before typing a new request.

Use `/help` for the essentials or `/help all` for the full reference. `/show` lists the project, model, permissions and limits. The model shown at startup is the requested route. NymCode checks sign-in when you need it.

In a color terminal your requests appear on the right. NymCode shows its work and the result on the left. Your terminal keeps the conversation in its usual scrollback, so selection and search work as usual. Use `NO_COLOR` for an uncolored view or `nymcode chat --plain` for a line prompt.

## Customize the bottom bar

The bottom bar starts with the model, project and shortcut hint. Your access appears beside the project. Sandboxed or Full access moves to the front of the default bar so it stays visible in narrow terminals. Type `/statusline` and press Enter to preview another layout.

- Press **Tab** to cycle through Default, Minimal, Coding, Usage and Off.
- Type to filter the 44 available fields. Use **↑ ↓** to move, **Space** to add or remove a field, then **← →** to move a selected field earlier or later. **Ctrl+U** clears the filter.
- Press **Enter** to save the layout or **Esc** to cancel. On narrow screens put the most important fields first. A trailing ellipsis means more fields are selected than fit.

Try `/statusline model project checks elapsed` for a compact coding view. Use `/statusline list` to see all the field names, `/statusline show` for the current order or `/statusline reset` to restore the default. Type `/status` for a one-time summary. Fields update between turns, so typing does not trigger project scans or network requests.

**What the numbers mean.** A dash means a value is unavailable. A plus after a token total means some calls lacked usage reports. Five-hour and weekly limits appear only if selected and reported on a subsequent ChatGPT response. They are historical samples. Set `/statusline window 128000` to compare the last model input against a 128,000-token reference for this chat. The reference does not change the model or establish its actual capacity. Clear it with `/statusline window off`.

Try `/statusline cache-share cache-hits cache-coverage new-input cache-writes` for a cache breakdown. A hit means one request reused at least one input token. For example, `7/8 hits* · 8/9 reports` means seven reported hits, one reported miss and one unknown. The star marks partial coverage. Cache share counts tokens over the reporting requests. New input includes any tokens written to cache. Cache writes appear only if the provider reports them. These figures cover the current chat, including changes of permission.

**What gets saved.** NymCode saves only the field names and order as a local preference. Bare, plain and no-history modes skip preference storage. To display a Git branch, turn on **Git branch** in the picker for this chat. If it was already saved, toggle it off and back on. This permits a bounded local read of `.git/HEAD` at the project root. It never runs Git. A linked worktree, a detached HEAD or a denied read may show a dash. Bare mode disables branch lookup.

## Connect ChatGPT

In a ChatGPT session, type `/login status` to check the saved sign-in locally. If you’re signed out, type `/login chatgpt`, check the profile name and type the confirmation code shown by NymCode. Finish sign-in in your desktop browser. Enter your ChatGPT password only there. NymCode may ask for a separate local passphrase.

Sign-in sends no project code and makes no model request. A saved login doesn’t guarantee model access. Tasks can use subscription quota or credits. NymCode connects directly to ChatGPT without the Codex CLI. [Account and browser help](CHATGPT.md)

## Connect Amazon Bedrock

Enter `/login bedrock` and choose your AWS profile. Confirm the region, model and AWS charges. SSO and assumed roles use AWS CLI v2. You can also enter a key at a hidden prompt. Check the active choice with `/login status`. [Setup, billing and troubleshooting](BEDROCK_START.md)

## Try the checkout example

Open NymCode in the bundled [checkout folder](../examples/checkout/). From a fresh chat, try one of these requests.

> Why does a $30 voucher erase shipping on a $24 order? Show me where it happens.

> Make vouchers cover items only. Keep shipping free when the original subtotal is at least $50.

## Check a detail without calling the model

**Without an account**, select a file with `/read shop/pricing.py`, then use `/view shop/pricing.py` to open it locally. Use `/clear` to release that selection. The project-wide `/permissions` picker binds the choice to a configured provider.

After choosing project permissions in this chat, try `/files`, `/find invoice_total` or `/view shop/pricing.py:4-7`. NymCode checks your saved permission and current project folder, then reads locally. There is no model request. Use `/more` for another page. An explicit selection such as `/read shop/pricing.py` takes precedence. If another terminal replaces the grant, choose `/permissions` again.

Use `/find-all ["invoice_total","delivery_fee"]` for several literal searches. On a large, flat Linux x86-64 source directory, `/find-all --parallel ["invoice_total","delivery_fee"]` can use [three readers](SEARCH8192.md). It reports when it falls back to the ordinary reader.

You can search a folder, read a match, then search again. NymCode reopens every eligible file and rechecks membership. If the full revision still matches, that fresh read is enough. A changed tree takes a second pass. A preview only keeps the folder digest for comparison. `/pick matches` still requires a new search after a preview.

## Point to a file in your message

In Read only or Trusted project chat you can write `Explain @src/cart.py:14-31` or `Compare @src/price.ts and @tests/price.test.ts`. NymCode opens the named lines before the first model decision and supplies current citation handles. This does not grant access. `@./` requires an exact project match. A missing explicit path stops the request locally. Only mention files you want the selected model to see.

Use up to eight space-separated file references with a combined 12 KiB opening. For line ranges, specify lines for each file. A bare reference opens up to 100 lines. A question starting with `Read` or `Inspect` followed by an exact approved path can also start with that file if it fits in 4 KiB. Sandboxed and Full access use targeted path inspection.

## Large projects

A normal project request starts with a shortlist of up to 24 approved files and 2 KiB of path names. Exact path, filename and stem mentions get priority. NymCode labels incomplete lists and the model can page through matching paths or search the entire selected scope for a literal. The shortlist only changes the initial context. NymCode moves the sealed working files used to select tests into the same task. It checks the selection, contents, directory membership, model and permission again before dispatch. Each new message gets a fresh capture. Every path and content claim still depends on the sealed selection. Sandboxed and Full access start with an empty file list and open paths on demand. [Offline catalog test](../scripts/check_catalog.py)

## Project permissions

[See all four choices and the file picker](../evidence/alpha14/access/README.md). Connect a model first. Use `/login` to choose ChatGPT or Bedrock, then `/permissions`. The choice applies to the selected provider.

Check the folder and model when NymCode asks **Trust this project?** Choose a letter and press Enter. Type `/permissions` to change access or `/untrust` to remove the saved decision. The default bottom bar shows your selection. Change permissions between messages to keep the chat, sign-in and usage totals. This sends no model request. Provider cache reuse is never guaranteed.

**A name in your request.** With `/help-level guided`, a fresh Read only or Trusted project request can start from the exact line that mentions a named symbol. Try “Which integer initializes batch_size?” A single name in backticks also works. NymCode looks in the approved files for one literal occurrence on a short Python, JavaScript or TypeScript line that resembles a definition. The lookup supplies a fresh span, never permission or a verdict. Duplicate hits, multiple names, a prior conversation, a pinned selection or an add-on leave the choice to the model. A miss still costs one lookup. Check `/why` for its time and bytes. Auto waits until a rejected request or repeated lookup leaves the model without a span. It can then try once within the existing budget. Minimal skips both. See [how NymCode adapts](LEARNING.md#starting-from-a-name).

**Follow-ups.** Ordinary project chat keeps up to two earlier requests in memory. On the same view NymCode can include a short prior answer and the locations it cited. After a Trusted save, NymCode can point to the first changed line in up to three files, including after you return to Read only. For either kind of hint, each file must still be in scope with the same content and file permissions on disk. These are hints for fresh inspection. They cannot authorize another action. Changing the source drops the old answer from the next request. Leaving Sandboxed or Full access removes those turns from model context. Your sign-in, compatible prompt prefix and usage counters can carry across a deliberate change. Changing project, account or external grant clears this memory. Type `/forget` to clear it yourself.

Use `/skill PATH`, `/extension PATH` or `/code-mode on` to select reviewed, read-only add-ons. Approve the exact selection once with your project permissions. Repeated messages can use the same selection. A different tool list or changed document needs a fresh decision. Sandboxed and Full access pause these add-ons. A launcher-provided MCP connection keeps its separate review and one-call limit.

Use `/learning` to inspect the [repeated-question routine](LEARNING.md). Add **Cache share** to the status line to see the share of input tokens read from cache on turns that report it. A star means partial coverage. A missing value stays unknown. A compatible, explicitly enabled [local CPU peer](../integrations/local/README.md) can reuse one prompt prefix. An intentional permission change keeps its namespace within this chat. Every new action is checked against the current permission. In [one local replay](../evidence/alpha11/prefix/README.md), each permission change reused some tokens. Total reuse depends on what changes, the model and its cache policy.

| Choice | What NymCode can do | Lifetime |
| --- | --- | --- |
| **r · Read only** | Inspect supported source and answer questions. No edits or project tests. | Saved for this folder and model |
| **y · Trusted** | Inspect the project, run supported checks in isolation and save changes to eligible existing source files. | Saved for this folder and model |
| **s · Sandboxed** | Inspect eligible source in any folder. Edit private copies and run supported scripts in the offline Linux guest. No host commands or direct saves. | Current terminal only |
| **f · Full access** | Read live paths and run programs directly as your OS user in any folder, with network access. This includes changing and deleting files. | Current terminal only |

Alpha.12 groups Read only and Trusted under **Saved for this project**. Sandboxed and Full access appear under **This chat only**. A managed policy can hide choices it prevents. Typing a hidden letter cannot grant the missing rights. Pressing Enter alone never accepts a choice.

**n** cancels. Each choice can share your prompt, permitted source including untracked code and tool results with the selected model. Sandboxed and Full access are unavailable under a managed policy. When you change permissions, the new choice applies to subsequent actions. It cannot undo a previous operation or recall data that has already been sent.

### Work across folders

Choose **Sandboxed** in `/permissions` to work on two folders without giving NymCode permission to change either checkout.

> Compare total.py with the rate calculation in ../billing/rate.py. Adjust both in private and show me the diff.

**Pick a file in alpha.12 development.** Type `@../` and press Tab to see names in the parent folder. Use ↑ or ↓, then Tab or Enter to fill the draft. A folder ends in `/`. Press Tab again to see inside. NymCode adds quotes for spaces. Append `:2-6` after the completed file to share only those lines on the first turn. Press Enter separately to send.

Use `@` for this project, `@~/` for home, or start an absolute file reference. The picker works at the end of a first-line message and in `/view`, only under this chat’s active Sandboxed grant. Esc closes it. Typing cancels a pending lookup. A pasted tab never starts one. No indexing or model request runs while browsing. NymCode checks up to 65,536 entries in one directory, offers up to eight eligible names and rechecks the actual source on submission. Type a longer prefix to narrow the list. The plain prompt accepts exact references without the picker.

Name relative paths from the starting project, absolute paths, or a path under your home folder. Use `/view ../billing/rate.py` for a local preview. NymCode loads the files the model asks for. A directory listing contains names only. Hidden folders, system paths, sensitive names, links, special files and unsupported source are excluded. Untracked code can be read. A supported file can still contain private information. Only select a model you trust with those excerpts.

The [three-folder walkthrough](../experiments/sessions/distant-folders/README.md) shows how to edit files with the same name in unrelated folders and export one patch. The [permission changes study](../experiments/sessions/access-churn/README.md) follows one chat through 100 cycles and checks what the next model request can see.

**Find a file first.** In alpha.11, say “Find where ../billing calculates the rate and compare it with our checkout.” NymCode can search the folder by content before opening an individual file. Searching returns locations and excerpts. Only an explicit file read can supply a citation, edit handle or input to a script. A later change to a searched file or the set of eligible files invalidates the search, even for a term that had no matches.

For a local search with no model request, use `/find @../billing rate` or `/find-all @"../Billing Kit" ["rate","shipping"]`. Results come from disk. The agent sees your private edits during a chat search. Up to eight matches per term are shown with the total count. Use `/find-all ["@../billing rate"]` to find that exact text in your project.

**Large folders on Linux x86-64 · alpha.12 development.** Try `/find-all --parallel @../billing ["rate","shipping"]` to spend more CPU on a local search. The [three-reader option](SEARCH8192.md#try-the-optional-directory-reader) works on large, flat folders. NymCode reports how many files it searched and rechecked in parallel. The normal reader handles the rest. Either way, this command reads disk only and calls no model.

A consecutive search of the same folder reads every eligible file again. On supported local Linux filesystems, NymCode can skip a second walk if the complete source identity matches and no change was observed during the read. A different folder, intervening command, new grant, write notification or unavailable monitoring needs a fresh comparison. No matches or file contents carry over.

**Live searches can span several moments.** If a value moves from one file to another while NymCode is reading, an earlier result may miss it. A change reported during a repeat forces the second walk in alpha.11. A disagreement with that walk withholds the result. Notifications can miss some changes, including writes through shared memory mappings. For important absence claims use a stable copy or stop writers and repeat the search.

The search covers eligible source under the named folder. Omitted entries can include entire subfolders. A count of zero makes no claim about them. Choose a smaller subfolder if the scan exceeds 65,536 entries, 1 MiB of names or 4 GiB of content. Any unsafe or oversized source inside the selection stops the entire search. Each file must fit in 128 KiB.

**Point to the exact lines.** Use a leading `@` on each explicit path on the first line of your message. For example, “Compare @./total.py:1-8 with @../billing/rate.py:2” includes both selections in the first request to the model. Use `@"../Cart Library/fees.mjs":1` for spaces. The marks are optional. You can keep asking in plain language.

Use `@./`, `@../`, `@~/` or an absolute path after `@`. Include up to eight selections and 12 KiB total. A path without a range opens up to 100 lines. Exact ranges must exist and fit within 200 lines each. A rejected reference stops the selection before sending any of it. Use `/view` to look locally. Referencing a file makes it available to the selected model and may use additional context.

**Preview without sharing.** In alpha.11, `/view ../billing/rate.py:2-6` shows lines 2 through 6 from disk. You can paste the same reference you plan to use in chat, including the `@` and quotes such as `/view @"../Cart Library/fees.mjs":1`. Use one file per preview. If the range is missing or longer than 12 KiB, NymCode withholds it. A plain folder path lists names. Local previews never send a model request. A later message that names a file opens it afresh and may see a private draft.

**Go straight from a match to the line.** In alpha.11, when NymCode searches one opened file and finds a single unambiguous literal, it can cite the exact line or propose a private change immediately. The complete line must fit in 1 KiB. Repeated, overlapping or absent matches and longer lines still require further inspection. Editing any private file retires all existing line handles for that draft.

**Keep working on the draft.** Say “now run the script with that change” or ask for a second edit. NymCode reopens the last completed private diff and checks its original files before the next model request. A follow-up edit includes all pending changes. Only inputs inspected in this request enter its guest. An outdated source stops the request before spending a model call. `/view` shows files on disk. A question to the agent sees the current private copies.

Use `/base` to set aside a draft, or `/forget` to clear the conversation and release it. Changing permissions or closing this terminal also ends automatic draft reuse. The old patch stays in local history under `/tasks`. `/review TASK_ID` selects an earlier diff for inspection and export without changing your active draft.

For private drafts, the alpha.11 controller compares the originals again after saving its request record, just before sending to NymCode Local or ChatGPT. A change caught there stops the request. The receipt can count an attempt even though no prompt went out. This is a freshness check. Other programs can still write to the source during a transfer.

A private edit needs exact current text. NymCode rechecks the originals before accepting a batch. If one file changed, the entire batch stops. `/review` shows each private name, original path and diff. `/export DIR` asks before creating a new directory outside the affected folders and NymCode state. It writes `change.patch`, `sandbox.json` with original paths and file hashes, and a `COMPLETE` seal. Treat the package as private. Review and merge it manually. Switching permissions never applies the patch.

On a [configured Linux x86-64 host](RUNNER.md), a model can run a Python, JavaScript or TypeScript file against opened copies. Each run starts in a fresh offline guest. If the guest is unavailable, execution stops. Generated scratch changes do not become edits. The script exit and output are unverified observations.

Each script can return up to **4 KiB per stream**. Both stdout and stderr must be safe UTF-8 text. NymCode withholds both if either is unsuitable for display. If a stream exceeds 4 KiB, the request stops without forwarding partial output. Ask for a shorter summary or a single failing example. Use `/ask` to exclude both edits and execution for one question.

**Run code that imports from a sibling folder.** A request like “Run @./bill.mjs with the change in @../billing/fees.mjs” can keep the original `../billing/fees.mjs` import. Both copied files retain their relative locations. No host folder is mounted. Other files in `billing` stay out of the guest unless opened during this turn.

The model can start at the project, a subfolder or a sibling under the same parent. A script with missing dependencies may still fail. For files farther apart, NymCode also supports private names such as `project/` and `folder1/`, as in alpha.10. Each run uses one layout. A name that could choose two scripts is refused. Review and export always use the stable private names.

**Nested imports in alpha.12.** In `apps/store`, ask “Run @./bill.mjs against @"../../packages/Core Kit/fees.mjs" after increasing the fee by 35.” NymCode preserves that import in the guest by recreating just the branches needed for the files opened this turn. It can also start a script in the other branch. Choosing a working directory never adds files to the guest. If the layout would have to extend to the filesystem root, or names conflict, use the separate copy names. [See the checked examples](../evidence/development/nested12/README.md).

The working set has an 8 MiB copy allowance, 256 active spans and a 160 KiB combined diff. The current guest accepts 64 source files, 128 KiB per source and 512 KiB of packed input including metadata and the driver. These are limits on a single isolated launch. They do not limit how many files a project can have. Each output stream has a 4 KiB limit. NymCode reports when inputs or results do not fit.

In Full access, name files in the message. For example, ask “Compare the translations in ~/app/en.json and ~/site/en.json and add the missing entries to the site.” Relative paths still start in your original project. Type `/view /absolute/path` to preview a short text file locally. Use `/project PATH` only to change the starting folder in a chat without a saved checkpoint.

Full access is unsandboxed. There is no second confirmation, automatic backup or guaranteed undo for host commands. Detached processes may outlive the command. Live inspections are bounded, and commands have a two-minute limit. NymCode screens output before sharing it with the model. That screening cannot prevent a program from using its own network access. NymCode records command attempts and reports these results as independently unchecked. `/ask` disables host commands for a single question. An explicit file selection limits that request to the listed scope and keeps edits private.

### Direct changes in Trusted

Trusted can install finished edits directly, **including unverified changes when no check is selected**. A failing required check blocks installation. Confirm the result with `/review`. An edit to the working tree leaves staging and Git refs alone. Each request reads the current working files. NymCode rechecks the original content, file identity, permissions and destination before replacing a file.

For a small edit in guided project chat, NymCode can show the model a way to send a replacement and an explicit closing summary together. This requires Trusted access, one short editable line, one exact replacement and no selected check. The current decision must have received the example. NymCode seals the private revision before considering the summary. Review, backup, conflict detection and the **Unverified patch** label still apply. An edit without an explicit conclusion stays private until the model finishes.

Direct installation uses file exchange on Linux and macOS. Only Linux x86-64 has been exercised for this build. Other systems lack the exchange implementation. Multiple files can be installed one at a time. If interrupted, check every changed path before continuing. Original bytes and their ordered paths are kept in the private state folder under `<task>-original/`. Backups have a [recovery hold](RETENTION.md). Keep them with the matching task journal. Earlier NymCode versions cannot read the new save records. If a save is interrupted, preserve them and inspect every path before continuing. Review of a saved edit checks the installed files. Use `/accept`, `/revise` or `/reject` to record your judgment. This leaves the files and automatic verdict alone. For a verified edit, `/export DIR` prepares a patch and its inverse. [Package checks](CONTRACTS.md#saved-project-changes) detect later changes. Creation, deletion, protected files, private branch work and explicit file selections stay outside automatic installation.

### Scope and limits

With Read only or Trusted, ordinary ChatGPT, Bedrock and local chat select supported source across the project. There is no 64-file cutoff for this path. The current implementation captures complete working bytes for comparison and isolated checks. It has a 16 MiB aggregate snapshot budget and a 128 KiB individual file limit. Directory traversal, provider input and journal size have independent limits. Unsupported files, nested repositories, sensitive paths and link aliases remain restricted. A large project can still require a narrower selection.

The detailed per-request path remains available with `--bare`. No-history requests, Bedrock with a planning budget, the external Codex adapter and a launcher-selected MCP connection also keep the detailed flow. Explicit CLI selections retain the smaller snapshot limits.

### Check the result

NymCode should find the calculation in `shop/pricing.py`. After the fix, the customer still owes **$5.50** for shipping. Use `/why` to see whether NymCode ran `tests/test_checkout.py`.

Isolated project tests require the [Linux x86-64 test guest](RUNNER.md#install-the-separate-guest). If a required test can’t run, NymCode stops. An **Unverified patch** is a proposal without a passing check.

In ordinary chat, NymCode waits for a proposed edit before running the baseline check. A question can finish with references without starting the Linux guest. For a repair, the original behavior must match the baseline before the edit can proceed. NymCode checks each candidate against the same expectations.

Two optional shortcuts give more specific instructions. Prefix a request with `/ask` to allow only reading, or `/fix` to request a repair and start the selected checks up front.

## Review the result

NymCode shows the answer or changed lines automatically. Use `/review` for the full diff and `/why` for evidence and timing. `/accept` records a local decision. To save a verified patch and its inverse, use `/export` with a new directory outside the project and confirm the destination. Neither command installs changes.

For larger projects, use `/scope src` to allow private edits in one folder or `/context src` to restrict access to reading. Once you select files, plain requests use those permissions directly. The selection stays active. Check it with `/show` before submitting or use `/clear` to clear the selection, checks and add-ons.
