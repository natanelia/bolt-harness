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
