# From a large tree to a checked private edit

Linux x86-64 development build `8271136`, static musl with checkpoint support. The binary digest begins `d5f6b8ee53a8`. Each linked report includes the full digest. Tests used synthetic projects, pseudo-terminals and temporary state. The local peer accepted bounded prompts and returned scripted actions. It had no model weights, remote connection or real credential.

## What the peer actually received

The [selection run](terminal-pick.json) began with 132 files totaling 802,158 bytes. An agent task covering the selected directory would exceed its input allowance. A local grouped search located the spelling on line 2 of `src/label.ts`. Picking that location previewed the selected excerpt, pinned all 56 bytes of the file and replaced the tree with a single file grant. Changing a comment on line 3 before the investigation prevented dispatch. The peer received no request for the stale case.

| Task after restoring the original input | Files named | Excerpt | Prompt bytes | Decisions | Outcome |
|---|---|---|---:|---:|---|
| Ask with read permission | `src/label.ts` | Line 2 | 3,026 | 1 | Answered with a citation |
| Fix with private edit permission | `src/label.ts` | Line 2 | 3,770 | 1 | Verified under the three literal expectations |

The peer checked the file list, rejected adjacent comments and an unselected marker, and recorded only counts and selection metadata. Prompt sizes include instructions and protocol state. The checker compared the original and private versions. The original files stayed unchanged. A selected file remains fully available for later permitted inspections. This test measures the initial view in these two runs.

## Additional checks on the same build

- [Grouped queries](terminal-groups.json) passed 46 checks across the editor and plain terminal. They include exact counts, independent truncation, Unicode, a page seam, malformed inputs, late sensitive data and matching single-query answers.
- [Live rechecks](terminal-rechecks.json) passed 29 scope and read-volume checks. A previous observation could save work only after a matching fresh pass.
- [Repair and reopen](terminal-session.json) used two scripted decisions. The private and working views returned different spelling counts for the same grouped search. Restart recovered the session reference without restoring its grants.
- [Cancellation](terminal-controls.json) kept the two worker identities across 100 commands, including failures. Three interrupted reads returned to an editor that could submit a new search. See the [paired worker measurements](terminal-workers.md) for timing and memory tradeoffs.
- [Export](terminal-export.json) passed 27 checks. Under load, an earlier build treated two fast characters as a rejected paste and could pass the rest of that line to chat. This build consumes rejected input through the line boundary, tracks bracketed paste across reads and discards unfinished input after a timeout. The driver sent a harmless exit command as the remaining text and confirmed that chat stayed open. It also exercised a changed source, review and parent directory, a new conflicting destination and a successful package readback.

## Repeat locally

Use Linux with procfs and permission for temporary Unix sockets. The commands default to isolated generated inputs. Each accepts `--out` with a new JSON file.

```sh
python3 -EsB scripts/check_chat_pick.py "$BH"
python3 -EsB scripts/check_find_all.py "$BH"
python3 -EsB scripts/check_lookup_reuse.py "$BH"
python3 -EsB scripts/check_chat_repair.py "$BH" --session
python3 -EsB scripts/check_terminal_workers.py "$BH"
python3 -EsB scripts/check_chat_export.py "$BH"
```

These checks cover this build and host. They cannot establish behavior on every terminal, real account entitlement, hidden test quality or project-wide correctness.

## Several exact ranges and one missing answer

[The mixed selection run](pick-ranges.json) used Linux x86-64 build `a86e643` and the same local test approach. It exercised 76 interactive operations on 134 generated files containing 814,660 bytes. All three tasks had one request each. The recorded byte counts include the prompt instructions and context.

| Task | Approved files | Whole bytes approved | Source excerpt bytes | Prompt bytes |
|---|---:|---:|---:|---:|
| Single citation | 1 | 56 | 22 | 3,026 |
| Two private edits plus one read-only test | 3 | 179 | 105 | 4,544 |
| Private edit with a developer answer | 1 | 56 | 22 | 3,770 |

The mixed task opened four exact spans. The two edits used the first two handles together. The registered text contract checked five counts before and after. The peer saw the test as read-only. The output shown to the developer can include additional diff context from the approved files. The initial model input excluded those neighboring lines. Subsequent model requests could ask for them under the same file permissions.

The test also selected eight files, kept requirements across a conflicting pick and rejected changes outside the chosen ranges even after restoring the timestamp. A separate repair needed the expected count for case 2. The fixture supplied that number through `/expect`. Changing the contract invalidated the answer before any model request. A fresh answer was consumed once and the stored receipt identified the example. Reopening the three receipts found the requested scan identities. The original directory contents and contract were unchanged.

```sh
python3 -EsB scripts/check_chat_pick.py "$BH" --witness --group --out selection.json
```

## Select complete search matches

Linux x86-64 checkpoint build `2ee32e7` ran [the explicit range sequence](pick-exact.json) and [the selection from matches](pick-matches.json) on fresh copies of the same generated tree. Both returned the same selected lines in the same order, the same prompt byte counts in all three requests and the same receipt summaries after sorting by task. Both left every source file intact. The scripts use an offline Unix socket peer and no model.

For the two-file repair, the search used four literals. Two terms landed on the same line. `/pick matches` yielded the same four ranges in three files as `/pick src/widget.ts:2,src/label.ts:2,src/price.test.ts:1,src/widget.ts:3`. The middle test file stayed read-only. The initial request carried 105 source bytes in a 4,544-byte prompt, as in the table above.

The matches sequence includes 13 additional terminal operations. It checks that an absent term, a truncated list, a change elsewhere in a selected file with its mtime restored, and a new nonmatching file all prevent selection. It also checks that retrying a failed pick requires another search. This compares behavior and disclosure. It does not estimate time saved typing or live model success.

```sh
python3 -EsB scripts/check_chat_pick.py "$BH" --witness --group --out explicit.json
python3 -EsB scripts/check_chat_pick.py "$BH" --witness --group --matches --out matches.json
```

## Opening two files without line numbers

The [Linux x86-64 release run](pick-openings.json) at `69b5fbf` exercised 98 terminal operations on 135 generated files. The offline peer received three requests in total. The new `/pick src/opening.ts,src/label.ts` case previewed 100 lines and three lines in the requested order. Line 101 stayed hidden. An edit there with unchanged file length and a restored modification time blocked the next question before a request reached the peer. Both files remained read-only.

The test also checked that a duplicate path, mixed range syntax and an oversized opening leave the selection unchanged. The first development run exposed an obsolete callback signature in the fixture. The next run cleared focus while trying to inspect it. The corrected test uses `/show`, passes the connection check through to the fixture and verifies the recorded prompt count. Reproduce with the `--witness --group --matches` command above.
