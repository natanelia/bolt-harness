# Ctrl-C with a blocked client

On Linux x86-64, all 100 measured alpha.9 processes returned **130** on interrupt. All 100 alpha.8 processes returned **5**, the partial-result code. Both recorded the cancellation locally. The client received no complete terminal event in either version, so a stream-only consumer must treat the task outcome as unknown.

| Build | Exit code | Correct exits | Median ms | p95 ms |
| --- | ---: | ---: | ---: | ---: |
| Alpha.8 | 5 | 0 / 100 | 1,256.995 | 1,267.126 |
| Alpha.9 | 130 | 100 / 100 | 20.244 | 26.209 |

These are signal-to-process-exit times. A Linux pidfd reported exit in every trial. Each pair used the same synthetic TypeScript source, with a new home, state folder and process for each run. The two launch orders each appeared 50 times. The sample excludes one warm-up pair and a separate two-pair pilot.

The driver filled a 4,096-byte output pipe, left a second decision queued and delivered SIGINT. It verified the exact visible prefix, the absence of a complete event and the exit status. After exit it reopened each journal through `bh review` and `bh recover`. Both versions preserved the expected cancelled receipt with only one decision and no completed answer, replay, grant restoration or source change. Recovery time is outside the table.

The [paired records](interrupt.jsonl) cover this blocked reader alone. The [single-command checks](client-output.jsonl) cover other output losses and the [interactive example](../offline/cancel.json) exercises a responsive client.

```sh
python3 -ISB experiments/terminal/paired-output/paired.py \
  --audit evidence/alpha9/terminal/interrupt.jsonl
```

See [measurement details](../../../experiments/terminal/paired-output/README.md) for the exact driver, pilot, identity checks and launch conditions.
