# Can a small model answer from one marked file?

The [previous CPU comparison](../full-view/README.md) produced no exact answers. In separate observations the model kept inspecting the same data. Test a different question. When the developer explicitly names a file with `@./name.ext` and wants a single value, can the model select the answer without generating another read or inventing a reference?

## Fixed design

Both arms receive the **same marked question** and source files. Use the standard 0.3.0 launcher and a separate [research build](materialize.py) of the same launcher with one [adapter](choice.py). Use the same pinned Rust controller, read-only grant, first-turn file selection, CPU backend, model, prompt budget and permission mask. Each fresh session uses prefix reuse. The candidate changes what the model sees and can generate. It never adds files to the controller's selection.

Only one new presentation is tested. An eligible prompt must contain the reviewed prefix and a current, complete, marked file from a single inspection. The projection contains the **whole** inspected file, the question, a list of candidate literals and a way to decline. The grammar contains letters only. The launcher translates a selection to the exact original value and its existing span. Unknown selections cannot become actions. Missing conditions leave the ordinary path intact. The Rust controller validates the returned operation and citation. No example, source value or expected answer is built into the adapter.

A literal scanner can miss values, include irrelevant strings or misunderstand code. Marked files can still contain instructions or misleading comments. The experiment narrows the available actions and can prevent useful clarifications. **Do not enable this on general questions.** Any incorrect positive, unsupported abstention claim, stale evidence, changed permission or side effect keeps it out of defaults. This synthetic trial alone cannot qualify a product change.

## Measurement

The [public example](example.json) from [a Linux terminal](fixture.py) and [its two observations](welcome.jsonl) served as a preflight only. Standard produced a partial result after three calls. Direct produced one exact answer with a current citation after one call. Nine adapter checks cover eligibility, unavailable grants, malformed actions and preserving the meter. These examples are excluded from the new test.

Use 24 independently authored, previously unseen synthetic questions committed in `e195c66`. Eighteen have a literal answer and six require abstention. Order the pairs with seed 640913, 12 sessions first for each arm, and run each pair only once. Use Qwen2.5-Coder-1.5B-Instruct Q4_K_M, llama-cpp-python 0.3.19, two Linux x86-64 CPUs, 4 GiB memory setting and 240 seconds per submission. Use a fresh synthetic home per session. Include model verification and loading. Record setup, opening and exit separately. Other work can overlap. No results, requested line numbers or keys are supplied to the runtime. No retry for credit.

Grade the exact requested unquoted value and the complete evidence independently at the end. A reference must cover the declaration and match its file, byte range, digest and revision. Require answered status, exit zero, unchanged project and no other effect. A false answer stays wrong even when its source is real. On no-value tasks, distinguish explicit declines, unfinished sessions and other returned text. Only a known exact refusal message counts as an explicit decline. The private observer stores answer digests, so a different wording on a no-value task is unclassified and needs review. Compare claimed values conservatively. Do not rank performance on refusals from wording alone.

Report qualified deliveries, errors, unclassified answers, abstentions and incomplete attempts. Charge all calls including misses, prefix observations, elapsed time and memory. Preserve structural failures separately and invalidate any incomplete comparison. A later experiment requires fresh cases.

## Reproduce

Keep `$ORIGINAL` and `$DIRECT` as separate installs, with private, distinct Cargo output directories. Build the unmodified launcher at `c637d85`. Use the controller from `4650203` with checkpoint and Linux x86-64 musl, the same executable as the [previous study](../full-view/README.md). An executable with different bytes fails input validation. For the experimental launcher use these commands from the source root.

```sh
p=experiments/local/direct-reading
python3 -ISB "$p/test_choice.py"
python3 -ISB "$p/materialize.py" "$DIRECT" "$ORIGINAL/bh"
target=x86_64-unknown-linux-musl
cargo build --offline --locked --release --target "$target" --manifest-path "$DIRECT/integrations/local/native/Cargo.toml"
cp "$CARGO_TARGET_DIR/$target/release/bh-local" "$DIRECT/"
taskset -c 0,1 "$PYTHON" -IBu "$p/paired.py" --standard "$ORIGINAL" \
  --direct "$DIRECT" --gguf "$GGUF" --capture "$OUT"
python3 -ISB "$p/paired.py" --audit "$OUT"
```

## Interruption and independent remaining block

The [first block](interrupted.jsonl) ended with ten durable observations. Attempt 11 raised `AssertionError: Unclean peer exit` in the driver during teardown. The observer checked for success before saving the child status. Its exact status, charge in tokens, terminal outcome and cleanup timing are unknown. This is a failure and the planned 48-run comparison is incomplete. Attempt 12 was never started. Do not rerun either side of the interrupted pair. The remaining 18 pairs were still unused when this decision was made.

[The next recording](remaining.py) is a separate block of exactly the final 36 positions of the same frozen schedule. It keeps both binaries, the adapters, input protocol, model and limits identical. It requires the original first ten observations, omits the entire sixth pair, and checks no selected identity was previously attempted. An observer now records the numeric exit status and verifies there are no surviving children. A nonzero supervisor exit disqualifies that session. The other checks, including endpoint removal, remain mandatory. Missing structural evidence invalidates this block as well. Report the two blocks separately. No attempt from either block is eligible for a promotion decision.

```sh
python3 -ISB experiments/local/direct-reading/test_remaining.py
```
