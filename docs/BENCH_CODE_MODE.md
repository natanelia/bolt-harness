# Measuring a dependent search and read

Run these commands from the repository root with Python 3.11 or later on Linux. Use the same release binary for both paths. The sample path must be new.

```sh
python3 -EsB scripts/test_bench_code_mode.py
python3 -EsB scripts/bench_code_mode.py target/release/nymcode --pairs 100 --out code-mode.jsonl
python3 -EsB scripts/bench_code_mode.py --audit code-mode.jsonl
```

The local Python client asks NymCode to cite a six-line discount calculation among eight generated TypeScript files totaling 122,461 bytes. It searches for `region apply_discount`, which occurs in both region markers. The two hits determine the file and range. A single-line search citation would miss the calculation.

Both paths start a fresh `nymcode ask --provider session --code-mode --context shop` process with the same read-only selection and a new private home. The ordinary client sends two `inspect` actions. [Code Mode](CODE_MODE.md) runs the same search and dependent read inside a single `run` action. Both clients then send `finish` with the returned span. One warmup pair is recorded and excluded. A seeded shuffle balances which path runs first.

- `tools_ns` runs from the parsed first decision prompt through the read result and its next prompt. It includes JSON encoding, pipe traffic, NymCode work and Python parsing. The ordinary client chooses the range in Python. The Code Mode client sends a prewritten program and NymCode chooses the range.
- `process_ns` covers process launch through exit, including setup and the final answer. Positive paired differences mean Code Mode took less time. `pss_kib` is NymCode’s sampled controller peak. It excludes the client.
- `decisions` includes `finish`. `wire_bytes` counts the tool requests, observations and following prompts with JSON Lines framing. It excludes startup, `finish` and the receipt. Request and reply sizes are reported separately.
- After each timed run, `nymcode explain` must return the same receipt and both supported lookups. The offline audit reconstructs the source revision, tool transcripts, evidence digests and exact reference. It checks the schedule and elapsed intervals without starting NymCode.

No live model, provider account, guest or project code participates. The benchmark measures local protocol overhead with scripted choices. It cannot establish model latency, token savings, billing or performance on a broader task mix.
