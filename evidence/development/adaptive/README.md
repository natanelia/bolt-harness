# What the model actually used

One CPU pilot, 27 December 2026. We changed the prompt and watched what happened to the **whole task**. A shorter initial instruction cut the first focused question from 705 to 306 input tokens. Both responses failed. The short instruction alone also lost a repair. Recovery guidance got the repair back in three calls. Guided help with the file in context took one. These observations motivate testing the right level of help per model and task. They cannot establish a faster default.

## Evidence

The [same two-line TypeScript exercise](../local/README.md) checks one question and one repair. The question requires the exact unquoted value and a fresh citation. The repair requires a byte-exact patch, the three frozen checks and an unchanged checkout. Each task has its own directory and history. Focus supplies the complete file before the first decision. Fresh starts with the file name. A peer is shared within a capture. Each task has a new cache scope.

| Capture | Task | Result | Wall seconds | Calls | In | Out | Previous input reused |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| [Earlier](baseline-peer.jsonl) | Question, focus | Blocked | 28.569 | 1 | 705 | 70 | Unknown |
| Earlier | Repair, focus | Exact | 51.257 | 1 | 1,020 | 64 | Unknown |
| [Short](lean-peer.jsonl) | Question, focus | Blocked | 16.305 | 1 | 306 | 41 | Unknown |
| Short | Repair, focus | Partial | 72.045 | 3 | 1,992 | 72 | Unknown |
| [Auto](adaptive-1-peer.jsonl) | Question, focus | Blocked | 14.186 | 1 | 306 | 41 | 0 |
| Auto | Question, fresh | Blocked | 27.995 | 1 | 238 | 146 | 0 |
| Auto | Repair, fresh | Exact | 40.449 | 3 | 1,902 | 139 | 1,058 |
| Auto | Repair, focus | Exact | 45.288 | 3 | 2,081 | 112 | 1,136 |
| [Guided](guided-1-peer.jsonl) | Question, focus | Cited, missed exact value | 23.164 | 1 | 766 | 19 | 0 |
| Guided | Question, fresh | Provider failure | 32.132 | 1 | Unknown | Unknown | Unknown |
| Guided | Repair, fresh | Exact | 48.361 | 2 | 2,020 | 87 | 938 |
| Guided | Repair, focus | Exact | 35.858 | 1 | 1,081 | 65 | 0 |

For the two auto repairs, the peer observed reuse on four of six calls. All four requests after the first call in each task reused part of the prefix. They reused 2,194 of 3,983 total input tokens across those six calls. This is local KV reuse with explicit opt-in. It establishes neither remote cache eligibility nor billing savings. The fastest observed guided repair needed **zero** reuse. The unanswered request retains its wall time and missing usage.

## Method and limits

- Shared Intel Xeon Platinum 8573C Linux x86-64 host, four CPU equivalents and 16 GiB cgroup limit. Two CPU threads, Qwen2.5-Coder-1.5B-Instruct Q4_K_M, llama-cpp-python 0.3.19, 512-token batches and operation-first grammar. Model, peer, driver, binary, fixture and per-call usage are pinned in the JSON Lines files. No account or metered inference was used.
- The maximum sampled controller PSS was 6,530 KiB. The largest peer VmHWM estimate was 2,415,208 KiB. These independent observations cannot measure a simultaneous peak. The shared cgroup includes other jobs. Wall times exclude the recorded peer launches (5.698 to 7.495 s) and offline grading.
- Development release builds used checkpoint support, LTO disabled and 16 code generation units. Earlier was built from `7b28124`, short from `ffbe193`. Auto and guided used `d3858bf` with the transport counter in `src/store/tokens.rs` added in this stage. The trial reader was hardened after capture. [The fixture](control-fixture.jsonl) exercises the reader without a model.
- Single observations on selected, exposed tasks. The variants change multiple factors, order and load vary, the tasks are tiny and no hypothesis test is justified. The exact question grade remains zero across all configurations. No release or competitive claims follow.

```sh
for path in evidence/development/adaptive/*.jsonl
do
  python3 -EsB scripts/bench_peer.py --audit "$path"
done
python3 -EsB -m unittest discover -s scripts -p 'test_peer*.py'
```

For a fresh run use the approved model and Python environment described in the [local setup](../local/README.md). Select one of the recorded help levels per capture. Use a new output path.

```sh
python3 -EsB scripts/bench_peer.py --binary "$BH" --python "$PYTHON" \
  --gguf "$GGUF" --sha256 cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046 \
  --threads 2 --operation-first --modes focus fresh --help-level auto --reuse-prefix --out trial.jsonl
```
