# What Bolt checked

[Interactive example](report.html) · [All timed attempts](acceptance/summary.json) · [Exported patch](acceptance/python-patch/change.patch) · [Model checks](../formal/README.md) · [Run it locally](../docs/RUNNER.md)

**Bolt 5.0.0-alpha.2 · 23 December 2026 · Linux x86-64**. This is a historical record of one synthetic bug. Bolt ran the code in fresh offline Linux guests. A separate Rust checker compared the outputs. No provider was contacted, the charge was $0 and the original checkout stayed untouched. Human review is pending.

## Did the fix work?

Deleting B from AB AC BA should leave AC alone. Before the fix, AB remained as well. The three Python routes produced the required result, preserved the original list, passed the 43 other cases and skipped none. The local agent made one scripted decision. Its patch matched the built-in repair exactly. A separately written [external diff](../examples/python/agent.patch) used different code and produced the same typed results.

| Attempt | Checks passed | Process time | Outcome |
|---|---:|---:|---|
| [Python built-in repair](acceptance/python-recipe.json) | 44 / 44 | 26.10 s | Verified |
| [Python simulated agent](acceptance/python-agent.json) | 44 / 44 | 26.06 s | Verified |
| [Python external patch](acceptance/python-external.json) | 44 / 44 | 30.19 s | Verified |
| [Clear every link](acceptance/clear-all.json) | 2 / 44 | 26.02 s | Lost AC in case 0 |
| [Keep links with both ends deleted](acceptance/both-removed.json) | 30 / 44 | 24.86 s | Passed case 0, kept BB in case 5 |
| [JavaScript built-in repair](acceptance/javascript-recipe.json) | 44 / 44 | 24.53 s | Verified |
| [TypeScript external patch](acceptance/typescript-external.json) | 44 / 44 | 33.88 s | Verified with type stripping |
| [Recheck the exported patch](acceptance/recheck-export.json) | 44 / 44 | 25.39 s | Verified in two new guests |

### Which plausible mistakes did the checks catch?

The [filter trial](trials/filter-matrix.jsonl) built 16 small patches in each language. Each rule used only two facts about a link, whether the start was deleted and whether the end was deleted. All 48 patches ran against the entire suite in 96 fresh guests. The checker accepted one rule per language. The original example rejected 42 bad patches. The three others passed that example but kept B→B, which case 5 caught. Dropping that case from a two-example preview would have hidden all three errors.

This covers every rule expressible with those two facts. Other errors can change the link order, discard duplicates or modify the old map. The complete checker still runs all 44 cases on each revision. The [interactive report](report.html) lets you vary the four choices for any of the three languages.

### Where the time went

The [agent event stream](acceptance/python-agent.events.jsonl) records setup, isolation, the original failure, a simulated decision, patch creation, a second guest, acceptance and delivery. Of the 26.06 seconds, the original check took 12.57 seconds and the patched check took 13.11 seconds. Together these checks were 98.5% of the elapsed time. The simulated decision took 16 microseconds. The first eligible candidate appeared at 26.04 seconds. Loading the review and explanation together took 9.295 milliseconds. These times exclude human review. A single run per path cannot rank languages or model services.

In that run the controller’s peak sampled proportional set size (PSS) was 2.16 MiB. QEMU’s peak resident set size (RSS) was 213.41 MiB. The nested guest worker reached 12.25 MiB. These numbers overlap. The host lacked a dedicated workload cgroup, so they do not establish a hard aggregate memory limit.

## What stopped safely?

| Intervention | Exit | Observed result |
|---|---:|---|
| [Change the patch after preview](acceptance/changed-patch.json) | 5 | The full candidate ID differed. No guest started. |
| [Edit a test in the patch](acceptance/changed-test.json) | 2 | A second file was outside the contract. No guest started. |
| [Offer 128 MiB](acceptance/memory.json) or [zero seconds](acceptance/timeout.json) | 3 | No model or guest work was admitted. |
| [Interrupt the baseline](acceptance/cancelled.json) | 130 | Bolt confirmed teardown and performed no edit. |
| [Change the source during execution](acceptance/changed-during-run.json) | 5 | Bolt preserved the later edit and skipped the candidate guest. |
| [Reopen a receipt after a source edit](acceptance/old-revision.json) | 5 | The original result became stale and a second export was denied. |
| [Remove the last journal byte](acceptance/torn-journal.json) | 6 | The reader refused automatic replay and export. |
| [Fill an isolated 4 KiB volume](platforms/linux-faults.json) | 6 | Both a 4,096-byte partial write and a zero-byte write left unusable evidence. |
| [Interrupt the candidate](platforms/linux-faults.json) | 130 | The patch remained private. The carrier was gone before the result was announced. |
| [Kill a test controller after guest startup](platforms/linux-faults.json) | 6 on recovery | There was no terminal event. Review and export retained the exact pending effect and never retried it. |

