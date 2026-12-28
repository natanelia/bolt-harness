# Local value choices

This experiment is off by default. It tests whether a small local model benefits from choosing a value or citation while the peer copies the exact source bytes. Bolt keeps its existing wire protocol, permission checks, publication rules and grading.

For a fresh guided project turn, the peer requires one current inspected line, an exact matching controller offer and a compatible guided grammar. It recognizes plain integer and simple quoted string assignments in Python, JavaScript and TypeScript. The model can still use every ordinary action. Two optional decoder choices replace only the final example in the prompt.

* `cite_value` requires the span ID. The peer returns its unquoted literal as a cited `finish`.
* `set_value` requires that same span, new literal contents and a nonempty model-written `finish` summary. Only Trusted project chat offering a combined change and finish with no required checks qualifies. The peer expands one exact line replacement, preserving whitespace, quote style and line endings.

The adapter never interprets the goal or chooses an operation. Unsupported input gets the original guided prompt and grammar. A malformed choice fails without another decode. A lexical match cannot establish which assignment matters, whether it executes or whether the task is complete. Evaluate explanations, decoy values and multi-step requests separately before considering wider use.

## Run from the repository root

The unit suite needs only Python 3.11+ and uses a fake decoder.

```sh
lab=experiments/local/value-choice
python3 -ISB -m unittest discover -s "$lab" -v
```

For a manual trial follow the [local peer setup](../../../integrations/local/README.md) with a disposable project. Substitute `"$PYTHON" -IB "$lab/value_peer.py"` for the peer executable, use the CPU build of `llama-cpp-python==0.3.19` and supply a trusted GGUF. This wrapper enables operation-first guided decoding and requires uncached requests. Start `bh chat --provider local --local-profile "$private/peer/profile.json" --help-level guided`. Trusted chat can save real files. Stop the peer and restart the standard one to revert.

## Paired Linux CPU trial

Use the [opening study](../../../evidence/development/opening/README.md) interpreter, pinned alpha.10 executable (`BH`), Qwen2.5-Coder-1.5B-Instruct Q4_K_M (`GGUF`) and a private output directory (`WORK`). Use fresh output names. The protocol requires CPUs 0 and 1. Wait for other measurements to finish.

```sh
taskset -c 0,1 "$PYTHON" -IB "$lab/paired.py" --binary "$BH" \
  --capture "$WORK/value-scripted.jsonl"
taskset -c 0,1 "$PYTHON" -IB "$lab/paired.py" --binary "$BH" --gguf "$GGUF" \
  --scripted "$WORK/value-scripted.jsonl" --capture "$WORK/value-paired.jsonl"
"$PYTHON" -IB "$lab/paired.py" --audit "$WORK/value-paired.jsonl"
```

The scripted preflight checks eligibility on both arms and uses the existing reference actions without inference. The real trial alternates order across twelve exposed tasks with a fresh peer per attempt. The existing referee uses case identity only for measurement. The adapter sees the controller request alone. Compare exact cited answers and delivered saves first, then total elapsed time, reported input/output tokens, and any missing usage. Presentation bytes count the message before chat templating. The log records digests and explicit alias selections. An exact candidate or alias choice alone earns no credit. These cases can reject a regression and cannot justify a production default.

## What the CPU model did

Three of six requested changes reached the right bytes with the extra choices. A fourth exact TypeScript proposal never reached disk. The one correct answer in each arm came from a different question. The experiment therefore gained four deliveries and lost one. Every direct save was partial. No required behavior was verified.

| Observation over the entire arm | Guided | Guided with value choices |
| --- | ---: | ---: |
| Exact cited answers | 1/6 | 1/6 |
| Exact candidates | 0/6 | 4/6 |
| Exact saves | 0/6 | 3/6 |
| Other host changes | 0 | 0 |
| Requests with usage | 15/15 | 19/19 |
| Input / output tokens | 14,856 / 458 | 18,876 / 643 |
| Prompt content bytes presented | 66,969 | 84,944 |
| Elapsed including startup | 750.79 s | 915.73 s |
| Peak sampled controller PSS | 5,760 KiB | 5,844 KiB |
| Largest peer VmHWM | 2,419,272 KiB | 2,422,584 KiB |

The model selected the extra choices on five of twelve openings. It issued more requests overall, which outweighed the opening prompt reduction. These are small, exposed development cases on a shared host with other CPU work. A value alias can avoid a copying mistake, but cannot settle which field the user meant or prove that it is safe to change. Keep it off by default. The [scripted run](value-scripted.jsonl) and [all 24 CPU attempts](value-paired.jsonl) retain failed responses and exact independent grades.

```sh
lab=experiments/local/value-choice
python3 -ISB "$lab/paired.py" --audit "$lab/value-scripted.jsonl"
python3 -ISB "$lab/paired.py" --audit "$lab/value-paired.jsonl"
python3 -ISB -m unittest discover -s "$lab"
```
