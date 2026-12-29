# Reopen a private session

## Stay in the terminal

The source preview after alpha.11 lets you save and reopen sessions without leaving chat. A session groups task references for review. It does not replay a transcript or restore permission to send earlier source to a model.

| At the NymCode prompt | What happens |
| --- | --- |
| `/session new` | Start a fresh chat and save references to future tasks in this project. |
| `/sessions` | Show up to ten numbered sessions, newest first. Use `/sessions 30` for a longer list. |
| `/session 2` | Inspect the second session in the last list. Keep your current chat open. |
| `/session open 2` | Start a fresh chat that adds future tasks to that session. Use `/review` to inspect the most recent receipt. |
| `/session` | See the current session and up to twelve recent task references. |
| `/session close` | Detach and start a fresh chat. The existing records remain available. |

In a narrow terminal, use `/session 2` to see row 2’s full ID. You can use a full session ID in place of a row. For example, `/session ID after 0` shows the first twelve turns. Row numbers refer to the list you saw, even if another terminal saves a newer task. Listing again replaces the numbers. After opening, closing or forgetting a chat, use `/sessions` again. NymCode checks the exact checkpoint, project, current policy and latest task again before opening it.

An unsuccessful open leaves the current chat and draft intact. If the terminal disconnects while NymCode confirms `/session new`, an empty checkpoint may appear in the list. It grants no access. Clear explicit file and check selections before changing chats. A successful change drops the editor's recalled request, active private draft, live permissions, context and cache preference. Saved project permissions still apply on later requests. Use `/tasks` to find an earlier patch. Changing `/permissions` in the same chat keeps the compatible model prefix. A separate chat starts fresh.

The [session model](../formal/session-open/README.md) checks when the switch takes effect if the folder, policy or output channel changes. The [terminal test](../scripts/check_sessions_tty.py) covers both plain and color terminals, reordered rows, a replaced project, unavailable records and policy changes. The [two-session exercise](../scripts/check_session_switch.py) follows a private edit, a failed open, a new chat and a return to the first session. Local navigation makes zero model calls.

## Start from a shell

Run `nymcode chat --session new` from a project root. Save the session ID in the greeting. Each submitted investigation or repair gets a separate task ID. Use `/session` for the most recent twelve references and `/review` for the latest task. Local navigation such as `/find` and `/view` does not add a turn.

After closing NymCode, run `nymcode chat --session SESSION_ID` from the same project. Choose the same private `--state` directory if you changed it. The last task is available for review. The editor starts without the old prompt. Choose files, checks and an account for the next task. For private project edits, use `/resume TASK_ID` or `/fork TASK_ID` with the required selection. Every new request uses fresh authorization, checks and task limits.

**Sandboxed in alpha.11.** A checkpoint can record a cross-folder task. Follow-ups in the same chat can read the current draft. After a downgrade or restart, `/review` still shows the historical result. The next Sandboxed turn starts from disk and needs a fresh grant. Reopening a session never exports a draft, restores permission or runs a previous command.

**Upgrading from alpha.10.** Avoid combining Sandboxed with `--session` in that build. It could call the model and then withhold the result during delivery. If a checkpoint already says recovery is required, inspect the affected task with `nymcode recover TASK_ID`. Keep the state directory. A new binary cannot reconstruct a missing delivery or rule out a provider charge. The [checkpoint test](../scripts/check_sandbox_session.py) exercises this failure and the corrected path.

## Find a session

If you do not have the ID, run `nymcode sessions` from the project or type `/sessions` in chat.

```sh
nymcode sessions --base examples/checkout --limit 10
nymcode session SESSION_ID --base examples/checkout
nymcode chat --base examples/checkout --session SESSION_ID
```

Use the same `--state` option on each command if you chose a separate private store. The default limit is 10. Select between 1 and 50 rows. The first command lists IDs, turn counts and the latest **historical** status. It does not attach to a session, read project source, replay effects, activate add-ons or authorize another turn. A fresh review is required for a current result.

NymCode ranks regular checkpoint files across this store by modification time and then ID, newest first. It considers the first **50**. It checks each candidate against the project directory identity, current policy, complete checkpoint digest and latest task journal. It skips unreadable records, unresolved tasks and sessions outside this scope without printing their IDs. A new empty session has no latest task. The [bounded TLA+ model](../experiments/sessions/model/README.md) checks what the page can show when the project directory is replaced and restored mid-scan. An older session outside the window can still be opened by its full ID.

Use `nymcode sessions --json` for `bolt.sessions/1`. Each row contains `session`, `turns`, `latest` and `recorded`. The last two are null on an empty checkpoint. The field `incomplete` means a candidate was withheld before the requested page filled or the window ended. A false value cannot establish that all sessions are visible. The status describes an observation of history while it was read. This command does not lock the whole store for a point-in-time inventory.

