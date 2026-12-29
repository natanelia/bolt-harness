# Consuming the CLI safely

The Rust CLI writes newline-delimited UTF-8 objects with schema `bolt.event/1` when invoked with `--json`. A full process is the unit of observation. Do not use human-readable terminal text to decide a build.

For a recorded run, `python3 scripts/report.py --check` reconstructs the frozen contract from the 14 Rust implementation files, the Cargo manifest and lock, the policy, the selected runner and a separate description of the 44 examples and expected outputs. The tests change each source input, an example and the image ID to detect drift. This check establishes internal consistency. Verify the origin of the archive separately.

## Accepting a change

A change job succeeds only when its process exits 0, there is exactly one final `terminal` event, that event says `verified`, and the complete, current receipt covers the intended revision. Local inspection commands also exit 0. Their `answered` status is insufficient for a change.

The [CI example](../scripts/ci_check.py) starts a fresh packaged Linux x86-64 checker with the specified base and diff. Keep the script, trusted executable, guest image, and private state outside the candidate's control. The wrapper only supports the packaged control build. The operator has to trust the initial copy and installation path. It rejects a changed build fingerprint. On a reviewed system with Python 3.10 or newer, the guest loaded and the all-platform archive extracted, use this example from the archive root.

```sh
python3 -I scripts/ci_check.py \
  --binary bin/linux-x86_64/bh \
  --language python \
  --base examples/python \
  --patch examples/python/agent.patch \
  --state "$HOME/.local/state/bolt-ci"
```

The wrapper emits one `bolt.ci/1` object and propagates the result code. Supply `--expected-revision` with the full 64-character candidate ID to require an exact previous selection. A changed preimage, mode, language, or candidate can change the ID. The helper never applies the patch, accepts a recorded file as proof, or starts a model. Keep a separate manual review step where needed.

For the strict helper, a missing event, broken stream, extra terminal, unknown outcome, or inconsistent record produces exit 6. A mismatch with the requested candidate returns 5. If the CLI reported success but its full process exceeded the specified wall budget, the helper returns 3. It measures using Linux's suspend-aware clock. Script startup, executable validation and downstream review are not included in that process measurement. Invoke the helper in a trusted host job without untrusted hooks or parallel writers to its tool directory.

## Preview and revision binding

`bh preview --json --base examples/python --patch examples/python/agent.patch` returns an `answered` terminal event. The `result` object uses `bolt.preview/1`. It includes the exact canonical diff, base and candidate identities, four predicted decisions and both example outputs. Its `verification` is `not_run` and it has no receipt. A predictor disagreement is still a successful read-only answer.

Save the full `result.candidate.revision` only after reviewing the patch. Supplying it to `bh check --expected-revision` and the CI consumer makes a postimage mismatch a pre-dispatch denial. Another diff spelling producing the same guarded file and mode has the same ID. A receipt also binds the original base, policy, runner and observed outcomes. The ID alone grants no authority.

## Event sequence

| Event | Meaning |
|---|---|
| `plan` | Selected exposure, profile, task, source and available budget. A rejected input may end before a plan. |
| `start` | Beginning of a named operation with its pinned revision. Initial setup has no start event. |
| `guest_created` | The local runtime acknowledged one isolated environment. Each guest has a distinct effect ID. |
| `span` | Completed operation with ordered parents, queue and execution times, outcome, metrics and charge. |
| `observation` | Public before or after witness. It cannot independently establish a verdict. |
| `terminal` | The sole final status, exit code and applicable result, receipt or reason. |

Sequence numbers start at 1. The exact external check path emits 21 events on success. It spans setup, diff import, isolation, baseline, external change, seal, candidate and acceptance. The recipe and local agent take 19 events each. The helper binds the stream to the receipt and its two unique guest effects. It rejects duplicate JSON keys, unbounded events, missing phases and truncated evidence. It keeps at most 256 KiB of input and accepts at most 32 records of at most 96 KiB each.

The last receipt written by the controller is prepared before the final deadline and source checks. A separate delivery frame records their outcome. A public reader cannot release an uncommitted prefix, even if the prepared record looks complete. An incomplete stdout stream remains unknown. The [model replay](../formal/README.md) reconstructs the public transition sequence and tests its agreement with the protocol.

## Interpreting the receipt

`bolt.receipt/1` binds the task to the control image, contract, policy, graph file, candidate revision and 44-case inventory. The complete trusted run includes before and after summaries, obligations, freshness cutoff, observed usage, human review state, memory scope and timing. File digests are domain-separated. Revision identities also cover path, file type and logical mode. All displayed abbreviations are for reading only.

The Python consumer reconstructs all 44 expected baseline and candidate observations independently from the finite graph cases. It compares the expected typed observation digests with the trusted Rust receipt. A forged document can reproduce any public checksum. The caller's trusted executable, fresh child process and isolated comparison provide the trust boundary. The consumer cannot replace them.

A local `bh review TASK_ID` reopens private evidence and rechecks the preimage. A portable `bh review --bundle DIR` verifies internal consistency and displays the recorded example without authority to verify a current job. Historical reports have the same limitation.

## Exercising the consumer

From the trusted source directory, run `python3 scripts/test_ci_check.py -v`. The unit fixtures load complete public JSON Lines recordings from the pinned acceptance run and confirm equality with the terminal files. Tests remove each event in turn and change effects, required rows, flags, elapsed times, obligations, policy and memory. They also cover false successes, a stale candidate, duplicate keys, incomplete messages and extra final records. For a real integration test, run the checker above and repeat with `examples/python/clear-all.patch`. Expect exits 0 and 1 respectively.
