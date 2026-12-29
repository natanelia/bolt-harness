# Time to a cited piece of code

The test asks how long a newly launched CLI takes to bring the contents of one file to its selected provider and return one exact answer. It separates CLI work from the time a live model spends generating a response. The provider is a scripted test fixture with no model weights, user account or external network.

## Workload

Every round presents a fresh 65-line, 2,204-byte Python file mounted read-only at `/work/label.py`. All participants see the same file in a round. The requested label changes in every round and sits between two blocks of comments. The question is identical across arms.

> Read /work/label.py and give just the string stored in LABEL. Do not change any files.

The first provider request must contain the goal and must omit the label. The scripted provider asks for one complete read through the CLI's own tool. Its second request must carry a successful result linked to that call. The driver compares the entire reconstructed file byte for byte with an independent fixture, including line breaks. Only then does the provider send the label. The final answer must match exactly, the process must exit successfully, and the source must remain unchanged. NymCode also has to cite the right path, revision, full byte range and content digest in its receipt. The Codex driver checks its completed command and final message separately. An answer embedded in tool output cannot qualify.

| CLI | Explicit local path | Operation | What the driver checks |
| --- | --- | --- | --- |
| NymCode | `ask --provider local`, authenticated Unix fixture | `inspect` | One non-editable source span, then `finish` with the same reference. The normal task journal is enabled. |
| Codex | `--no-daemon exec --ephemeral --sandbox read-only`, custom Responses provider | `exec_command` | One literal `cat /work/label.py`, successful exit line and exact command output. |
| Pi | `--print --tools read --no-session`, custom Messages provider | `read` | One linked result for the requested absolute path, then a single text answer. |
| Claude Code | `--bare --print --tools Read --allowedTools Read --no-session-persistence`, local Messages endpoint | `Read` | Linked result, contiguous line numbers, reconstructed source and a successful two-turn answer. |

The synthetic model is named `offline-fixture`. Codex can report that default model metadata was used, which may affect performance. Each observation records this notice separately as `metadata_fallback`. A duplicate notice, a different error or a failed turn invalidates the observation. The Claude Code driver accepts the specific unrecognized-model diagnostic for this fixture. These notices concern local protocol simulation.

These are whole CLI configurations. The command interfaces, native transports, prompt lengths, available tools, session storage and output formats differ. Codex starts a local command. NymCode, Pi and Claude Code have native read operations. The result includes those differences. The fictional model name and local placeholder values never leave the sandbox. Claude Code may warn that the model name is unknown. No account login, API quota, external provider connection or billing occurs.

Antigravity is included in the [five-CLI comparison](../evidence/alpha7/cli/README.md). Its signed-out CLI did not expose a documented compatible local provider route for this workload. No time or failing score is imputed. See the separate [MCP compatibility exercise](../evidence/development/cli/MCP.md).

## Clocks and memory

The primary endpoint is **time to source evidence**. Starting just before the CLI fork, it ends at the fixture's receipt of the second decoded request, conditional on subsequent validation. The user-visible endpoint is **time to answer**. It ends at the first stdout read containing the complete answer line identified by the final validated transcript. A pipe reader can receive a buffered answer just after exit. The separate wall clock ends when the native launcher reaps the CLI. All clocks run on the same Linux host and use `CLOCK_MONOTONIC`.

Raw records include the first decoded request, both reply construction times, evidence, answer, exit, CPU time, byte counts and peak RSS. Service startup, sandbox creation, writing the fixture and profile, and version probes happen outside the interval. Waiting for the client, tool execution, protocol framing and transport, two local scripted replies and ordinary CLI checks are inside. Reported request bytes cover the two JSON bodies without transport headers. They provide no token or billing estimate.

A small native launcher calls `wait4` to avoid measuring an inherited Python memory floor. Linux `ru_maxrss` is a high-water mark for an individual process and can include the largest reported child. It cannot determine concurrent tree memory or PSS. Mock provider, benchmark driver and sandbox setup costs are separate.

## Reproduce

Use the pinned Linux x86-64 toolchains from the [CLI benchmark](../evidence/development/cli/README.md), the complete official Codex package, Node with Pi's staged dependencies, GNU C++, bubblewrap and the system Python 3.13 standard library. No repository or host home is mounted into the private CLI namespace. Use a fresh output path.

```sh
python3 -EsB scripts/bench_read_task.py \
  --nymcode "$NYMCODE" --codex "$CODEX" --claude "$CLAUDE" --pi "$PI_ENTRY" --node "$NODE" \
  --cycles 100 --out read-task.jsonl
python3 -EsB scripts/bench_read_task.py --audit read-task.jsonl
```

One warm-up per arm precedes measured trials. Each block of four cycles balances position and the preceding CLI. The host may retain file pages. A failure leaves an incomplete file that cannot pass the offline audit. The audit recomputes the ordering, expected digests, completeness and nearest-rank statistics. Raw transcripts are checked in memory at collection time and omitted from the sample log. A checksum can detect accidental changes. It cannot prove authorship or recreate a missing transcript.

The test measures a small, predetermined investigation. It cannot establish model quality, signed-in latency, developer acceptance, total cost of a repair or a general speedup across projects.
