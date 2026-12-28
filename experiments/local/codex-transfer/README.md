# Codex CLI with an offline CPU model

This compatibility check uses the [same eight generated tasks](../../../evidence/development/local-transfer/README.md)
and exact answer, citation and file checks as the Pi adapter. No signed-in account, external service or real
project participates. These exposed fixtures and the constrained adapter cannot establish a product ranking.

## Reproduce from the repository root

Unit tests and replay use the Python standard library. The tests simulate both sides of the private protocol.

```sh
lab=experiments/local/codex-transfer
python3 -ISB -m unittest discover -s "$lab" -v
```

Capture requires the [pinned Linux x86-64 lab](../../../docs/CLI_LAB10.md), including bubblewrap with unprivileged
user namespaces, the installed Codex CLI 0.172.0-alpha.2 package at `/opt/codex` and the system Python 3.13
runtime. The optional `taskset -c 4 nice -n 10 python3 -ISB "$lab/transfer.py" --smoke` runs one scripted repair.
It produces no reusable evidence. A failed sandbox has no host fallback.

For full captures set `PYTHON` to a trusted interpreter with the CPU build of `llama-cpp-python==0.3.19`.
Set `GGUF` to the preinstalled Qwen2.5-Coder-1.5B-Instruct Q4_K_M file with SHA-256
`cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046`. No inputs are downloaded.
Each stage needs fresh output paths. Keep incomplete attempts for diagnosis.

```sh
umask 077
WORK="$(mktemp -d)"
taskset -c 2,3 "$PYTHON" -IBu "$lab/transfer.py" --capture scripted \
  --out "$WORK/codex-scripted.jsonl"
taskset -c 2,3 "$PYTHON" -IBu "$lab/transfer.py" --capture tokenize --gguf "$GGUF" \
  --scripted "$WORK/codex-scripted.jsonl" --out "$WORK/codex-tokenize.jsonl"
taskset -c 2,3 "$PYTHON" -IBu "$lab/transfer.py" --capture inference --gguf "$GGUF" \
  --scripted "$WORK/codex-scripted.jsonl" --tokens "$WORK/codex-tokenize.jsonl" \
  --out "$WORK/codex-inference.jsonl"
python3 -ISB "$lab/transfer.py" --audit "$WORK/codex-inference.jsonl" \
  --scripted "$WORK/codex-scripted.jsonl" --tokens "$WORK/codex-tokenize.jsonl"
```

Each file also replays by itself with `--audit FILE`. Supplying the controls verifies their digests and all
prerequisite rows. The scripted and tokenizer controls must pass all eight tasks before inference. The tokenizer
counts chat-template inputs on the scripted path, without generating tokens. Real inference uses two threads,
512-token batches, a 16,384-token context, a 4,096-token reply ceiling, temperature zero and no prefix reuse.
One model loads per arm. Each attempt allows four decisions, two edit calls, 150 seconds per decision and
240 seconds total, with a separate 4 GiB address-space ceiling per process. Timing includes CLI startup and
namespace teardown. Model setup is recorded separately. Missing usage remains unknown.

## Scope and grading

Each task gets a fresh Linux namespace, synthetic home and isolated loopback Responses endpoint. Only a generated
read-only directory or writable memory filesystem appears at `/work`. The adapter preserves the CLI instructions,
conversation and advertised tools. It asks the CPU model for structured actions and maps them to a fixed listing,
a full read of a generated file or Codex’s native patch handler through `exec_command`. A patch requires a confirmed
read and unique, disjoint literal replacements on simple assignment lines. The gate rejects shell strings and
unapproved paths. No project code runs.

Each tool must return a linked success on the next request. The worker also checks the CLI’s JSON events and
the actual final project bytes. A question needs the correct value, assignment line, confirmed target read and
unchanged files. A repair needs a confirmed target read and edit, exact final files and a delivered response.
Records retain action classes, generated paths, hashes, counters and failure status. Replay checks the ordered
records and recomputes grades and totals. Raw CLI output, prompts and model text stay out of the archive.