The crash experiment uncovered a race in the first version of the test harness. The local engine reported process exit before completing automatic container removal. A separate inventory check confirmed eventual removal. The revised test waits for the two events separately. On the recorded run, the first probe after exit still found the container. The second confirmed removal after 240 ms including the probe interval. Review and export remained blocked before and after removal.

A [public export](acceptance/python-patch) contains the base manifest, patch, receipt and a checksum over the three. Anyone able to rewrite all four can replace that checksum. Portable review checks internal consistency only. The exported example predates the deliberate change of source.

### What did the model checkers find?

The [seven models](../formal/README.md) explore which steps can occur, including crashes and interruptions. The [saved results](formal/results.json) include a counterexample for every one of 25 deliberately weakened rules. Both tla-ts 0.0.24 and TLC 1.8.0 checked the six TLA+ specifications and 24 weakened variants. The TypeScript filter and its weakened variant used tla-ts.

| Question | Model | Distinct states |
|---|---|---:|
| When can a change be verified or exported? | BoltRepair | 5,287 |
| What is safe to read after a crash? | BoltJournal | 81 |
| Can a slow reader cause a false success or block shutdown? | BoltOutput | 37 |
| Do two examples distinguish all endpoint rules? | filter.tla.ts | 16 |
| Are the 14 recorded tasks consistent with the controller model? | BoltReplay | 101 |
| Are all 48 recorded filter outcomes consistent with the independent calculation? | BoltMatrix | 48 |
| Do the 26 journal copies agree with the recovery rule? | BoltRecovery | 64 |

An earlier journal format could report success after a crash between preparing the receipt and making the final delivery decision. The reader now requires that separate decision. These checks cover finite models and selected observations. They cannot prove the entire executable or its isolation boundary correct.

### Can a user stop a search?

The [Linux test](platforms/linux-x86_64-console.txt) sent SIGINT after the plan. The [Windows x64](platforms/windows-x86_64-console.txt) and [Windows ARM64](platforms/windows-arm64-console.txt) compatibility tests typed Ctrl+C in private Wine terminals. Each process cancelled with exit 130 and no answer. A stalled output pipe produced an incomplete stream and exit 5 on all three. A separate [programmatic Ctrl+Break experiment](platforms/windows-x86_64-break-diagnostic.txt) did not obtain a confirmed interrupt. Native Windows remains untested.

## Repeated measurements

The Linux release executable has SHA-256 `248c1687c2b768576251d5da571c3caf1f4ce44d5303aa34e1e2a8ec58dad85c`. The shared Linux 6.18.64 host reported an Intel Xeon Platinum 8573C, five visible CPUs, a four-CPU quota and a 16 GiB cgroup limit. The raw samples include cgroup memory, load and CPU throttling. Pressure-stall counters were unavailable.

Each condition used one uncounted warm-up and 100 measured trials. Each had a new process and private state. Actual repairs used two clean VMs. Host caches were uncontrolled. Elapsed time covers launch through exit, including output capture. Builds, image construction, human review and initial executable staging are separate. Percentiles use nearest rank. A failed or late delivery costs the full 120-second deadline in the time-loss comparison.

| Workload | Qualified | Median | 95th percentile |
|---|---:|---:|---:|
| [Local readiness](trials/doctor.jsonl) | 100 / 100 | 2.150 ms | 4.187 ms |
| [Static filter prediction](trials/preview.jsonl) | 100 / 100 | 2.221 ms | 4.558 ms |
| [One literal in a 96-byte file](trials/ask.jsonl) | 100 / 100 | 2.655 ms | 4.673 ms |

## How much memory did search need?

The [concurrent read trial](trials/memory.jsonl) started one process or ten processes at once, in random order, for each of 100 measured pairs. Each reader searched the same 512 KiB single line for eight overlapping literals and retained one hit per query. The harness independently verified all counts, byte offsets and truncation indicators. The 1,100 measured searches completed without creating task state.

| Processes | Batches with a simultaneous sample | Median group PSS | 95th percentile | Largest observation |
|---|---:|---:|---:|---:|
| 1 | 100 / 100 | 2.89 MiB | 2.90 MiB | 2.90 MiB |
| 10 | 100 / 100 | 8.91 MiB | 9.81 MiB | 10.42 MiB |

An external sampler read Linux `smaps_rollup` at approximately 5 ms intervals. Each number summarizes the highest sampled sum of PSS while all processes in the batch were alive. All 200 measured batches had at least one such observation. The host reported no cgroup out-of-memory events during this run. Sequential reads of the process counters and short lifetimes create uncertainty. The data exclude the sampler, any guest and unrelated services. They cannot measure retention in a long-lived controller or establish the whole-workload ceiling.

On the earlier development binary, the [first memory attempt](trials/memory-interrupted.jsonl) stopped after 17 recorded batches when Linux denied a descriptor read during sampling. It has no terminal summary. The final sampler counts that interval as unavailable only when a tracked process descriptor confirms an exit within 50 ms. Other permission failures still abort the trial. A fresh full series was collected with access to the child process counters.

