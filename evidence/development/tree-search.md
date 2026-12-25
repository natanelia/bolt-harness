# Searching a live tree through Bolt and Codex

One generated project held 1,024 Python and TypeScript files in 16 directories. Each file was 512 bytes. Each request searched the same eight literal strings. Seven occurred once on the second line, and one was absent. All 505 invocations, including warm-ups, returned the required paths, line numbers and byte offsets. The project fingerprint was unchanged and all Bolt results carried one revision. [Raw trials](tree-codex-1024.jsonl) include randomized order, host counters, versions, digests and expected answers.

| Command path | p50 ms | p95 ms |
| --- | ---: | ---: |
| Bolt `f51b3ab`, new process | 46.47 | 58.71 |
| Codex `command/exec` running ripgrep, one thread | 94.04 | 165.68 |
| Codex `command/exec` running ripgrep, four threads | 93.22 | 149.75 |
| Direct ripgrep, one thread | 20.28 | 44.86 |
| Direct ripgrep, four threads | 19.56 | 29.78 |

The Bolt process finished ahead of the one-thread Codex request on 100 of 100 paired cycles and ahead of the four-thread request on 99. Four-thread ripgrep alone finished ahead of Bolt on all 100. That timing helps distinguish file access from harness overhead. Bolt checks file types, links, modes, resource limits, encoding and disclosure eligibility, produces short excerpts, and repeats the entire walk and content digest before releasing matches. The other commands return locations. Bolt's median to the first complete observation was 21.77 ms. Revalidation and summary setup took 17.72 ms. The remaining process and presentation time was 6.42 ms at the median. Quantiles of separate phases need not add up to the total.

This measures local file work. Inference, verification, human review, billing and agent success are outside the test. Codex used one running app-server with an empty profile and its read-only sandbox, with network access disabled for the worker. The server took 630 ms to start, excluded from all comparisons. The client reported a PATH alias warning under its disposable profile. The script checked that Codex ran the same ripgrep path as the raw process. There was no sign-in.

## Reproduction

Use Linux x86-64, an Intel Xeon Platinum 8573C, kernel 6.18.64, four CPUs of cgroup quota, a 16 GiB cgroup limit, ripgrep 15.2.0 and Codex CLI 0.172.0-alpha.2. Bolt used the release Linux musl build with the checkpoint feature. The script at `1b517d2` uses one unmeasured warm-up and 100 measured observations per command below. The machine was shared. No caches were flushed. Run the benchmark in an empty output location.

```sh
python3 scripts/bench_tree.py /absolute/path/bh --codex /absolute/path/codex \
  --files 1024 --width 512 --cycles 100 --out tree-codex-1024.jsonl
```

## Narrowing the tree by name

Bolt `189173b`, direct ripgrep and the same running Codex app-server configuration searched for eight literals with `--glob 'focus_*'`. The two selected files per directory included both Python and TypeScript. The first seven literals occurred once each in the permitted files. The eighth was present only in a file outside the filter. The scripts checked the paths, line numbers and exact byte offsets on every request, including the negative case. Bolt also had to report exactly 32 or 256 files, their bytes, the omitted count, the requested filter and one stable revision per run. Each run passed all 505 comparisons including warm-ups.

| Command path | [1,024 files, 32 selected](filtered-1024.jsonl) p50 / p95 ms | [8,192 files, 256 selected](filtered-8192.jsonl) p50 / p95 ms |
| --- | ---: | ---: |
| Bolt, new process | 13.22 / 24.33 | 61.73 / 139.86 |
| Codex command, one ripgrep thread | 89.75 / 129.26 | 134.12 / 228.97 |
| Codex command, four ripgrep threads | 96.20 / 149.10 | 137.30 / 226.06 |
| Direct ripgrep, one thread | 8.97 / 16.54 | 28.32 / 53.98 |
| Direct ripgrep, four threads | 15.11 / 28.53 | 31.78 / 50.41 |

Bolt finished first against the one-thread Codex command on 100 and 96 of the paired trials respectively. Against the four-thread command those counts were 100 and 98. Direct one-thread ripgrep had the lowest median in both sizes. The gap to Codex narrowed on the larger tree. At 8,192 files, Bolt took 29.50 ms to make the initial observation and another 24.22 ms to recheck it at the median. Revalidation still matters when the result includes a claim about missing matches.

Use the reproduction environment above, with the version of `scripts/bench_tree.py` that added `--filtered`. Invoke it twice with `--filtered --width 512 --cycles 100` and `--files 1024` or `--files 8192`. Server initialization took 425 and 613 ms respectively and is excluded. The unfiltered table above used another build and fixture. These trials measure the specified command paths on generated projects and provide no end-to-end comparison of agents.

[Four terminal sessions](filtered-tty-release.json) with the same Bolt executable checked equivalent startup and interactive selections, including expiry of a previous result and page cursor. Repeat with `python3 scripts/check_path_filters.py /absolute/path/bh --out terminal.json`.
