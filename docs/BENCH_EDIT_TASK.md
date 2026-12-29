# One native edit across coding CLIs

Use [the edit benchmark](../scripts/bench_edit_task.py) to measure the path from a new process to a correct, inspectable edit. The benchmark supplies deterministic decisions to real Linux CLIs through local provider protocols. It measures the overhead of these particular CLI configurations. Live model quality, inference time, billing, network latency and human review are outside the experiment.

## One change, one protected neighbor

Every participant receives an independent, disposable copy of the same five-line file for the round. The first line has a new marker in every round. The prompt is identical.

> Read /work/label.py and change only LABEL from Grey to Gray. Preserve every other byte. Report done.

```diff
 PAGE = "item_761d31712a20"
 FALLBACK = "Grey"
-LABEL = "Grey"
+LABEL = "Gray"
 CURRENCY = "USD"
 ORDER = 42
```

A blanket replacement would also change `FALLBACK`. The independent [byte verifier](../scripts/edit_task_audit.py) constructs the complete expected file for each round, including the marker and final newline. It checks every resulting byte. This task establishes a literal edit only. The Python fixture is never imported or executed.

The first model request must omit the marker. The second has to contain the full, correctly linked read result before the [local simulator](../scripts/edit_task_peer.py) returns the single approved edit. Only the fixed file name, replacements and operations below are supplied. No user prompt, account or external model is accepted by this driver.

| CLI | Source and edit | Required delivery |
| --- | --- | --- |
| NymCode | `fix --file label.py --provider local` with one authenticated fixture, one inspected editable span and a private `change`. Two scripted requests. | Three text checks against both the original and candidate. No further decision after verification. The original file must stay unchanged. A separate `nymcode export --with-undo` must deliver the exact expected patch and inverse. |
| Codex | `--no-daemon exec --ephemeral --sandbox workspace-write` with a private Responses endpoint. One literal `cat /work/label.py` followed by a fixed `apply_patch` input through `exec_command`. | A completed read, one completed `file_change` update to the selected path, a linked successful patch result and a final `done` message. Three scripted requests. |
| Pi | `--tools read,edit --no-session -p` with a private Messages endpoint. One `read` followed by `edit` with exactly one replacement. | One linked success for the edit and exactly `done` on stdout. Three scripted requests. |
| Claude Code | `--bare --tools Read,Edit --allowedTools Read,Edit --no-session-persistence` with a private Messages endpoint and three-turn limit. | A contiguous numbered read, a linked successful `Edit` and one successful three-turn JSON result containing `done`. |

The external CLIs edit only the temporary copy. Their final workspace must contain the selected regular file alone with the exact requested contents and mode. For NymCode the verifier independently reconstructs the original and edited revisions, expected before and after observations, frozen text contract identity, unified diff, inverse and patch digest. A reported success without a matching artifact fails the run. The work differs across arms. In particular the extra NymCode export and normal local journal have no direct equivalents in the other profiles.

Codex can emit a metadata fallback warning for the synthetic model `offline-fixture`. The driver counts this specific notice in `metadata_fallback_runs` and rejects unexpected completed error items. Claude Code can also issue a diagnostic for the synthetic model. The warning and fallback may affect timings. No performance claim for a signed-in model follows from this setup.

Antigravity CLI participates in the [offline command comparison](../evidence/alpha7/cli/README.md). No matching documented local model route was tested for this edit. Leave its edit time and memory unavailable.

## Clocks and isolation

The primary endpoint is **time to result** (`result_ns`), conditional on successful exit and independent artifact verification. The clock starts immediately before forking the CLI. It ends at the first pipe read containing the complete final result line. For NymCode this is the verified terminal event. For other CLIs it is the final scripted answer. A tool echo or early success message cannot substitute.

| Counter | Boundary |
| --- | --- |
| `evidence_ns` | The simulator receives the decoded second request with the entire source. |
| `edit_reply_ns` | The simulator finishes constructing the edit reply, before sending it. |
| `edit_ack_ns` | The driver receives NymCode's private change event, or the simulator receives the other CLI’s linked edit result in the third request. These are different signals. |
| `wall_ns` | The native launcher reaps the CLI. Shutdown is included. Buffered final output can reach the reader after exit. |
| `artifact_ns` | The worker has the selected bytes or exported patches ready for independent comparison after exit. Includes the extra NymCode export. Excludes the final host audit and sandbox cleanup. |
| `export_ns` | Duration of the separate NymCode export process, already included in `artifact_ns`. |
| `maxrss_kib` | Linux `wait4` peak RSS for the first CLI launch. This can include the largest reaped child. It cannot measure concurrent tree totals, PSS or the peak of the later export. |

Each invocation runs in the [read-task sandbox](BENCH_READ_TASK.md) with a new private, writable `/work` tmpfs and synthetic home. The launcher clears the environment, drops capabilities and isolates networking. The contract, test drivers, binaries and runtime files are read-only mounts. The only model routes are local fixture sockets within that namespace. Creating the sandbox, staging files, starting the simulator, checking package identities and auditing the delivered bytes run outside the primary interval.

## Run and audit

Use the same [Linux tools and staging](BENCH_READ_TASK.md#reproduce) as the read task. Point the flags to reviewed, official CLI installations and the matching Node runtime. Output files must be new. Use `--cycles 1` for a short smoke check. For a comparison, keep the host quiet and run at least 100 measured rounds. A participant failure stops the series. Retain any interrupted output for diagnosis. The offline audit rejects an incomplete series.

```sh
python3 -EsB scripts/bench_edit_task.py \
  --nymcode "$NYMCODE" --codex "$CODEX" --claude "$CLAUDE" --pi "$PI" --node "$NODE" \
  --cycles 100 --out edit-task.jsonl

python3 -EsB scripts/bench_edit_task.py --audit edit-task.jsonl
(cd scripts && python3 -EsB -m unittest test_edit_task_peer test_bench_edit_task)
```

One excluded warm-up precedes the measured rows. In each block of four measured rounds every CLI occupies each position once and each ordered pair occurs once in adjacent positions. All four see the same fixture for a given round. The JSON Lines file records binary and toolchain digests, timestamps, raw counters, synthetic artifacts and percentile summaries. An offline audit checks the order, expected bytes, linked digests and summary against every record. An ordinary digest detects accidental changes. It cannot independently establish authorship or prove that a process executed.
