# Can the same offline CPU model deliver a change through four different clients?

These experiments put the same Qwen2.5-Coder-1.5B-Instruct Q4_K_M decoder behind Bolt, Pi, Codex and Claude Code on Linux x86-64. They ask whether the *delivered answer or saved files* match an exact expectation. They can reveal a problem in a prompt, adapter or controller. They cannot rank the products on real project work, vendor models or ordinary account settings. The [offline timing study](../../evidence/alpha10/RESULTS.md) asks a different question with scripted model replies.

[Pilot results with actual local inference](../../evidence/alpha10/transfer/README.md) · [Machine-readable grades](../../evidence/alpha10/transfer/outcomes.json)

## Before running

Use the [Bolt and Pi](bolt-pi-transfer/README.md), [Codex](codex-transfer/README.md) and [Claude Code](claude-transfer/README.md) adapters, approved local binaries and the pinned weights. Run the control captures first. Use one private folder and name each file `ARM-STAGE.jsonl` as below. The short names used in individual recipes can be changed with `--capture` for Bolt or `--out` for the other clients. Keep unsuccessful attempts separately and use a new name for each new capture.

| Arm | Scripted | Tokenizer | Inference |
| --- | --- | --- | --- |
| `bolt-default` | Required | Unavailable | Ordinary chat |
| `bolt-guided` | Required | Unavailable | Guided opening and grammar |
| `pi` | Required | Required | Isolated Messages adapter |
| `codex` | Required | Required | Isolated Responses adapter |
| `claude` | Required | Required | Isolated Messages adapter |

Every control must complete **all eight** cases with its scripted outcome. This includes the preflight for the regular expression, command or structured-tool translation the client needs. The tokenizer preflights measure the scripted path only. A scripted outcome provides no evidence of model quality. Run one arm at a time on CPUs 2 and 3. Do not mix its timings with an older release or an arm configured with different weights. Keep every attempt including quota exhaustion, adapters declining unsupported actions and incomplete answers.

## Replay without a model

From the repository root, set `OUT` to the private folder. The preflight command replays eight files, then the full report adds five inference files. The readers need Python 3.11 or newer on Linux and the checked-out source. No client, network, decoder or model file participates in replay.

```sh
python3 -ISB -m unittest discover -s scripts -p test_report_transfer10.py
python3 -ISB scripts/report_transfer10.py "$OUT" --controls
python3 -ISB scripts/report_transfer10.py "$OUT"
```

Each adapter rechecks its own record format in a separate Python process. The [report](../../scripts/report_transfer10.py) checks task order, control success, the model digest, two threads, 512-token batches, the context and output limits, temperature, no prefix reuse and the same task limits. The case list gives the order for each arm’s `saved_or_answered` array. Raw files include no free-form task text. Digest checks detect changes and inconsistent records, without authenticating the producer.

## What counts

Each three-file project has a question about a value and a request to change it. A correct answer must give the value and the reference to the exact source line. A repair requires the exact resulting project and delivery through the client. Read-only refusals, a valid-looking edit proposal, an intermediate patch and a final answer after a rejected save earn no credit. A Bolt direct save remains unverified even when it matches the expected file, since the task includes no project test contract.

Use **exact delivery count** as the primary measure. Display answer and save counts separately, then status, missing reports, observed usage and elapsed time. Charge every attempt. No report means unknown usage. Avoid efficiency ratios for an arm with missing usage or no successes. Do not infer cost or cache hits.

There are only four known fixtures, in a fixed order with repeated ancestry. The interfaces differ. Bolt launches a fresh private peer per task and sends a constrained action request. The other clients run with their own instructions and tools through restricted translations. They share one loaded decoder across their eight cases while discarding generation state between requests. `total_us` includes peer launch on every Bolt attempt and one decoder setup for each other client. `includes_setup_us` is that part of the total. The handling of interruptions, private file operations and client startup also differs. These times describe each path and cannot isolate harness overhead. There is no matched offline route for Antigravity in this study.
