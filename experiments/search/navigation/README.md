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
