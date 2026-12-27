# Ordinary file reader trial

We tried the existing Linux descriptor reader in the serial search and excerpt loop. The comparison held the second walk, file identity and EOF checks, secret screening, output, pinning, byte ranges and revalidation rules fixed. We removed the change after measurement. Use the current ordinary reader or [explicit concurrent search](../../../docs/SEARCH8192.md).

| Warm case | Prior median / p95 ms | Trial median / p95 ms | Paired median ratio | Trial faster |
| --- | ---: | ---: | ---: | ---: |
| 8,192 files | 78.70 / 345.59 | 74.57 / 291.48 | 0.939 | 72/100 |
| 1,024 files | 19.45 / 22.04 | 18.82 / 21.64 | 0.957 | 66/100 |
| One 32 MiB file, search | 51.58 / 132.36 | 50.29 / 114.45 | 0.991 | 52/100 |
| One 32 MiB file, excerpts | 43.71 / 107.04 | 42.84 / 146.72 | 1.003 | 48/100 |

The 8,192-file case used 4 MiB total. At its median the prototype used 74.37 ms of CPU and reached 5,092 KiB RSS. Direct ripgrep took 30.70 ms with 6,144 KiB RSS. On the large file it took 20.87 ms and 34,944 KiB RSS. These tools answer different questions. Ripgrep searches once and returns literal matches. Bolt also screens, reopens and identifies the files under a bounded project grant.

Both development builds used revision `aba1158` and the checkpoint feature, with LTO off and 16 code generation units. The prototype added [this unpromoted change](reader.diff) with `git apply --unidiff-zero`. See [raw observations](samples.jsonl) for exact executable identities. The 39 source unit tests and 71 integration tests passed. Each case used one warmup and 100 randomized rounds in tmpfs on Linux x86-64, Xeon Platinum 8573C, CPUs 2 and 3. Model trials and short verification work shared the machine. The tail timings show substantial contention. This experiment fails the adoption threshold, even before accounting for that uncertainty or transfer to real repositories.

Run `python3 -IB scripts/bench_8192.py --audit evidence/development/serial-leaf/samples.jsonl` to check the records. The driver verifies complete answers and 16 positive and negative tree cases during capture.