## Export a reviewed patch in chat

Select the verified task, then choose a **new** directory under an existing private parent outside the project. Use an absolute path. Spaces are allowed. For example, if the current project is under `/home/ada/work`, enter these commands separately.

```text
/review TASK_ID
/export /home/ada/exports/rate-fix
```

Check the behavior, diff, affected files, human review status, full candidate ID, destination and package seal. Type the fresh eight characters shown by NymCode and press Enter. Ctrl+C cancels. The prompt expires within 90 seconds or sooner if the task deadline is shorter. Confirmation authorizes only this inert package. It records no review decision and makes no changes to the project, Git index or refs.

Use a trusted local terminal. Pending input is flushed. Bulk input and bracketed paste are rejected. Very fast typing can be rejected too. If input is rejected, press Enter or Ctrl+C to return to chat. A timeout partway through a code opens a discard prompt. The rest of that line cannot run as a command. A terminal or input driver able to synthesize individual keys can imitate a person. Both the regular editor and plain mode require an interactive terminal.

The receipt must belong to this project and policy. Changes to the receipt, review, source or destination during confirmation can invalidate the request. An occupied path is never overwritten. The directory includes the patch, inverse, manifests and receipt. Treat an interruption or missing completion seal as incomplete. From the same project and private state, compare the result to the seal you saw.

```sh
nymcode verify-export TASK_ID --dir /home/ada/exports/rate-fix --expected-seal FULL_SEAL
```

