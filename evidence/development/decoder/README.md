# Can a smaller set of actions help a local model?

Eight synthetic tasks went through the real Bolt terminal and a CPU model. The two arms used **byte-identical first prompts**. Each pair differed in which actions the local grammar could produce. The filter yielded one correct, cited answer out of four and no saved fixes. Leave it off by default.

| Presentation | Exact answers | Exact saves | Decisions with usage | Reported input | Reported output |
| --- | ---: | ---: | ---: | ---: | ---: |
| Scripted reference | 4/4 | 4/4 | 20/20 | 0 | 0 |
| Operation first | 0/4 | 0/4 | 16/17 | 7,230 | 1,009 |
| Operation first and filtered choices | 1/4 | 0/4 | 27/27 | 11,714 | 798 |

The good answer was the JavaScript label. The model looked up the correct name twice before answering. On six other tasks its searches kept missing the exact identifier. The control includes a provider timeout on a repair. Its missing usage makes a token efficiency comparison inconclusive. More precise decoder options cannot guarantee the model chooses a useful query or edits the right text.

## Conditions

We reused [the transfer project's](../local-transfer/README.md) generated files, questions, exact grade, four-decision limit, two-edit limit and Linux x86-64 controller. The scripted and model trials used the same peer source. See each first record for exact SHA-256 values. The local model was Qwen2.5-Coder-1.5B-Instruct Q4_K_M, llama-cpp-python 0.3.19 CPU, two threads pinned to CPUs 0 and 1, batch size 512, temperature zero and no prefix reuse. Each task starts in a fresh directory. No account, network, external tool or project execution is involved.

Read only tasks require an exact reply with a valid current citation. Trusted tasks require a byte-exact edit, delivery, saved file, original backup and unchanged adjacent files. No verification contract was selected. A saved repair remains unverified. Scripted successes validate the control path. The rows include setup and elapsed time, local requests, first byte, sampled memory and the complete usage denominator. The two model arms run in reverse order with other work on the same machine. Do not treat timing, one model or these exposed tasks as a product comparison.

## Replay locally

From the repository root, without a model or account, run

```sh
d=evidence/development/decoder
python3 -IB scripts/bench_decoder.py --audit "$d/scripted.jsonl"
python3 -IB scripts/bench_decoder.py --audit "$d/choices.jsonl" --pair "$d/ordered.jsonl"
python3 -IB scripts/test_bench_decoder.py
python3 -IB scripts/test_peer_choices.py
```

A fresh run with the pinned inputs uses `taskset -c 0,1 python3 -IB scripts/bench_decoder.py --capture scripted --out "$tmp/scripted.jsonl" --binary "$bh"`. Repeat with `--capture ordered` and `--capture choices`, adding `--gguf "$model" --scripted "$tmp/scripted.jsonl"` and a new output path for each. The checks reject changed binaries, helpers or peers. Revisions and checksums establish consistency with these recorded inputs. They cannot attest to independent authorship.
