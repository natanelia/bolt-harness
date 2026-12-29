# Search latency across 8,192 files

Use **`/find-all --live ["voucher","shipping"]`** to navigate a project once. Use **`/find-all --parallel ["voucher","shipping"]`** for a checked selection with a revision. Both start with a live project root such as `/context .`. A regular `/find` still treats the whole argument as literal text.

Live navigation is opt-in. It reads and screens every selected file and checks the open file against its name. The tree can change between files. It has no second walk, reusable observation, revision, pagination handle, `/pick matches` authority or expected revision. Agent evidence and edit approvals do not use this route. A denied or unreadable selected file withholds the answer. The JSON schema is `bolt.live-search/1` and the view is `live, single pass`. Use `bh search --context . --live term` for local tooling. The option automatically attempts concurrent reads on supported Linux roots. Other builds can use it serially. An explicit `--parallel` still requires Linux x86-64.

## Measurements

The two trials below used the same final Linux x86-64 musl build (`d6e6cc3`, SHA-256 `eb81379d8762213aff5044c9488999ed7bbbb3994ac7c34d73ec3e535b88a078`). Each trial used a new generated tree, one warm-up of each arm and 100 measured repetitions per arm. All times are milliseconds. Reported medians are the average of the two middle observations. The p95 is the 95th sorted observation. No outliers were discarded.

### One local lookup

[Randomized navigation trial](navigation.jsonl) on warm overlayfs, 8,192 TypeScript files of 512 bytes each, four literal terms together, three hits and one absence. A fresh selection precedes every terminal command. The first match, middle and last, line numbers and byte offsets come from the fixture. Bolt’s excerpts and omission counts are also checked. The live reader won 88 of 100 terminal pairs and 78 of 100 fresh process pairs against direct ripgrep. Fresh-process tail latency was higher for Bolt.

| Entry point | Wall p50 | Wall p95 | CPU p50 | Memory KiB |
| --- | ---: | ---: | ---: | ---: |
| Bolt terminal, live | 28.348 | 40.086 | 85.125 | 3,912 |
| Bolt terminal, rechecked | 50.375 | 94.914 | 150.476 | 3,932 |
| Direct rg -j4, terminal comparison | 32.526 | 39.402 | — | — |
| Bolt fresh process, live | 30.643 | 61.520 | 85.442 | 3,442 |
| Bolt fresh process, rechecked | 52.237 | 83.342 | 152.639 | 3,936 |
| Direct rg -j4, fresh process comparison | 34.235 | 41.102 | 82.314 | 6,144 |

Terminal timings start at the PTY write and stop at the next ready prompt. They include the rendered response. The terminal comparison times standalone rg through Python subprocess creation and exit. The fresh process comparison uses the same small C++ wait4 launcher for both binaries. Memory measures median post-response PSS on the terminal rows and median child high-water RSS on the fresh process rows. These measures cannot be directly compared across rows from different entry points.

### Same independent check before and after

[Checked trial](final.jsonl). Every first query must report 8,192 observed and 8,192 independently rechecked files. The runner compares complete revisions to the ordinary reader, both full terminal replies and OS read volume. After each initial terminal query it sends a different set of terms without clearing the observation. The follow-up is a new screened read compared to the prior view on a quiet tree. This is different from either the two-walk query or explicitly unpinned live navigation.

| Work | alpha.12 p50 / p95 | alpha.13 p50 / p95 | rg -j4 p50 / p95 | Wins vs alpha.12 |
| --- | ---: | ---: | ---: | ---: |
| First terminal query | 68.592 / 87.190 | 49.457 / 61.405 | 33.555 / 53.402 | 97 / 100 |
| Fresh process | 71.118 / 107.901 | 53.998 / 105.516 | 34.787 / 46.821 | 90 / 100 |
| Follow-up in terminal | 48.104 / 67.079 | 42.377 / 61.445 | 32.497 / 43.142 | 52 / 100 |