The [Linux terminal checks](../evidence/development/interactive.md#additional-checks-on-the-same-build) exercise both editor modes, changes during approval, interrupted input, a deadline and package readback. The [TLA+ model](../formal/ExportPrompt.tla) checks the single-use rule under its stated assumptions.

## Follow a cited location

When an investigation identifies the relevant lines, ask NymCode to open them for the next turn. This works with or without a session. For example, select a file for editing, ask a read-only question, then request a private repair with an independent test.

```text
/file shop/pricing.py
/ask Which branch decides the shipping rate?
/follow
/test tests/test_shipping.py
/fix Keep the original shipping rate when a voucher changes the total
```

`/follow` uses the last task. Use `/follow TASK_ID` to choose an earlier answered investigation. `/show` displays the pending selection. It lasts for one submission, even if the task later fails. Use `/follow clear` to cancel it. `/clear` and `/forget` also drop it. On the command line, provide the answered task ID.

```sh
nymcode ask "Which branch decides the shipping rate?" --read shop/pricing.py
nymcode fix "Keep the original shipping rate after a voucher" --follow TASK_ID \
  --file shop/pricing.py --test tests/test_shipping.py
```

The new task must approve **every cited file** from the same project. A prior read grants no editing rights. NymCode checks the build, seven-day evidence window, policy, file identities, modes and complete contents before dispatch. Uncited files need no permission and can change. A prior claim about absent callers or other dependencies does not transfer.

The plan lists the selected lines. NymCode issues fresh handles for those ranges on the new base after any baseline checks. Only those source excerpts enter the opening observations. The old prompt, answer, model context, roles and check results stay with the original task. The new receipt keeps the origin task ID and the exact intervals and digests, so retiring the old receipt does not remove the new evidence.

Selections support up to four distinct excerpts of 200 lines each and 12 KiB combined. If the citations exceed a limit, choose a fresh `--focus PATH` or a new investigation. A follow-up cannot be combined with `--focus`, `--from`, `--fork` or `--no-history`.

## An attached client

```sh
nymcode session new --json
nymcode ask "Where is shipping calculated?" --read shop/pricing.py --session SESSION_ID --json
nymcode session SESSION_ID --json
nymcode session SESSION_ID --after 0 --json
```

The first command returns the generated ID in `result.session`. Run that command before appending with `nymcode ask`, `nymcode fix` or `nymcode run`. Use an explicit provider if necessary. For example, `--provider session` selects an attached model client over standard input. The unrelated `--session ID` option selects the local checkpoint. No remote model participates in creating, opening or forgetting a checkpoint.

Each task's plan and receipt identify its session and turn. Listing returns historical references, the latest recorded status and the recovery watermark. Earlier references can outlive their receipts. Page from a one-based turn with `--after N`. Pass `--after 0` for the first page. A session holds up to 10,000 turns.

## Check the full history

Run `nymcode session SESSION_ID --audit` to replay every referenced journal in order. This operation validates the historical task bindings, predecessor digests, recorded deliveries and effect settlements. It opens one task at a time under a shared lock on the checkpoint. Missing, expired or inconsistent journals can prevent a complete audit. Inspect the named task with `nymcode recover TASK_ID`. The ordinary view validates the checkpoint and only the latest task. JSON reports the mode and number of journals checked.

Both modes are read-only. Neither re-executes code, refreshes an old result or reports an old patch as current. Measure complete replay separately with `--audit-samples 100` in the benchmark below.

## Keep a patch across a checker upgrade

**Export a reviewed patch before changing versions.** Use `nymcode export TASK_ID --out ../reviewed` while it still passes the old checker. Pick a fresh destination outside the project. Save the full candidate ID, base ID, patch digest and frozen contract alongside the export.

After upgrading, `nymcode session SESSION_ID --audit` can still report that the old checker accepted the patch. If the checker identity changed, `nymcode review TASK_ID` may now return **stale** with exit 5. NymCode keeps the old result in history. A stale task cannot authorize another export.

Check the exported diff as a new task. For a one-file text contract like the [upgrade example](../scripts/check_cross_journal.py), run the following from the original project with your actual filename, contract and full candidate ID.

```sh
nymcode check --file names.ts --contract ../cases.json \
  --patch ../reviewed/change.patch --expected-revision FULL_CANDIDATE_ID --json
```

Compare the new receipt's base, candidate and patch digest with the saved values. `--expected-revision` pins the candidate. If the base has moved or the patch differs, review the change again. Project-code checks require a supported guest and fresh permission.

In the [alpha.8 to alpha.9 exercise](../evidence/alpha9/offline/upgrade.json), the same patch passed three assertions on the base and three on the candidate with each checker. All six old claims became stale under the new checker. The original journals survived an additional turn. A damaged copy of the first journal caused a full audit to stop with exit 6. The [TLA+ example](../experiments/sessions/upgrade/model/README.md) separates historical recovery from a current grade.

## Recovery guarantees

- NymCode binds the session to the project root's path and filesystem identity and the active policy. A matching spelling of a replaced directory is insufficient. A managed launcher must allow reading and retention for new turns. The checkpoint cannot be used with `--no-history`.
- One process owns the writer lease from prior-task validation through the end of the new turn. A contender stops immediately. NymCode validates the previous task's durable delivery, identity, binding, position and predecessor digest before admitting another turn. Unresolved effects, torn records, missing latest journals and policy changes prevent continuation.
- The task start is durable before its reference is added. NymCode appends 48 bytes, updates the count and full digest, syncs and checks the result again through the locked handle before any model or guest operation. A short write or mismatched checksum blocks dispatch. If a crash separates these operations, inspect `nymcode tasks` and `nymcode recover TASK_ID`. Keep uncertain state for reconciliation. NymCode never retries a lost action on session startup.
- The 72-byte header and all entries are checked in 12 KiB windows. The reader retains one page and replays the latest task through the normal journal reducer. Past tasks remain independently reviewable. No prior prompt, file grant, model history, token, executable instruction or outstanding approval comes from this index. Task journals have their own content and [retention rules](RETENTION.md).
- A checkpoint recovers navigation and the latest task's control status. It cannot restart an interrupted provider stream or make an old result current. Each task has its own time and action limits. A shared Bedrock estimate still needs an explicit budget ID. The local checksum detects accidental changes. It cannot prove authorship or detect rollback of every file to an earlier, consistent backup.

## Retention

`nymcode gc` holds the latest task of each intact checkpoint to preserve recovery. If an index cannot be validated, cleanup holds potentially dependent tasks. Older entries remain identifiers, subject to normal journal expiry and other holds. The session list stays until explicitly removed.

Preview `nymcode session SESSION_ID --forget`. Confirm with the same command and `--confirm DIGEST` while no task is using the store. This removes the checkpoint only, under the exclusive Unix store lease. Task receipts still contain their own session ID and turn. Task journals, accounting and external copies have separate lifetimes. In the editor, `/forget` just clears the local draft and last-task shortcut. It leaves the checkpoint intact.

## Local validation

Use `python3 -ISB scripts/check_sessions.py ./nymcode` for isolated synthetic projects. On Linux, `python3 -EsB scripts/check_sessions_tty.py ./nymcode` also checks the interactive editor, plain mode, lock contention and project or policy changes.

Run `python3 scripts/check_chat_repair.py ./nymcode --session` on a Unix host with local sockets to exercise a complete private repair and restart without a model profile. On Linux, `python3 scripts/check_session_barriers.py ./nymcode --out /tmp/barriers.json` uses `strace` on synthetic sessions. Run `python3 scripts/bench_session.py ./nymcode --turns 5000 --samples 100 --out /tmp/session.json` for the longer recovery experiment. The default smoke test creates 128 real turns. Use a fresh output file for every run.

### Interruption controls

The [Linux fault runs](../evidence/development/session-faults-release.json) inject disk-full errors at both checkpoint writes and I/O errors at the read, seek and sync boundaries. All sixteen failures stopped before the first model decision. The read-only follow-up reported either the intact prior turn or unresolved state. The [terminal run](../evidence/development/session-chat-release.json) starts with no grants, selects a contract, repairs a private TypeScript fixture, checks the baseline and candidate, then opens a new process without the provider credentials or project selection. The previous diff remained reviewable. A second repair required new file permissions.

### History and resume in alpha.8

On Linux x86-64 a fresh `nymcode sessions --limit 10` process found a page of ten records in a store of 10,000 one-turn sessions. It checks the project identity, policy, checkpoint and latest journal. The page is historical. Opening it restores no permission, conversation context or pending effect.

| Warm launch, 100 samples per condition | Median | p95 |
| --- | ---: | ---: |
| [Ten historical rows](../evidence/alpha8/terminal/window.json), `nymcode sessions` | 31.42 ms | 41.13 ms |
| Earlier sequence with task reviews and freshness checks, 21 launches | 115.65 ms | 159.91 ms |
| List ten tasks alone, without resolving sessions | 29.89 ms | 38.84 ms |
| [Reopen a known 5,000-turn checkpoint](../evidence/alpha8/terminal/session.json), time to chat prompt | 2.88 ms | 4.96 ms |
| Read that checkpoint and its latest journal, JSON command through exit | 3.86 ms | 6.28 ms |
| Full `session --audit` of all 5,000 journals, command through exit | 520.00 ms | 643.80 ms |

The 100 randomized triples used the same store. The native list returned the expected page faster than the older sequence in all 100. The older flow also attempted current source checks. A task list took less median time, with a different output. These are navigation costs. To decide whether a result is still usable, open its review.

Creating the index and journals for 10,000 sessions took 114.40 seconds. Preparing the separate 5,000-turn run took 67.38 seconds and produced a 240,072-byte checkpoint. Setup is outside the timings above. The [audit](../scripts/audit_sessions8.py) also requires rejection of the wrong project, disabled history and damaged or missing entries. An older torn journal requires the full audit to detect.

Both runs used an Intel Xeon Platinum 8573C host with a four-core quota and a warm filesystem cache. They establish neither machine-independent latency nor a live model response time. Recompute with `python3 -EsB scripts/audit_sessions8.py` from a complete package.

### History and resume in alpha.7

The [Linux recovery study](../evidence/development/terminal/resume.md) measured 100 fresh launches for each condition. Reopening a known 5,000-turn session took 6.80 ms at p95 to reach the interactive prompt. A complete replay of all 5,000 journals took 703.01 ms at p95. The study also measures the work to find a session ID in a store of 10,000 one-turn sessions.

### Five thousand turns

The [Linux x86-64 run](../evidence/development/session-5000.json) created 5,000 separate two-decision investigations using the attached client, taking 79.16 s in all. Their control index was 240,072 bytes. The driver checked every task ID against the original sequence and renamed the original source before recovery. One warmup preceded 100 launches per condition in alternating order.

| Warm condition | p50 | p95 |
| --- | ---: | ---: |
| Process launch to interactive prompt, PTY | 3.93 ms | 7.42 ms |
| Complete JSON session command, fork through exit | 5.58 ms | 11.20 ms |
| JSON command peak RSS, Linux wait4 | 4,216 KiB | 4,220 KiB |

Each launch checked the entire index and replayed the latest journal. No prior file grants were restored. Changes in the first entry, a short last entry, deletion of a whole entry and a torn final task all failed closed. The 150 ms p95 checkpoint target held on this warm Linux host for the implemented navigation and control state. The benchmark excludes model history, live dispatch, arbitrary conversation replay, cold storage and other operating systems.

### Full replay cost

A [separate release run](../evidence/development/session-full-audit.json) at `5b53d18` prepared 5,000 fresh tasks in 98.71 s. Each condition used one warmup and 100 measured launches. The full replay phase followed the checkpoint measurements. Load and cache state can differ across phases.

| Warm condition | Median | p95 | Median peak RSS |
| --- | ---: | ---: | ---: |
| Launch to usable interactive prompt | 4.93 ms | 13.17 ms | Unmeasured |
| Complete JSON checkpoint and latest task | 7.06 ms | 18.64 ms | 4,156 KiB |
| Complete JSON audit of all 5,000 task journals | 1,399.19 ms | 1,951.55 ms | 4,156 KiB |

Removing the last byte of the earliest task stopped the audit. Ordinary navigation continued to describe its more limited scope. The same four checkpoint and latest-task corruption controls from the earlier run also passed. These are short synthetic investigations on Linux. Results depend on journal size, storage, activity and the hardware recorded with the raw samples.
