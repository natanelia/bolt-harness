# First prompt, input and memory

Bolt 5.0.0-alpha.8 · Linux x86-64 6.18.64 · Intel Xeon Platinum 8573C · Four CPU equivalents · Warm filesystem cache

## Launch

The [startup study](start.jsonl) used 100 measured pairs per entry point with eight copies of each release. Each launch opened a fresh pseudo-terminal. It looked for a complete prompt, sampled the controller, selected a synthetic source file and checked the exact preview transcript. The alpha.7 control used the same harness. Each number below is the median followed by p95.

| Entry point | Launch to prompt, ms | Prompt PSS, KiB | After preview PSS, KiB |
| --- | ---: | ---: | ---: |
| `bh` | 0.55 / 2.38 | 1,000 / 1,004 | 1,816 / 1,880 |
| `bh chat` | 0.54 / 2.49 | 1,000 / 1,004 | 1,816 / 1,880 |
| `bh tui` | 0.59 / 1.86 | 1,000 / 1,004 | 1,816 / 1,880 |
| `bh` on alpha.7 | 0.53 / 2.49 | 956 / 960 | 1,772 / 1,836 |

At the prompt, median file-backed PSS increased from 896 to 940 KiB for `bh`. Anonymous PSS was 60 KiB in both runs. The [uninterrupted study](preview.jsonl) skipped the first memory sample. Launch through the source preview took 2.18 / 4.58 ms for `bh`. Timings stop when output reaches the PTY. They exclude display paint, sign-in, model inference and repository execution.

## Input while tools run

A Linux terminal can echo a key while the line editor is suspended. The editor handles keystrokes once Bolt returns to its prompt. The [independent stress series](flood.jsonl) measured one keystroke halfway through each of 100 independent 500 MiB stderr streams and one more at each returned prompt. One warm-up was excluded. The harness drained output to bounded observations.

| Condition | Median | p95 |
| --- | ---: | ---: |
| [Idle editor](chat.json) | 0.087 ms | 0.993 ms |
| Linux terminal echo midway through each 500 MiB stream | 0.134 ms | 0.734 ms |
| First editor echo after returning to the prompt | 0.096 ms | 1.313 ms |
| [Stop to peer disconnect](flow.jsonl), paused PTY | 17.47 ms | 22.25 ms |
| Prompt after resuming output | 0.35 ms | 1.53 ms |

The peak sampled controller PSS during the independent runs was 1,772 KiB. The [single-stream test](streams.json) also measured 100 keys within one stream. Its separate required-output overflow test ended unresolved and prevented further dispatch. The echo measurements cannot establish when cancellation or an edit would complete inside another program.

## Retention

The [burst run](churn.jsonl) performed 100 rounds of three bounded pages from 4 MiB files per controller. The one-controller test delivered 300 pages and peaked at 672 KiB PSS at prompt samples. The ten-controller test delivered 3,000 pages and peaked at 4,832 KiB across their prompt samples. The largest per-controller final increases were 121 and 109 KiB respectively. Neither test ended with additional descriptors or threads.

PSS shares the cost of mapped files across running processes. Other long-lived terminals for retention measurements were open on this host. The launch trial used distinct executable copies. The burst run shared a binary, so multiplying the first table by ten would give a misleading estimate. These samples omit the producer, filesystem cache, kernel buffers, guest and system-wide peaks. The burst run does not establish 48-hour stability.

[Session navigation and replay](../../../docs/SESSIONS.md#history-and-resume-in-alpha8) and [Code Mode and named calls](CALLS.md) have their own timings. Recompute these summaries without running Bolt.

```sh
python3 -EsB scripts/audit_tty8.py
python3 -EsB scripts/audit_sessions8.py
```
