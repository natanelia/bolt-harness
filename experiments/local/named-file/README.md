# Keep the named path and source span in the grammar

**Retired experiment.** The [additional trials](../private-tools/README.md#transfer-outcome) recorded an early worker exit. Keep this decoder out of real projects.

The [initial decoder](../cross-folder/README.md) and the [permission-aware subset](../sandbox-actions/README.md) missed both development cases. The model picked an invalid read, tried an edit with no source evidence or read repeatedly. Can a small CPU model do better when the local runtime constrains the *arguments* that are already known?

This is an experimental [decoder option](adapter.py) for a fresh Sandboxed request, separate from the shipped peer. The original user goal, policy, permission, project, schema identity, prompt bytes, sampling settings and action format stay unchanged. The processor has no task list, expected answers or replacement rules. It never invokes a tool or supplies new text.

1. When a message contains a single unambiguous explicit source path, offer a read of its first 100 lines. The model can also finish or ask for available tools or workspace information. It must choose the read to inspect the file.
2. After a complete matching read, allow a cited answer with the current span. If private editing is allowed, the model can also choose a unique original line and generate new text. The line excludes its original line ending. Only the old bytes come from the runtime. The unmodified controller still checks the exact targeted edit.
3. After the edit, exclude expired references. The model can finish or ask for more information. A discovery or any unmatched state restores the regular presentation on the next decision. Unsupported paths, incomplete views, absent scope, changed policy, new schema or multiple observations outside these cases preserve the incoming grammar.

A path in a message may describe a file the developer wants left alone. An assignment may be irrelevant or commented out. Even a syntactically valid change can be wrong. Keep the explicit alternatives, measure refusals and recheck the real result independently. An output restriction by itself authorizes nothing.

## Reproduce

Use the same offline Linux x86-64 setup as the [two original cases](../cross-folder/README.md#local-requirements). The [recorded preflight](scripted.jsonl) uses a complete read and one exact line edit. It requires the current cited value, exact private patch, unchanged originals, a withheld near match and three successful downgrades. The native trial has the same independent allow-list. The worker checks the prompt and selected grammar at the decoder and records digests. It never records prompt bodies.

```sh
lab=experiments/local/named-file
python3 -ISB "$lab/test_named.py"
python3 -ISB "$lab/trial.py" --audit "$lab/scripted.jsonl"
taskset -c 4 "$PYTHON" -IB "$lab/trial.py" --binary "$BH" --capture "$OUT/scripted.jsonl"
taskset -c 2,3 "$PYTHON" -IB "$lab/trial.py" --binary "$BH" --gguf "$GGUF" \
  --scripted "$OUT/scripted.jsonl" --capture "$OUT/native.jsonl"
python3 -ISB "$lab/trial.py" --audit "$OUT/native.jsonl" --scripted "$OUT/scripted.jsonl"
```

Both tasks are exposed. Exact delivery on additional independently authored cases is the relevant comparison. Count all decisions and tokens, including work withheld by the study, and leave unsupported use cases visible. One more successful synthetic edit would justify further evaluation only.

## Observed development result

[Both CPU attempts](native.jsonl) succeeded on the two previously exposed cases. The model read the right sibling and returned the correct number with its citation. In a separate chat it produced the exact 94-byte private patch, keeping the other equal-valued setting intact. Neither checkout was written. Both subsequent Read only checks denied access to the sibling. The patch correctly remained partial because no independent behavior check had run.

| Request | Decisions chosen by the model | Reported input / output | Setup | Task |
| --- | --- | ---: | ---: | ---: |
| Question | Inspect, finish | 806 / 45 | 8.42 s | 48.01 s |
| Private edit | Inspect, change, finish | 1,524 / 109 | 8.02 s | 94.98 s |

The model process reached about 2.29 GiB peak RSS. The sampled Rust controller used 5,820 and 5,832 KiB PSS respectively. These counters measure different things. The single runs on two shared CPU threads used no prefix reuse. Compare the observed outcomes with the previous approaches, which each failed these cases. The cases were used in development and remain ineligible for a quality claim.

Replay with `python3 -ISB experiments/local/named-file/trial.py --audit experiments/local/named-file/native.jsonl --scripted experiments/local/named-file/scripted.jsonl`.