## Independent checks and limits

- The [Linux tests](platforms/linux-offline-tests.txt) and [minimum Rust version tests](platforms/linux-rust-1.91.0-tests.txt) each passed 35 offline tests. A [separate live probe](platforms/linux-guest-tests.txt) reproduced the bug with 44 observations. The 500 MiB unit test exercises bounded chunk retention in memory. It does not measure terminal response under a real pipe flood.
- The [workspace guard suite](platforms/linux-guard-tests.json) started 199 CLI processes. Committed, staged, working and untracked files, modes, timestamps and refs survived a CRLF repair. An exported patch passed `git apply --check`. A replacement file with identical bytes invalidated the prior receipt. The lab also checked 800 literal lookups, 16 invalid bundles, six file-size limits and a stalled 4 KiB pipe.
- The guard suite recorded 25 incomplete or inconsistent journal variants, one intact copy and the identity of each unresolved intent. All damaged records refused review and export. The intact copy produced the original patch. The [TLA+ reader](../formal/BoltRecovery.tla) compares those observed exits with the recovery rule after a crash.
- The [CI wrapper](../scripts/ci_check.py) independently reconstructs all 44 expected observations. A [live run](platforms/linux-ci-comparison.jsonl) returned verified for the selected diff, stale when presented another diff under the same selection and failed when asked to check the clear-all change. The [recording tests](../scripts/test_recordings.py) change temporary copies of the patch, verdict, host, trial order, memory samples and formal results. The [seven protocol tests](platforms/linux-ci-tests.txt) reconstructed the contract digest from the source files, changed individual inputs, removed individual events and altered evidence, sequence, timing, policy, obligations and effects. A malformed input cannot count as a positive job.
- See [platform evidence](../docs/PLATFORMS.md) for the native, emulated and compile-only results. No host apply, publication, account change or paid provider was exercised.

## Earlier measurements

The [earlier filter trial](trials/pre-shutdown-filters.jsonl) used the build before the Windows shutdown fix. It made the same 48 classifications. The release trial repeats every check because the new source changes the contract identity.

The [five-pair pilot](trials/development-pilot.jsonl) used earlier executables and images. The [earlier 100-pair comparison](trials/alpha1-paired.jsonl) used alpha.1 during other development activity. Both arms qualified in every measured pair of that comparison. Median time was 29.64 seconds for the control and 21.59 seconds for precompiled imports. These recordings are retained separately. They do not contribute to the alpha.2 figures.

## Reproduce the checks

Start in a trusted archive. Examples use the all-platform ZIP layout. Use the matching `bh` in an individual platform archive. The report and event tests use Python 3.10 or newer and the standard library. Optional browser tests need Python Playwright and Chromium. The page is self-contained and the test refuses external network requests.

```sh
binary=bin/linux-x86_64/bh
python3 scripts/report.py --check
python3 scripts/test_ci_check.py -v
python3 scripts/test_recordings.py -v
python3 scripts/test_report.py
python3 scripts/native_smoke.py --binary "$binary" --bundle evidence/acceptance/python-patch
```

Use [the model-checking guide](../formal/README.md) to check the recorded cases without executing a guest. For fresh Linux experiments use a private scratch location outside a project. The memory trial needs access to the test processes’ own Linux counters. The guest steps require the [offline execution profile](../docs/RUNNER.md). The fault lab fills a small disposable volume and interrupts its own test processes.

```sh
work=$(mktemp -d)
for action in doctor preview ask; do
  python3 scripts/measure.py --scenario "$action" --binary release="$binary" \
      --rounds 100 --out "$work/$action.jsonl"
done
python3 scripts/memory_lab.py --binary "$binary" --out "$work/memory.jsonl"
python3 scripts/gate_a.py --binary "$binary" --out "$work/acceptance"
python3 scripts/guard_tests.py --binary "$binary" --live --out "$work/guards.json"
python3 scripts/fault_lab.py --binary "$binary" --live --out "$work/faults.json"
python3 scripts/predicate_lab.py --binary "$binary" --live --out "$work/filters.jsonl"
```

The comparison needs a separately reviewed image and build. Rebuilds can have different image IDs and executable hashes. The CI consumer, fault lab and live filter comparison are pinned to the supplied release. Use the supplied binary for those claims. A different build requires an independent review before changing the pins and collecting fresh evidence.

```sh
sh scripts/build-linux.sh
cp target/release/bh "$work/control"
sh scripts/build-linux.sh --experimental-bytecode
cp target/release/bh "$work/bytecode"
python3 scripts/measure.py --scenario demo --language python \
    --binary control="$work/control" --binary bytecode="$work/bytecode" \
    --rounds 100 --out "$work/paired.jsonl"
```

Keep builds, source revisions and policy versions separate. Further work includes real project contracts, native Apple and Windows trials, an approved metered provider, blind external grading, human review and long-session memory tests.
