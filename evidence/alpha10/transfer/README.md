# One local model, four coding clients

28 December 2026 · Linux x86-64 · [Protocol and scoring](../../../experiments/local/TRANSFER10.md)

**One exact answer and zero exact saves in 40 attempts.** The same Qwen2.5-Coder-1.5B-Instruct Q4_K_M CPU model ran through each interface. Bolt guided answered the Python question with the expected value and source reference. It missed the other seven tasks. On these exposed cases, fast scripted results were a poor predictor of the model completing the work.

## Actual inference

| Interface and trace | Correct cited answers | Correct saves | Usage reports / requests | Input / output tokens reported | Total seconds (including setup) |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Bolt default](bolt-default-inference.jsonl) | 0/4 | 0/4 | 9/12 | 3,496 / 487 | 821.50 |
| [Bolt guided](bolt-guided-inference.jsonl) | 1/4 | 0/4 | 11/11 | 10,838 / 326 | 672.52 |
| [Pi](pi-inference.jsonl) | 0/4 | 0/4 | 9/9 | 10,289 / 579 | 505.32 |
| [Codex](codex-inference.jsonl) | 0/4 | 0/4 | 0/8 | Unknown | 1,233.24 |
| [Claude Code](claude-inference.jsonl) | 0/4 | 0/4 | 7/8 | 20,169 / 238 | 1,018.61 |

- The default Bolt model tried a change first on all eight tasks. Four attempts were blocked, three lost provider responses at the limit and one produced an incomplete proposal. With the guided presentation, the model never attempted a change. Three fixes ended with an answer and one repeated a read. A terminal answer earned no repair credit.
- Five Pi and six Claude Code runs requested a tool action outside the restricted adapters' scope. The remaining Pi runs delivered three incorrect responses. Claude Code delivered one incorrect response and reached one deadline. All eight Codex runs hit the per-call deadline before reporting tokens.
- Every arm had two CPU threads, the same weights, no prefix reuse, up to four requests and two edits per task, a 150-second call limit and a 240-second task limit. No account, project data or paid model was used. The host also ran separate CPU trials and a background memory test. Elapsed times include unsuccessful work. Missing token counts are unknown.
- Use this test to evaluate presentations and adapter limits. The clients received different tool interfaces, client instructions and setup costs. Bolt started a fresh peer for each task. The others shared a loaded model across tasks and cleared its state. Four related projects in a fixed order cannot establish a product ranking or performance with the clients' own models.

[All grades and usage coverage](outcomes.json) · [Scoring and reproduction](../../../experiments/local/TRANSFER10.md)

## Scripted controls

Four small synthetic projects each pose one question and one repair. Every scripted control delivered the exact four cited answers and four file changes. The scripted paths take 20 Bolt decisions with default presentation, 12 with guided presentation and 28 each for Pi, Codex and Claude Code. Guided Bolt can begin with an inspected span and stop after a successful edit. The other adapters require a directory listing and read. These are prescribed choices. None of the counts establish how a model will behave.

| Interface | Scripted | Tokenizer preflight | Prompt range | Total input for 28 scripted calls |
| --- | --- | --- | ---: | ---: |
| Bolt default | [8/8](bolt-default-scripted.jsonl) | Unavailable | — | — |
| Bolt guided | [8/8](bolt-guided-scripted.jsonl) | Unavailable | — | — |
| Pi | [8/8](pi-scripted.jsonl) | [8/8](pi-tokenize.jsonl) | 960–1,540 | 34,777 |
| Codex | [8/8](codex-scripted.jsonl) | [8/8](codex-tokenize.jsonl) | 8,781–9,415 | 253,679 |
| Claude Code | [8/8](claude-scripted.jsonl) | [8/8](claude-tokenize.jsonl) | 2,790–3,281 | 84,354 |

The tokenizer uses the Qwen2.5-Coder-1.5B vocabulary and chat template on each recorded request. It counts the client instructions, constrained tools and translated history, with no cached prefix or generation. Tool sets and adapters differ. The counts do not correspond to vendor invoices or normal signed-in sessions. The two Bolt controls use scripted zero usage. Zero would be misleading as a vocabulary count.

The first three single-task Claude Code setup attempts stopped before a decision when `--bare` omitted the required listing tool. The accepted adapter uses normal print with an empty profile in a fresh network namespace and the same tool restrictions. Both questions and edits were checked before starting the full trials. The [adapter notes](../../../experiments/local/claude-transfer/README.md) document the difference.

Check the eight control files alone with `python3 -ISB scripts/report_transfer10.py evidence/alpha10/transfer --controls`. Validate all 13 captures and the stored summary with `python3 -ISB scripts/report_transfer10.py evidence/alpha10/transfer --check`. These are exposed fixtures. Replaying them uses no paid service, client or model.
