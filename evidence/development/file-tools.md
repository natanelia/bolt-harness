# Local file tools and delivery checks

On Linux x86-64, Bolt build `6c5d807` and Codex CLI 0.172.0-alpha.2 processed the same generated files. The [raw trials](file-tools-codex.jsonl) include the executable hashes, kernel, processor, cgroup quota, fixture digests, pressure, wall times and counts. One warm-up preceded 100 measured trials per case. Figures use nearest rank in milliseconds.

| Operation | Bolt p50 | Bolt p95 | Codex p50 | Codex p95 |
|---|---:|---:|---:|---:|
| Locate one literal and return its line in 61 selected files | 2.079 | 4.596 | 59.149 | 118.353 |
| Read nine files, 99,000 bytes | 1.925 | 5.155 | 3.904 | 9.412 |
| Read one 128 KiB file | 2.367 | 4.284 | 2.790 | 6.407 |

`scripts/compare_codex.py` times a Bolt attached session after opening, sealing the approved selection and showing the plan. Codex uses an already-running local app server with read-only `command/exec` for ripgrep 15.2.0 and pipelined `fs/readFile` for multiple reads. The optional serial read control took 10.504 ms at p50. Returned bytes, locations and references are checked. Codex sandbox startup is inside each search request. The comparison excludes each harness's initial setup, final delivery, model and human review. Different permissions, transport costs and trust boundaries limit transfer. These results cannot support a claim about complete coding tasks.

The [idle terminal sample](terminal-idle.json) used a fresh PTY and process in a warm Linux environment for each of 100 trials. Time to first prompt was 2.682 ms at p50 and 7.777 ms at p95. First character echo was 0.331 and 4.048 ms, respectively. The [500 MiB run](streams-500.json) uses native terminal echo while a task owns the foreground.

## Decision on the final source comparison

The experiment in `7b38c87` combined the last attached-client wait check with the pre-delivery comparison for a pure read. Neither dispatch nor disclosure could occur in between. The final post-sync check remained. [Fault injection](finish-guard.json) observed five opens of an unchanged neighbor in the trial and six in the control. Every injected sync and readback failure prevented acceptance live and on subsequent review.

[100 interleaved pairs per case](finish-pair-context.jsonl) from `scripts/compare_releases.py` include opening, the tool request, completion, durable receipt, and exit. The separate review command validates output outside the timed interval.

| Full process | Control p50 / p95, ms | Trial p50 / p95, ms |
|---|---:|---:|
| Search | 20.901 / 40.766 | 20.047 / 37.504 |
| Nine files | 16.460 / 31.878 | 17.240 / 35.650 |
| One file | 13.670 / 26.813 | 13.339 / 26.154 |

The 61-file finish phase fell from 7.070 to 6.092 ms at p50. The nine-file case regressed in both whole-process measurements. This trial does not establish a consistent gain. The normal path retains its independent checks. The tests for stale input at the last reply remain in the suite.
