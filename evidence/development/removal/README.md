# Private file removal on Linux x86-64

Development build from `28d5611`, including the pinned checkpoint runtime. All projects, credentials and model decisions in this exercise are synthetic. No provider requests left the machine.

| Check | Result | Capture |
| --- | --- | --- |
| Python and JavaScript file presence | Each language passed the same four checks on each side of both an attached-client edit and an external patch. All eight guest invocations settled. | [Guest](guest.json) |
| Direct ChatGPT protocol | Three fixture requests covered inspection, removal and explanation. The final answer cited the absence. Ordinary edit schemas omitted the operation. | [Local test peer](direct.json) |
| Interactive grants | An immutable test stayed protected, a conflicting file grant failed and clearing the selection revoked removal. A later spelling fix and its follow-up stayed private. | [Pseudoterminal](terminal.json) |
| Inverse proposal | Git applied a mixed creation, edit and removal, then the inverse in three disposable worktrees. Original working bytes, staged changes and refs survived LF, CRLF and missing-final-newline cases. | [Git](git.json) |

The guest calls ask whether the removed path and an adjacent empty file are installed. Both must exist at baseline. Only the empty neighbor may remain after the change. The controller checks both paths independently using the frozen manifest. Review, recovery, impact and task-scoped launcher cleanup are checked for each route. A single timing per condition cannot characterize latency.

Reproduce with the same toolchain and pinned Linux guest. The last command uses a checkpoint-enabled **unit test** executable and a synthetic loopback fixture. Git applies the patches only inside the temporary directories created by the test driver.

```sh
python3 scripts/check_removal.py "$BH" --out guest.json
python3 scripts/check_undo.py "$BH" --out git.json
python3 scripts/check_chat_repair.py "$BH" --session --follow --out terminal.json
python3 scripts/check_search_repairs.py --unit "$UNIT" --out direct.json
```
