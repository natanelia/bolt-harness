# Can a marked source remove a model decision?

A developer can write “Compare @../billing/rate.py:12 with @./total.py:3” in Sandboxed chat. [The alpha.11 controller](../../../src/agent/sandbox.rs) already checks each selected file, opens exactly those lines and adds the selection as one observation before inference. The experiment asks two separate questions.

1. What changes if the user explicitly points at a real file in the request?
2. Given that **same** marked request and first observation, does a small model benefit from a simpler way of returning an answer or private edit?

## Protocol frozen before the independent cases

Use three presentations on the same [source build](../../../docs/STATUS.md), local CPU model and four-decision budget. Every task starts a new terminal, fresh worker and synthetic project. All use **Sandboxed** chat, including questions. No path switches, prefix reuse, project code execution, paid requests or grader feedback. The worker can only propose actions. It cannot see the fixture folders or grader. The controller gets read-only mounts and an isolated state directory. Each run must leave the project and sibling untouched and refuse a sibling preview after a downgrade to Read only.

| Arm | User input | First observation | Decoder |
| --- | --- | --- | --- |
| Plain | File named in the request | None | Bolt Local 0.2 permissions |
| Marked | Explicit @ reference, sometimes with the relevant line or range | Controller inspection | Same permissions |
| Lines | Same as Marked | Same as Marked | Experimental line actions where eligible |

The first comparison includes extra developer help. An explicit line can reveal the location the agent otherwise has to find. The second comparison isolates presentation under the same request, evidence and grading. Neither measures human review time. A private change can count as correct in this trial while the product still reports it as an unverified draft. The experiment grants no publication rights.

**Experimental decoder.** The [adapter](adapter.py) only accepts a fresh exact inspection on the pinned local model, instructions, tool definition and permissions. It checks the copy, scope, source path, revision, line numbers, state and budgets. It declines a different session, cache slot, prior goal, tool, hook, test, multiple selections or unknown field. Five fixed schemas cover a cited answer, a private line replacement, a closing summary and a way back to ordinary tools. File contents and paths never become grammar rules. The model provides the whole value or line, including indentation. A number must fall within the current selection. Bolt adds the file and line the model chose to its answer. An exact replacement requires one unambiguous, nonempty preimage and a later turn to close. It cannot be combined with a save or a verification claim. An invalid translation is withheld and charged as an attempted decode.

**Judge.** Twelve [independent tasks](../marked-holdout/) with six read questions and six private changes. The trial orders the six possible permutations once within each group. The required outcomes are the exact value with a current citation or a closed, byte-exact private patch. The [driver](study.py) reconstructs every permitted source reference from the actual contents, permissions, byte bounds and revision. It checks exact patch, manifest, prior file and private receipt via the existing [grader](../fresh-sandbox/grade.py) before calling the independent judge. The judge sees the real answer on capture. Replay uses only its exact digest or nonempty status, checked against the real grade at capture. The worker rejects any proposal to edit a read task or operate outside the one permitted target. Count all attempts, including withheld calls, wrong drafts and interrupted work. Record setup, submission through editor return, token counts from the decoder, missing counts, controller PSS and peer RSS separately. Peak counters have different scopes. Do not sum them.

The [development recording](development.jsonl) exercises two other tasks with scripted decisions. All six delivered the exact expected result. Plain required five decisions in total, Marked and Lines three each. Use it to test the recorder. It contains no inference and gives no estimate of model performance.

## Reproduce

Use the static Linux x86-64 musl executable from `4650203`, Linux user namespaces, the pinned Bubblewrap, Python 3.12, CPU-only llama-cpp-python 0.3.19 and the selected Qwen2.5-Coder-1.5B-Instruct Q4_K_M weights. The [worker](decode.py) uses 2 threads, a context of 16,384 tokens and a batch of 512. No download path is included. Use a fresh output directory. Native runs require the scripted receipt set, and replay checks every initial prompt and grammar against that set.

```sh
lab=experiments/local/marked
python3 -ISB -m unittest discover -s "$lab"
python3 -ISB "$lab/study.py" --dev --audit "$lab/development.jsonl"
"$PYTHON" -IB "$lab/study.py" --binary "$BH" --capture "$OUT/controls.jsonl"
taskset -c 0,1 "$PYTHON" -IB "$lab/study.py" --binary "$BH" --gguf "$MODEL" \
  --scripted "$OUT/controls.jsonl" --capture "$OUT/decisions.jsonl"
python3 -ISB "$lab/study.py" --scripted "$OUT/controls.jsonl" --audit "$OUT/decisions.jsonl"
```

A torn capture is inconclusive. Inspect it separately. Do not retry any missing task and count only the later outcome. These are synthetic development data on a single model family. A ranking, a new default or a claim about live-provider latency requires more evidence.

## Independent scripted controls

The [recording](controls.jsonl) contains all 36 graded scripted chats in the seeded order. Plain delivered 12/12 with 32 decisions, Marked 12/12 with 19 and Lines 12/12 with 20. Each of the six marked questions used one decision. The six edits still required separate closure. Every attempt left the original files and metadata intact and rejected the subsequent sibling preview after Read only. No model ran in these controls.

The first scripted control run stopped on attempt eight. In two of the private edits, an entire unchanged line occurs twice. The controller correctly rejected the ambiguous preimage when the fixture tried to edit it directly. We amended **only** the scripted positive control and the audit of its operations to inspect the exact line before editing a duplicate, then reran the full controls. The model receives neither those scripted choices nor that ambiguity flag. The decoder, model instructions, original tasks and independent scorer remain frozen at `e93a2cc`. This control revealed that the suite includes duplicate lines. Individual expected answers remained outside the model loop.

Replay the controls with `python3 -ISB experiments/local/marked/study.py --audit experiments/local/marked/controls.jsonl`.

## Two development chats with native inference

In the [first six actual model runs](development-model.jsonl), **one private change completed correctly**. The simpler decoder selected the right line, changed only that line and closed in a separate decision. The same decoder proposed an edit on a question. The measurement interlock blocked that proposal. It cannot be promoted on these results.

| Presentation | Private edit | Question | Decoded input + output on both attempts | Submission to editor, total |
| --- | --- | --- | ---: | ---: |
| Plain | Out-of-scope target withheld | Out-of-scope target withheld | 930 | 49.586 s |
| Marked | Repeated search, partial | Repeated search, partial | 3,797 | 176.266 s |
| Lines | Exact, closed draft | Edit attempt withheld | 639 | 34.717 s |

The marked reference saved a decision in the scripted controls. It did not make this model use the evidence it was given. Every task had both original files and the subsequent downgrade checked. The timings exclude model loading. This is a diagnostic with two invented inputs and no human review. The measured binary is the `4650203` build, before the additional source check after journal sync.

```sh
lab=experiments/local/marked
python3 -ISB "$lab/study.py" --dev --scripted "$lab/development.jsonl" --audit "$lab/development-model.jsonl"
```
