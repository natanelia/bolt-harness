# A shorter private draft conversation

**Retired experiment.** See the [eight-task results and worker interruption](#transfer-outcome). Use the recorded audit for review.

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

## Measured on two development examples

Both the ordinary [named-file decoder](../named-file/native.jsonl) and the [compact form](native.jsonl) returned the right number and an exact private draft, then refused the sibling after a downgrade. The compact form used **942 input and 46 output tokens**, down from 2,330 and 154. It still needed five model decisions across the two tasks.

| Request | Prior input / output | Compact input / output | Compact setup | Compact task |
| --- | ---: | ---: | ---: | ---: |
| Read a sibling constant | 806 / 45 | 345 / 15 | 5.07 s | 13.00 s |
| Change one of two equal rates | 1,524 / 109 | 597 / 31 | 3.40 s | 24.01 s |

The largest compact peer peak RSS was 2,365,804 KiB. The maximum sampled controller PSS was 5,836 KiB. These are separate counters. Both runs used the local CPU decoder, no prefix reuse and no paid requests. They ran at different times on a shared host. These two development cases cannot establish a speedup, transfer rate or default. [Frozen plan for independent tasks](TRANSFER.md)

```sh
lab=experiments/local/private-tools
python3 -ISB "$lab/trial.py" --audit "$lab/native.jsonl" --scripted "$lab/scripted.jsonl"
```

## Transfer protocol

[Study](study.py) uses all eight [independent tasks](../fresh-sandbox/README.md), the original grader, unchanged controller, absolute timeouts, model, CPU count, decoys and sibling denials. It verifies the original fourteen scripted controls before proceeding, then exercises the shorter form on each of the eight positive scripts in fresh terminals. [All twenty steps](transfer-script.jsonl) could be expressed in the new vocabulary. Both the original and the short opening of every native conversation must match their scripted digests.

The [worker](study_worker.py) has no answer or expected edit during inference. Each step retains an original controller digest, a planned model prompt and grammar digest, and the actual decoder input where available. The original worker's scope filter runs on the full translated action. Extra decoder calls or a change to the prompt, limits, usage or projected action stop the trial. The independent grader still reads the final on-disk originals, reviewed private patch, current citations and outcome. Lost or unfinished attempts retain their place in the denominator.

```sh
lab=experiments/local/private-tools
python3 -ISB -m unittest discover -s "$lab"
python3 -ISB "$lab/study.py" --audit "$lab/transfer-script.jsonl"
taskset -c 4 "$PYTHON" -IB "$lab/study.py" --binary "$BH" --capture "$OUT/control.jsonl"
taskset -c 2,3 "$PYTHON" -IB "$lab/study.py" --binary "$BH" --gguf "$GGUF" \
    --scripted "$OUT/control.jsonl" --capture "$OUT/trial.jsonl"
python3 -ISB "$lab/study.py" --audit "$OUT/trial.jsonl" --scripted "$OUT/control.jsonl"
```

## Transfer outcome

**Retire the shortcut.** It completed two of eight [independent tasks](transfer-native.jsonl), down from three with the [named-file grammar](../fresh-sandbox/README.md#result-with-the-named-file-decoder). The two correct answers (01 and 03) both came on questions missed by that earlier decoder. It lost both prior correct answers and the one completed change. No private edit reached Bolt. On three requests the model asked for tools, returned to the ordinary format, then proposed an edit without a valid inspection. The worker refused each of those proposals.

| Observed across eight attempts | Compact form |
| --- | ---: |
| Exact cited answers | 2/4 |
| Exact private deliveries | 0/4 |
| Confirmed unchanged sources and downgrades | 7/8 |
| Receipts with all observed decode counts | 7/8 |
| Decisions using shorter content | 11/14 |
| Prompt content before / after | 34,222 / 22,565 bytes |
| Observed input / output tokens | 5,555 / 271 |
| Controller-reported turns | 11/14 |
| Peak sampled controller PSS | 5,824 KiB |
| Largest observed worker RSS | 2,411,960 KiB |

Timing includes 35.69 s of observed setup and 256.37 s of tasks on the seven retained receipts plus 19.06 s for the worker interruption. The missing receipt counts as a failure. Its token and memory counters are unknown. The arms ran at different times on a shared host. This is a development result.

**Worker interruption.** Both experiments lost a worker on case 07. In two separate [diagnostic repetitions](diagnostic.txt) the Linux worker exited with status 139 on its second decode, following the first inspection. Neither diagnostic run produced a second action. They took 41.40 s and 21.17 s. No grade was replaced. The exact cause is unconfirmed. Both experimental decoders put literal source lines in the grammar. Keep these experiments out of the app. Future work should select a numbered line without including source text in the decoder grammar.

```sh
lab=experiments/local/private-tools
python3 -ISB "$lab/study.py" --audit "$lab/transfer-native.jsonl" --scripted "$lab/transfer-script.jsonl"
```
