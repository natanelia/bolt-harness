# Delete a lane without losing its neighbors

26 December 2026 · Linux x86-64 · [Six fixed examples](../../../tests/fixtures/lanes/acceptance.json)

Remove B from AB, AC and BA. The previous implementation keeps AB and AC. The requested result keeps only AC, while the original list still contains all three links.

| Attempt | Result |
| --- | --- |
| [Clear all links](clear.jsonl) | Failed four of six. Removing B dropped AC too. |
| [Mutate the input](mutate.jsonl) | Failed four of six. The result changed the caller’s list. |
| [Repair with scripted decisions](scripted.jsonl) | Retained a failed first attempt and completed six of six after correction. |
| [Check the correct diff](correct.jsonl) | Matched the base, candidate, patch digest and both observations of the scripted delivery. |
| [Change the reviewed revision](stale.jsonl) | Stopped before launching a guest. |

In this one run the [scripted trace](scripted.trace.jsonl) took 19.775 seconds, including 9.213 seconds on a rejected check. The [correct diff](correct.trace.jsonl) took 18.925 seconds. Guest startup and attachment occupied 15.550 and 11.545 seconds respectively. The intervals overlap other work. The machine was also compiling other targets. These are individual measurements, unsuitable for inferring a speedup. No real model, external charge or human review was involved.

Run `python3 -EsB scripts/audit_lanes.py` from the source root to reconstruct the examples and check the saved receipts. To repeat the live exercise, use the [matching Linux guest](../../../docs/RUNNER.md) and `python3 -EsB scripts/check_lanes.py ./bh --out /path/to/a/new/folder`.
