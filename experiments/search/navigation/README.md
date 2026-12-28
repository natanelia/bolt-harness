# Search again after opening a file

Can a second independent question use an earlier **comparison** after a single-file inspection? Bolt still reads every eligible file for every search. If the full digest differs, it repeats the comparison before answering. A new grant, file selection or invalid command cannot retain this shortcut. The [terminal tests](../../../scripts/check_find_view.py) handle those cases separately.

## Plan fixed before the comparison

Measure the complete sequence from a warm terminal with an empty selection history. Use two independent sets of four literal terms on 8,192 generated files at 512 bytes each. Each set includes three hits and one absence. First search, open the first match, then search for a symbol from the last line of that file along with the other terms. No agent decision, network or model inference.

* **Primary** — sum the three observed command durations per round, report p50 and nearest-rank p95 in milliseconds. Compare the two Bolt revisions at equal concurrency and compare each to the warm Codex executor.
* **Secondary** — time each step, check bytes returned by read syscalls, aggregate process CPU per command and sample process PSS after each sequence. Count paired wins and median ratios. Record first-use delays separately. Do not include fixture construction, typing, diagnostic capture outside the command, resetting the selection or starting the long-lived processes.
* **Controls** — alternate all six arms with a fixed shuffled order over one discarded warm-up and 100 measured rounds. Run serial and three-worker Bolt from `4f7eaf1` and `a3a9aeb` in their own pseudo-terminals. For Codex use `command/exec` through one initialized app server, read-only and network off. Both Codex and the standalone comparison call the same four-worker ripgrep and cat. A different task or agent could choose different operations.
* **Correctness** — require matching paths, bytes, line numbers, hit and absence counts and exact file contents. Require full terminal replies from Bolt, a new selection each round, matching source digests and expected byte counts. Pin all binaries, script digests, fixture, revisions, order and volume. Reject missing rounds and extra records. The timing comparison does not equate the tools' source validation or permissions.

## Reproduce

Use Linux x86-64 with the pinned tools and at least four CPUs. Prepare the [release toolchain](../../../docs/NATIVE_VALIDATION.md) and a new working folder. Historical digests deliberately reject a changed executable or measurement method.

```sh
lab=experiments/search/navigation
python3 -ISB "$lab/test_navigation.py"
work=$(mktemp -d)
for rev in 4f7eaf1 a3a9aeb
do
  python3 -EsB scripts/build_matrix.py --checkpoint --revision "$rev" --target linux-x86_64 --out "$work/$rev"
done
taskset -c 0-3 nice -n 10 python3 -ISB "$lab/navigation.py" --matrix "$work" \
  --codex "$CODEX" --rounds 100 --record "$work/repeat.jsonl"
python3 -ISB "$lab/navigation.py" --audit "$work/repeat.jsonl"
```

## Identity correction

The [first 100-pair recording](initial.jsonl) completed all queries. Its replay failed after capture because the first recorder compared two source identifiers with constants from the pilot. A live identifier binds the root and file identity. The generated directory is different on each run. It would be incorrect to require those roots or inodes to stay fixed between runs.

The updated reader accepts that historical file **only** at the exact SHA-256 of the complete original recording, with its original recorder digest. It checks its dynamic identities against every terminal transcript. Future measurements must also recalculate both identities through both Bolt CLIs after the trial and match the ones at the start. Those four extra comparisons are outside timing. All other checks remain. Tests reject a changed member, a fabricated historical record and an extra record after the footer.

Replay with `python3 -ISB experiments/search/navigation/navigation.py --audit experiments/search/navigation/initial.jsonl`. On this first sample, complete p50 / p95 in ms was 239.06 / 337.32 before and 181.49 / 283.70 after for serial Bolt, 135.96 / 218.67 before and 103.98 / 166.67 after for the optional reader, 179.52 / 296.43 for Codex and 68.56 / 110.55 for the shell utilities. Keep the independent repeat separate.

## Independent repeat

**The second search read about half as many bytes.** On this unchanged tree the median fell from 119.23 to 62.32 ms at the default concurrency. Opening the intermediate source was already under half a millisecond at p50. The first serial search is still considerably slower than Codex with four ripgrep workers. At the default setting the complete three-command sequence was close to Codex. The optional parallel reader won every paired sequence in this sample and used more CPU than the default.

| 100 warm pairs | First search | Open file | Second search | Complete | Wins vs Codex on complete |
| --- | ---: | ---: | ---: | ---: | ---: |
| Serial before | 120.66 / 164.54 | 0.47 / 2.68 | 119.23 / 168.73 | 240.20 / 333.72 | 10 |
| Serial after | 119.63 / 186.30 | 0.44 / 2.28 | 62.32 / 98.09 | 183.07 / 273.08 | 44 |
| Three readers before | 68.69 / 105.61 | 0.43 / 0.96 | 65.74 / 94.09 | 137.42 / 198.32 | 96 |
| Three readers after | 66.10 / 97.34 | 0.46 / 0.81 | 34.80 / 58.55 | 102.03 / 164.25 | 100 |
| Codex, four workers | 73.51 / 140.76 | 36.25 / 126.98 | 66.77 / 116.11 | 182.67 / 322.28 | — |
| Direct utilities, four workers | 32.96 / 49.35 | 2.94 / 3.61 | 32.07 / 52.45 | 68.89 / 114.55 | 99 |

Times are milliseconds, p50 / p95. Each complete observation sums sequential commands in one round. The median of paired complete after/before ratios was 0.763 for the default and 0.744 with the three readers. The complete after/Codex ratios were 1.017 and 0.578 respectively. This cohort does not cover a first search across different projects or a file that changes between questions. Only the live terminal lookup uses the retained comparison.

| Bolt | Second search CPU ms, p50 / p95 | Bytes read p50 | Controller PSS KiB, p50 / p95 |
| --- | ---: | ---: | ---: |
| Serial before | 118.98 / 167.22 | 8,391,645 | 3,976 / 3,976 |
| Serial after | 62.34 / 97.93 | 4,197,341 | 3,976 / 3,996 |
| Three readers before | 163.20 / 216.58 | 8,394,652 | 3,980 / 4,000 |
| Three readers after | 86.91 / 133.97 | 4,198,850 | 3,984 / 4,004 |

Bytes include terminal input and bookkeeping visible through the process `rchar` counter. These are logical reads from warm files. The four terminals used separate copies of their binaries. PSS excludes the measurement process and the separate Codex server. Each program started once. The initial prompts took 14.48 and 8.93 ms serial, 7.38 and 63.73 ms parallel, before and after respectively. The Codex server initialized in 187.97 ms. These setup observations have one sample each.

Linux x86-64 6.18.64, Intel Xeon Platinum 8573C, overlayfs, four CPUs 0–3, 400 ms per 100 ms quota, shared host, nice 10. One-minute load moved from 1.71 to 2.51. Pressure counters were unavailable. Python 3.12.14, Bolt 5.0.0-alpha.11, Codex CLI 0.172.0-alpha.2, ripgrep 15.2.0, GNU cat 9.7. Scheduling and process-launch overhead can change the ranking. Neither set of 100 paired trials establishes a win across models or repositories.

[Recorded sample](repeat.jsonl) · `python3 -ISB experiments/search/navigation/navigation.py --audit experiments/search/navigation/repeat.jsonl`
