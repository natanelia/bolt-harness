# Your first task in Bolt

Open Bolt in a project folder and type a question or describe a change. Use the same prompt for both. Bolt can answer with references, or work on an approved private copy and show you the diff. Your checkout stays untouched.

**No task limit** is the default in `bh`, `bh chat` and `bh tui`. Chat has no preset deadline, decision count or edit count. Press **Ctrl+C** to stop. For example, `bh chat --timeout 600 --max-decisions 12 --max-edits 4` sets all three limits. Each flag also works independently.

Managed limits, spending controls, memory and storage budgets, context size and individual operation timeouts still apply. Bolt stops on repeated lack of progress. Longer tasks can use more provider quota. A very long task may stop to leave room for its [receipt](RUNTIME.md). Use `/show` to check your settings.

## In the terminal

Type `/` for commands. Use ↑ and ↓ to choose, Tab to fill in the command, and Esc to close the list. Enter on a partial name fills it in. Press Enter on a complete command to run it. Type `?` in an empty prompt for keyboard shortcuts. Use Ctrl+J for another line, Ctrl+U to clear the draft and ↑ in an empty prompt to recall a request. Ctrl or Alt plus an arrow moves by word in terminals that send these key sequences.

Use `/help` for the essentials or `/help all` for the full reference. `/show` lists the project, model, permissions and limits. The model shown at startup is the requested route. Bolt checks sign-in when you need it.

In a color terminal your requests appear on the right. Bolt shows its work and the result on the left. Your terminal keeps the conversation in its usual scrollback, so selection and search work as usual. Use `NO_COLOR` for an uncolored view or `bh chat --plain` for a line prompt.

## Customize the bottom bar

The bottom bar starts with the model, project and shortcut hint. Type `/statusline` and press Enter to preview another layout.

- Press **Tab** to cycle through Default, Minimal, Coding, Usage and Off.
- Type to filter the 39 available fields. Use **↑ ↓** to move, **Space** to add or remove a field, then **← →** to move a selected field earlier or later. **Ctrl+U** clears the filter.
- Press **Enter** to save the layout or **Esc** to cancel. On narrow screens put the most important fields first. A trailing ellipsis means more fields are selected than fit.

Try `/statusline model project checks elapsed` for a compact coding view. Use `/statusline list` to see all the field names, `/statusline show` for the current order or `/statusline reset` to restore the default. Type `/status` for a one-time summary. Fields update between turns, so typing does not trigger project scans or network requests.

**What the numbers mean.** A dash means a value is unavailable. A plus after a token total means some calls lacked usage reports. Five-hour and weekly limits appear only if selected and reported on a subsequent ChatGPT response. They are historical samples. Set `/statusline window 128000` to compare the last model input against a 128,000-token reference for this chat. The reference does not change the model or establish its actual capacity. Clear it with `/statusline window off`.

**What gets saved.** Bolt saves only the field names and order as a local preference. Bare, plain and no-history modes skip preference storage. To display a Git branch, turn on **Git branch** in the picker for this chat. If it was already saved, toggle it off and back on. This permits a bounded local read of `.git/HEAD` at the project root. It never runs Git. A linked worktree, a detached HEAD or a denied read may show a dash. Bare mode disables branch lookup.

## Connect ChatGPT

In a ChatGPT session, type `/login status` to check the saved sign-in locally. If you’re signed out, type `/login`, check the profile name and type the confirmation code shown by Bolt. Finish sign-in in your desktop browser. Enter your ChatGPT password only there. Bolt may ask for a separate local passphrase.

Sign-in sends no project code and makes no model request. A saved login doesn’t guarantee model access. Tasks can use subscription quota or credits. Bolt connects directly to ChatGPT without the Codex CLI. [Account and browser help](CHATGPT.md)

## Try the checkout example

Open Bolt in the bundled [checkout folder](../examples/checkout/). From a fresh chat, try one of these requests.

> Why does a $30 voucher erase shipping on a $24 order? Show me where it happens.

> Make vouchers cover items only. Keep shipping free when the original subtotal is at least $50.

When Bolt asks **Trust this project?**, check the folder and model. Press **y** then **Enter** to trust the project, **o** then **Enter** for just this request, or **Ctrl+C** to cancel. After trusting it, type the next question or change directly. Closing and reopening Bolt keeps your choice.

Trust lets Bolt share your prompts, supported code (including untracked files) and tool results with the selected model. Bolt selects up to 64 files totaling 384 KiB per request and checks their current contents each time. It can propose private changes and use isolated tests. The permission does not cover writing to your checkout or exporting a patch.

Use `/untrust` to remove saved access for this folder. Bolt keeps the preference outside the project in its private state directory. A different folder, model, account session or managed policy requires a new decision. Explicit file selections have their own scope. Use `/clear` to remove those selections.

Project trust is available for ordinary ChatGPT and local model chats. Use `--bare` for a detailed file preview and one-request confirmation every time. No-history mode, metered Bedrock, the external Codex adapter and enabled add-ons also keep the detailed flow.

Bolt should find the calculation in `shop/pricing.py`. After the fix, the customer still owes **$5.50** for shipping. Use `/why` to see whether Bolt ran `tests/test_checkout.py`.

Project tests require the [Linux x86-64 test guest](RUNNER.md#install-the-separate-guest). If a required test can’t run, Bolt stops. An **Unverified patch** is a proposal without a passing check.

In ordinary chat, Bolt waits for a proposed edit before running the baseline check. A question can finish with references without starting the Linux guest. For a repair, the original behavior must match the baseline before the edit can proceed. Bolt checks each candidate against the same expectations.

Two optional shortcuts give more specific instructions. Prefix a request with `/ask` to allow only reading, or `/fix` to request a private repair and start the selected checks up front.

## Review the result

Bolt shows the answer or changed lines automatically. Use `/review` for the full diff and `/why` for evidence and timing. `/accept` records a local decision. To save a verified patch and its inverse, use `/export` with a new directory outside the project and confirm the destination. Neither command installs changes.

For larger projects, use `/scope src` to allow private edits in one folder or `/context src` to restrict access to reading. Once you select files, plain requests use those permissions directly. The selection stays active. Check it with `/show` before submitting or use `/clear` to clear the selection, checks and add-ons.
