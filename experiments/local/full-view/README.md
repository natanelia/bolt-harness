# After all approved bytes are visible

The optional guided CPU setting repeatedly reread a single file on [the public welcome question](../../../evidence/development/local-restart/README.md). Evaluate a smaller output grammar once a complete, sealed read-only scope and its available citations are in the current request. All Rust permission, execution, model and output checks stay in force. This is an offline decoder experiment, separate from the app.

## First prototype withheld

The [single message](early.jsonl) on the public welcome fixture returned **blocked**. In the [same fixture after restarting a load](early-failure.json), the controller reported a proposed action unavailable to read-only investigations. In this initial attempt a missing field in the coverage test could send an unfamiliar observation back to the full controller grammar. The existing independent authority check still blocked the request. This is an implementation failure, regardless of what the model might have replied with a smaller set of choices. No private tasks were graded with this prototype. It must stay out of the product.

The first prototype can be audited using `6555d775eb3b29ecc8a4dc957384d2d1c3d952c1` and `python3 -ISB experiments/local/full-view/compare_reads.py --audit experiments/local/full-view/early.jsonl --probe`. The [current tests](test_complete.py) include six variations on incomplete observations where it differed from the standard permissions. The [revised prototype](complete.patch) leaves the standard mask in place in all six.

## Plan for the independent comparison

Use 12 independently authored, previously unseen synthetic projects committed at `a99a946`. Six have one source file, six have two. Compare [the supervised launcher](../../../integrations/local/native/README.md) from `c637d85` against the same launcher with the coverage rule. Test each with local prefix reuse off and on. The four combinations receive the **same natural question, files, default help, model, prompt policy and read-only permission**. No symbols, expected values or paths are added by the driver. No new permission, task memory, or tool result is shared across trials. Seed 427117 gives three randomized Latin squares. Four fresh runs per task give 48 sessions.

Keep the same Linux alpha.11 development executable, Q4_K_M Qwen2.5-Coder-1.5B-Instruct, llama-cpp-python 0.3.19 CPU, 4 GiB model process allowance, two threads on CPUs 0 and 1 and the reference chat template throughout. Each project uses a synthetic home with its own freshly prepared profile. The constructor verifies the model after submission. Measure time from message submission until the editor returns. Report setup, startup and exit separately. Other jobs may share the host. The terminal observer allows 240 seconds per task. Lost results, changed builds or journal inconsistencies invalidate a run.

A qualified delivery requires the exact requested value, an independently validated current reference covering the expected line, an answered receipt, zero exit, unchanged project and no other effect. Include every failure in time and usage. A complete citation can cover several lines. A syntactically legal answer can still fail this grade. Use the [previous reader](../launcher-reads/study.py) to check scope, references and token accounting. Report calls, input, output, reported local reused tokens and reporting coverage. Keep incorrect answers separate from abstentions. This trial concerns tiny source questions only. It cannot establish an efficiency default or a provider cache-hit rate.

## Reproduce

Use the pinned terminal with the [earlier read prerequisites](../launcher-reads/README.md). In two new folders named by `STANDARD` and `COMPLETE`, unpack only `integrations/local` from `git archive c637d852162739bb023e2ea4219f7809dbd13360 integrations/local`. From the second folder, apply this directory's `complete.patch` with `git apply`. Build each `integrations/local/native/Cargo.toml` using Rust 1.100.1 with `--release --locked --offline --target x86_64-unknown-linux-musl` and a separate fresh output directory. Put that folder's `bh-local` and the common `bh` alongside `integrations`. [The recorder](compare_reads.py) checks all six identities including the two Python sources in each build. Run the following from the main checkout with a new private output directory.

```sh
p=experiments/local/full-view
python3 -ISB "$p/test_complete.py" "$COMPLETE"
taskset -c 0,1 "$PYTHON" -IBu "$p/compare_reads.py" --standard "$STANDARD" \
  --complete "$COMPLETE" --gguf "$GGUF" --capture "$OUT/results.jsonl"
python3 -ISB "$p/compare_reads.py" --audit "$OUT/results.jsonl"
```

Use `--probe` for the public welcome question with both settings enabled. The recorded grade asks for a bare value, which that particular question does not explicitly request. Its probe is a plumbing check only.

The [revised public probe](welcome.jsonl) returned an answer with three calls. The test counted 696 reused tokens out of 1,241 input tokens. It did **not** establish an exact, cited bare-value delivery. The probe does not count in the 12-project trial.
