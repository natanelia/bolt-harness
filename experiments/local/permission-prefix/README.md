# Does changing permission lose the local prompt prefix?

This offline development experiment separates two questions. Does the Linux controller keep one cache identity across permission changes? How many tokens does the CPU backend actually skip when it sees those requests in sequence?

[Alpha.11 results](../../../evidence/alpha11/prefix/README.md) · [Paired observations](../../../evidence/alpha11/prefix/paired.jsonl) · [Alpha.11 scripted control](../../../evidence/alpha11/prefix/scripted.jsonl) · [Earlier alpha.10 result](../../../evidence/alpha10/prefix/README.md)

## What happens

[The recorder](wire.py) opens a single real `bh chat` terminal in a new temporary project containing one two-line file. It follows the [permission test](../../../formal/check_permissions_runtime.py) through every ordered pair of Read only, Trusted, Sandboxed and Full access. The fixture fixes `--help-level minimal` and `--max-decisions 2`. The 17 selections include four reselections. Each creates a new authorization generation. Each submission is an explicit `/ask`. Only a fixed source inspection and a cited answer can reach the controller. All replies report zero synthetic input and output. There are no model-generated actions, edits, shell commands, guest runs or external services.

The local socket uses [the peer's authenticated exchange](../../../integrations/local/peer.py), with the target model identity and prefix capability set to obtain actual request frames. The first 34 requests must share one scope and one ordered schema and instruction prefix. After `/forget`, one more question must use a different scope under the same permission. The driver checks all 18 read-only receipts, confirms that the file is unchanged and stops the dispatcher. A scripted capture ends here.

[Paired capture](prefix.py) repeats this fixture. It keeps the same client alive and holds the 36 fresh authenticated presentations in memory for two passes through one local CPU model. The first pass clears KV state before every request. The second lets the peer keep its single previous prompt. Both use the production chat template, schema, identity, native cursor checks and 30-second idle expiry. The experiment limits generation to **one discarded token** per request. The decoder cannot send results to Bolt. No raw prompts, token arrays, generated text, socket paths, keys or scope strings go into the JSON Lines.

## Reproduce from the repository root

Use a trusted Linux x86-64 host and Python 3.11 or later. Set `BH` to the pinned unsigned Linux preview, `PYTHON` to a trusted interpreter with CPU-only `llama-cpp-python==0.3.19` and `GGUF` to the preinstalled Qwen2.5-Coder-1.5B-Instruct Q4_K_M weights. [The alpha.11 entry point](preview11.py) pins the executable and peer. The model digest, stable envelope and [request checks](wire.py) are unchanged from alpha.10. The historical entry point remains available for replay. The native capture uses CPUs 2 and 3 or 0 and 1, two threads, 512-token batches, a 16,384-token context and a 4 GiB address-space limit on the driver. No download is attempted.

```sh
set -eu
umask 077
lab=experiments/local/permission-prefix
out=$(mktemp -d)
python3 -ISB -m unittest discover -s "$lab" -v
python3 -ISB "$lab/preview11.py" --binary "$BH" --capture "$out/scripted.jsonl"
taskset -c 0,1 "$PYTHON" -IBu "$lab/preview11.py" --binary "$BH" \
    --gguf "$GGUF" --scripted "$out/scripted.jsonl" --capture "$out/paired.jsonl"
python3 -ISB "$lab/preview11.py" --audit "$out/paired.jsonl" --scripted "$out/scripted.jsonl"
```

Unit tests use the fake CPU binding. Scripted capture needs no weights. Replay uses no model or terminal. A fresh capture requires a new path. Preserve interrupted files for diagnosis. Capture checks actual scope changes and native token IDs. Replay validates the recorded transition sequence and counts. Missing samples, inconsistent accounting, changed driver inputs or a missing terminal digest fail replay. The digest detects ordinary corruption and cannot prove who captured the evidence.

## Read the results

Each decoder record gives one prompt's token count, its first native evaluation length (`evaluated`), the peer's skipped count (`cached_input_tokens`), the exact adjacent token match (`common`), expiry and duration. The two passes must see identical input token IDs at each position. Every input token must be accounted for as evaluated or reused. The binding always evaluates at least the final prompt token. Even matching tokens cannot be reused on the first request, after a scope change or on expiry.

The `retain` summary separates three measures.

* **Request hits** divide `hits` by `eligible_requests`. A single skipped token counts as a hit. There are at most 34 eligible requests.
* **Eligible token coverage** divides `cached_input_tokens` by `matched_tokens`. The denominator includes only allowed matches, even when the backend misses them.
* **Share of all input** divides `cached_input_tokens` by `input_tokens`. This includes first turns and changing content.

A zero denominator gives an undefined ratio. Use `breakdown.changed` for the twelve real permission changes. The four reselections and eighteen within-task continuations are separate. `after_forget` must have zero hits.

These are one synthetic dialogue and back-to-back numerical replays. They omit the developer's idle time. `setup_ns` measures backend loading. `cold_ns` and `retain_ns` sum inference intervals including rendering, sampling and peer checks. The forced resets between cold calls are outside these intervals. Order is fixed. Timings are diagnostic. This cannot establish live account caching, model quality, billing savings, end-to-end speed or cache behavior on other workloads.
