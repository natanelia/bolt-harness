# A shorter private draft conversation

A small model made [two incorrect saves](../fresh-questions/README.md#result-on-twelve-new-projects) when it could edit and close in the same call. This experiment limits a new, short presentation to Sandboxed conversations. The controller can receive a cited answer or a proposed private line replacement. A separate turn sees the private result and expired spans. No adapted request can combine an edit with a final answer or dispatch a host operation. The experiment is off by default.

For one named source file on a fresh Sandboxed request, [the peer](adapter.py) checks the complete [named file constraints](../named-file/adapter.py) and instructions before presenting the request. The model chooses what to do, which unique line to edit, all new text and any answer. Unfamiliar inputs, permissions, multiple files, additional observations or unsupported checks retain the original peer. The model can ask for tools to leave the shorter presentation. That next decision follows the full policy and grammar. This does not turn an ordinary Trusted session into a read-only session.

A private draft can still be wrong. The [isolated worker](worker.py) uses the same limits, prompt, evaluator, controller and downgrade check as the [cross-folder trial](../cross-folder/README.md). It compares the actual decoder inputs to the planned byte and grammar digests before evaluating. The external test harness refuses a model edit that fails its independently specified before/after. These extra controls only exist in the experiment. They are not a general-purpose verifier.

## Reproduce

Use the pinned Linux app, Python, CPU model and Bubblewrap setup in the cross-folder trial. Start with a new output directory. Run from the repository root.

```sh
lab=experiments/local/private-tools
python3 -ISB "$lab/test_private.py"
python3 -ISB "$lab/trial.py" --audit "$lab/scripted.jsonl"
taskset -c 4 "$PYTHON" -IB "$lab/trial.py" --binary "$BH" --capture "$OUT/scripted.jsonl"
taskset -c 2,3 "$PYTHON" -IB "$lab/trial.py" --binary "$BH" --gguf "$GGUF" \
    --scripted "$OUT/scripted.jsonl" --capture "$OUT/native.jsonl"
python3 -ISB "$lab/trial.py" --audit "$OUT/native.jsonl" --scripted "$OUT/scripted.jsonl"
```

The [scripted trial](scripted.jsonl) delivered the exact citation and private patch, preserved both originals, withheld the decoy and enforced all three downgrades. The question used 1,241 instead of 3,273 bytes and the edit used 2,140 instead of 6,105 bytes of prompt content. This measures only the content of the projected messages. The controller still sends the full original request over the local socket. No inference tokens are billed or simulated by the scripted test.