First terminal query median elapsed time fell 27.9%. This leaves a 15.9 ms median gap to bare rg for the checked path. The largest measured removal was from the second walk, where fresh process medians fell from 32.002 to 19.197 ms. First walk medians fell from 34.797 to 31.405 ms. Component medians do not add up to whole-process medians. Post-response PSS moved from 4,032 to 3,920 KiB. Maximum observed terminal process high-water RSS rose from 4,632 to 4,988 KiB. Fresh process peak RSS medians rose from 3,836 to 3,936 KiB. The follow-up comparison is noisy, with only 52 paired wins. The [earlier checked-only build](checked.jsonl) also remains available. It preceded the live option and produced a 53.312 ms terminal median against 70.233 ms on alpha.12 in its own series.

### What changed

1. A small file occupies one exact frame span plus a one-byte overrun check. A short or long result fails closed. A final no-follow lookup checks the original file’s full identity, mode, link count, size, mtime and ctime while the descriptor still pins its inode. A full frame remains 64 KiB. A preflight must still fit all 96 files. Every selected byte gets the same text and disclosure checks, even in nonmatching files.
2. Four concurrent readers can do the first walk. Only the controller commits matches, in deterministic order. The first unfit group and the remaining tail still use the ordinary reader. Existing memory, pool, project rights and four-CPU admission gates stay in force.
3. Within one fully admitted checked project-root lookup, keep the listing, 48 bytes per selected file, one byte per original name length and SHA-256 state at every group boundary. A new directory enumeration must reproduce membership, raw name order, exact name boundaries, kinds, omission count and root prefix. On listing mismatch, drop the optimization and do a fresh ordinary walk. No file descriptors, index or hit caches persist between requests.
4. The controller joins the other three readers on recheck. Each claims an unclaimed group, safely reopens its files, checks each original preimage and reads the complete contents. The group must transform its own incoming SHA-256 state into the expected outgoing prefix digest. The last prefix can be used only after every check and join succeeds. There is no ordered queue stall on the second walk. This preserves the existing revision format. The full second walk is still a live observation and cannot guarantee an atomic filesystem snapshot.
5. The [bounded model](Recheck.tla) starts after a screened first walk. The two checkers [agreed](Recheck.jsonl) on 949 distinct states, 3,107 generated states and depth 16. Both rejected four deliberate mistakes involving premature completion, a preview promoting to checked, a failed comparison being ignored and a fifth concurrent claim. The model abstracts file safety, SHA-256, thread failures and the ordinary fallback. The [first-walk protocol](../dispatch/model/ReaderLanes.tla) includes the four-worker plan.

### Limits and reproduction

Measured on a shared Intel Xeon Platinum 8573C Linux x86-64 VM restricted to logical CPUs 0–3, four-CPU quota, warm overlayfs, ripgrep 15.2.0. Raw headers include kernel, Python, software hashes, ordering seed, available pressure counters and launch details. Bare rg uses `--no-config --no-ignore --hidden -nHFbo --color never --no-heading -j 4` with one `-e` per literal. It returns locations without Bolt’s screening, identity, access and revision work. This sample establishes no general speedup on other machines, filesystems, directories, cold storage or model tasks. No model or network is involved.

Build with the pinned release toolchain and use isolated empty output names. The two checkers require the [formal dependencies](../../../formal/) and pinned TLC JAR. Audit and tests run without provider credentials.

```sh
lab=experiments/search/readback
cargo zigbuild --target x86_64-unknown-linux-musl --release --locked --offline --features checkpoint --bin bh
taskset -c 0-3 python3 -ISB "$lab/navigation.py" --bolt "$NEW" --out "$OUT/navigation.jsonl"
taskset -c 0-3 python3 -ISB "$lab/compare_readback.py" --before "$OLD" --after "$NEW" --out "$OUT/final.jsonl"
python3 -ISB "$lab/navigation.py" --audit "$lab/navigation.jsonl"
python3 -ISB "$lab/compare_readback.py" --audit "$lab/final.jsonl"
python3 -ISB -m unittest discover -s "$lab"
python3 -ISB "$lab/check_model.py" "$TLA_JAR"
```

The checked trial also exercises 23 acceptance and fallback controls, including stale content, permission changes, replacement, symlinks, hardlinks, a FIFO, aliases, hidden sensitive output, invalid UTF-8, dense results, Unicode offsets, group overflow and constrained resources. The navigation trial checks that a live lookup cannot revive a previous selection for `/pick matches`. Replays check the recorded outputs, driver hashes and counter invariants. They cannot independently attest that a recording came from a particular machine.
