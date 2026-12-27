# A small model reading and editing one file

On 27 December 2026 the same CPU model answered and cited all four questions and produced all four exact repairs with an experimental action layout. With operation-first grammar alone it missed every question and returned three exact repairs. This was a development check on two tiny synthetic projects. The second project was held out during prompt selection. Both projects are now exposed. A subsequent [Python test with the actual flag](#testing-the-peer-flag) returned a current citation but missed the answer. The feature remains opt-in.

## What changed

The [earlier adaptive pilot](../adaptive/README.md) struggled even when the correct source was already in context. Here both arms keep auto help, the same original prompt, the same operation choices and all validation. The [experimental renderer](../../../scripts/test_local_layout.py) changes property order in the grammar and appends one bounded example for a simple one-file state. With no source it illustrates how to read a file. With a current inspection it illustrates how to cite the span or replace text from that span. The model still supplies the whole action. The experiment never edits its output or fills in an answer.

The first exercise requests the unquoted value of a color or a spelling repair. A distinct three-line file places a new target between two distractors. It asks a two-line question about the depot or requests an edit that must preserve both neighbors. **Fresh** supplies the file name, **focus** supplies an initial inspection. Reads require the exact answer bytes, a current reference spanning the target definition and an empty patch. Repairs require the exact candidate, patch, frozen checks on both revisions and zero skips. Every run must leave the checkout bytes, inode and permissions unchanged.

## Recorded attempts

One launch per four-task block in [the paired capture](pair.jsonl). Each task starts a new controller with a new private project, history and prefix scope. Question and repair order is fixed within each block, and the arm order reverses between projects. The [separate quotation probe](literal.jsonl) starts one peer per arm. All timings below are observed seconds from controller launch through result, including failed work. They exclude peer launch and subsequent replay and grading.

| Task | Arm | Start | Result | Seconds | Calls | Input | Output | Reused input |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| Development ask | Control | fresh | Blocked | 37.375 | 1 | 238 | 146 | 0 |
| Development ask | Control | focus | Blocked | 17.317 | 1 | 306 | 41 | 0 |
| Development fix | Control | focus | Exact | 45.096 | 3 | 2,081 | 112 | 1,136 |
| Development fix | Control | fresh | Exact | 48.685 | 3 | 1,902 | 139 | 1,058 |
| Development ask | Layout | fresh | Exact | 18.233 | 2 | 629 | 40 | 219 |
| Development ask | Layout | focus | Exact | 11.782 | 1 | 357 | 17 | 0 |
| Development fix | Layout | focus | Exact | 29.707 | 1 | 686 | 42 | 0 |
| Development fix | Layout | fresh | Exact | 35.043 | 2 | 1,278 | 65 | 539 |
| Holdout ask | Layout | fresh | Exact | 19.323 | 2 | 646 | 41 | 221 |
| Holdout ask | Layout | focus | Exact | 12.729 | 1 | 372 | 18 | 0 |
| Holdout fix | Layout | focus | Exact | 35.459 | 1 | 704 | 88 | 0 |
| Holdout fix | Layout | fresh | Exact | 38.084 | 2 | 1,303 | 111 | 546 |
| Holdout ask | Control | fresh | Blocked | 28.990 | 1 | 240 | 146 | 0 |
| Holdout ask | Control | focus | Partial | 25.682 | 3 | 1,314 | 76 | 512 |
| Holdout fix | Control | focus | Partial | 35.584 | 3 | 2,304 | 76 | 1,162 |
| Holdout fix | Control | fresh | Exact | 62.204 | 3 | 1,935 | 238 | 1,072 |
| Literal ask | Layout | fresh | Exact | 16.894 | 2 | 650 | 43 | 227 |
| Literal ask | Control | fresh | Blocked | 28.001 | 1 | 246 | 130 | 0 |

The eight control tasks made 18 calls, reported 10,320 input and 974 output tokens and finished in 300.934 seconds combined. The eight layout tasks made 12 calls, reported 5,975 input and 422 output tokens and finished in 200.360 seconds combined. The renderer added 2,320 UTF-8 bytes across these 12 calls. All calls reported usage. The control reused 4,940 input tokens on 10 calls and the layout reused 1,525 on four. That leaves **5,380 versus 4,450 newly evaluated input tokens**. Fewer calls can make the observed cache hit rate fall. No remote billing or provider cache eligibility is implied.

The extra Python probe requested the exact source literal, including both single quotes. The layout preserved both delimiters and gave a current citation. The control blocked. Neither the renderer nor the grader strips quotes or whitespace. This single case does not assess escaping, nested quotations, long answers or programming languages in general. It is excluded from the paired totals.

## Testing the peer flag

After porting the renderer to [the local peer](../../../integrations/local/README.md), we used a new Python file with a blank line, two unrelated constants and a different target. The [four direct invocations](port.jsonl) used no wrapper, the same controller and model, fresh projects and the same strict grader. Each arm started its own peer. Launch took 10.268 seconds for operation-first and 12.311 seconds for action layout.

| Flag | Task | Independent result | Seconds | Calls | Input | Output | Reused input |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| `--operation-first` | Question | Blocked | 36.267 | 1 | 241 | 144 | 0 |
| `--operation-first` | Repair | Provider timeout | 150.053 | 1 | Unknown | Unknown | Unknown |
| `--action-layout` | Question | Cited, answer missed | 16.342 | 2 | 642 | 40 | 222 |
| `--action-layout` | Repair | Exact | 28.586 | 2 | 1,268 | 62 | 533 |

The control repair returned no first byte by the local exchange’s 150-second deadline. Missing usage prevents a total token comparison. The layout’s question returned `answered`, but the answer digest differed from the unquoted value. A current citation alone cannot establish correctness. All four attempts are excluded from the original paired totals. No retry, prompt change or relaxed grade followed.

The installed grammar compiler reordered two object rules for read-only actions, four for repairs and five for the deletion schema compared with operation-first. Compiling the deletion schema gives no permission to delete files. Actual usage remains restricted to the controller’s allowed operations.

## Method and limits

- Same [development controller](../adaptive/README.md) as the auto pilot, local model only, Qwen2.5-Coder-1.5B-Instruct Q4_K_M, llama-cpp-python 0.3.19, temperature zero, 512-token batches, scoped prefix reuse and operation-first grammar. Two threads on a shared Intel Xeon Platinum 8573C Linux x86-64 host. Memory allowances were 4,096 MiB for the peer and 5,120 MiB for the task including the peer. The largest observed peer VmHWM was 2,415,792 KiB. It is a process counter, with no claim about total workload memory.
- Each invocation had a 300-second deadline, four decisions and up to two edits for repairs. The paired launch times in capture order were 8.934, 12.871, 7.487 and 10.623 seconds. The Python probe launches took 9.027 and 9.177 seconds. Other builds shared the machine. These are single observations with no uncertainty estimate or speed claim.
- The layout was selected on the exposed color exercise. Exploratory runs included repeated inspections and incorrectly quoted answers. Among five wording probes for the focused question, three passed and the shortest passing input was selected. Including the exploratory failures and dry runs, about 20 development tasks preceded the paired capture. Their full costs and raw results were not retained. They are excluded from the table. This prevents an end-to-end efficiency or promotion claim.
- The paired experiment and quotation probe use an instrumented peer. Its wrapper passes the sampled response back unchanged and retains only the operation class and added byte count. Replaying the archive checks recorded digests, receipt fields, frozen check inventories, citation coverage, usage and order against the fixture definitions. It cannot prove independent authorship or recover raw model answers. No project code, account or network service ran.
- More than one file, an ambiguous or stale span, an active controller hint, continued conversations, chat and permission-bearing contexts get no example. No generalization to those contexts, other models or real maintenance tasks is established. The example and property order changed together.

## Reproduce

Replay the paired archive and exercise the counterexamples with Python 3.11 or later. No binary, model or network is required.

```sh
python3 -IB scripts/test_local_layout_trial.py --audit evidence/development/local-layout/pair.jsonl
python3 -EsB -m unittest discover -s scripts -p 'test_local*layout*.py'
```

A new experimental capture requires the exact pinned controller, local model and Python installation described in the [local setup](../local/README.md). Use source revision `030e1ae`, including the original peer from `7d4326d`. The driver refuses a different peer. Use a trusted, private temporary directory outside the project and new output names.

```sh
umask 077
export TMPDIR="$(mktemp -d)"
"$PYTHON" -IBu scripts/test_local_layout_trial.py --capture "$TMPDIR/pair.jsonl" --binary "$BH" --gguf "$GGUF"
"$PYTHON" -IBu scripts/test_local_layout_evidence.py --quote "$BH" "$GGUF" "$TMPDIR/literal.jsonl"
```

To repeat the direct flag check, use the revision introducing `port.jsonl` with the same pinned inputs and a new private output path. The first command checks the emitted grammars without loading weights. The second performs real CPU inference.

```sh
"$PYTHON" -IB scripts/test_local_layout_grammar.py --binary "$BH"
"$PYTHON" -IBu scripts/test_local_peer_layout.py --smoke "$BH" "$GGUF" "$TMPDIR/port.jsonl"
```
