# Cost of keeping a stopped launcher across decisions

**Decision** · Leave `--task-launcher` opt-in. All four pairs favored it on this storage driver. The median of the four paired wall-time ratios was 0.8529, with a range of 0.6972 to 0.9808. One task and one host cannot establish a release default. The controller retains the container's backing storage while waiting for the next decision. This can cost more than 500 MiB here, even when QEMU has exited.

## CPython repair

Each pair used the same checkpoint release binary built at `90d739e`, alternating which arm ran first. The Intel Xeon Platinum 8573C Linux x86-64 host used a rootless Docker engine with the VFS storage driver. Each invocation began with a new controller, journal, container and offline guest. Filesystem caches were uncontrolled. [Raw trials](repairs/results.jsonl) include host pressure, binary and fixture hashes and the externally measured command time from launch through exit. Setup of the benchmark itself, receipt replay and human review are outside the measured command.

| Cycle | First | One container per check | One per task | Difference |
| --- | --- | ---: | ---: | ---: |
| 1 | Check | 26.540 s | 18.503 s | 8.037 s |
| 2 | Task | 22.468 s | 18.488 s | 3.980 s |
| 3 | Check | 20.203 s | 19.815 s | 0.388 s |
| 4 | Task | 27.740 s | 24.492 s | 3.248 s |

Each repair required the CPython reproducer, the same failed 10/16 attempt, the same corrected 16/16 private patch, a current citation and a durable receipt. The attached decisions were recorded. Bolt sent zero inference requests. All 24 guest boots were fresh. Review duration, actual model computation time and live charges are unknown.

| Median within each arm | One per check | One per task |
| --- | ---: | ---: |
| End-to-end command | 24.504 s | 19.159 s |
| First eligible candidate | 24.482 s | 19.136 s |
| All guest stages | 24.444 s | 19.098 s |
| Container creation | 8.618 s | 2.914 s |
| Restart checks | 0 s | 0.707 s |
| Attached execution | 14.874 s | 13.775 s |
| Cleanup including retirement | 0.227 s | 1.310 s |
| Controller peak PSS sample | 4,280 KiB | 4,356 KiB |
| QEMU peak RSS | 176,412 KiB | 176,266 KiB |
| Guest worker peak RSS | 9,860 KiB | 9,856 KiB |

Do not sum independent medians, add guest worker pages to QEMU or use these observations as whole-machine peaks. The pairwise ratio uses the two measurements from the same cycle. The largest remaining interval was attached execution.

## Isolation and failure controls

[Group trials](groups.json) exercised a focused test and a preservation test on two revisions in Python and JavaScript. Each invocation required exclusive creation of the same scratch marker. All four repairs used four separate logical intents and three restarts. Both correct changes passed, both clear-all changes failed and all four stale reviews were withheld.

[Interrupted tasks](stops/outcomes.jsonl) stopped after the baseline with the container held. Ctrl-C with stdin still open returned 130. A changed source returned 5 and preserved the developer's new bytes. A disconnected client returned 5. The measured time from intervention to exit, including teardown, ranged from 0.985 to 1.279 seconds. No task resumed or replayed work. A separate Rust recovery test cuts the durable removal record and confirms that both the launcher and the provider reservation survive.

## Repeat

Offline replay takes no guest, credential or private journal.

```sh
python3 scripts/test_task_launchers.py
python3 scripts/compare_task_launchers.py --out evidence/development/task-launchers/repairs --replay
```

For a fresh trial use a pinned guest and a new destination outside the checkout. The default comparison runs one pair. Add `--cycles 4` to match these samples.

```sh
python3 scripts/compare_task_launchers.py "$BH" --out "$DIR/repairs"
python3 scripts/check_task_stop.py "$BH" --out "$DIR/stops"
python3 scripts/check_groups.py "$BH" --scratch-witness --task-launcher --out "$DIR/groups.json"
```

The public folder contains the JSON Lines and summaries for the licensed fixtures. Preserve the original private run directory separately if reconciliation is needed.
