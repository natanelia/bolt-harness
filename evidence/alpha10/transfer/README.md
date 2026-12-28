# Local CPU model controls

28 December 2026 · Linux x86-64 · [Protocol and scoring](../../../experiments/local/TRANSFER10.md)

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

Check these eight files from the repository root with `python3 -ISB scripts/report_transfer10.py evidence/alpha10/transfer --controls`. These are exposed fixtures. Replaying them uses no paid service, client or model.
