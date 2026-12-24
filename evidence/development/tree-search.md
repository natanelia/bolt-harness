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
