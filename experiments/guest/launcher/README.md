# Which part of a repair changed?

[The 100-pair stale-link series](blocks/README.md) measures the time saved by reusing a stopped launcher between checks. Each check still starts a fresh guest.

[Three two-pair pilots](pilots/PILOTS.md) cover a scripted stale-link bug, a Python checkout with all four add-ons and a CPython repair. Every check ran in a fresh VM. The first mandatory container creation differed sharply between arms of the first stale-link pair, so the pilot alone cannot support an efficiency claim.

From the repository root, replay all 12 arms without launching Bolt.

```sh
D=experiments/guest/launcher
for study in lanes checkout cpython
do
  python3 -ISB "$D/report.py" "$D/pilots/$study"
done
python3 -ISB "$D/test_report.py"
python3 -ISB "$D/test_series.py" "$D/pilots/lanes"
```

## Collection plan

For the [full series](SERIES.md), use the stale-link fixture. It includes a rejected candidate plus two checks on the right patch and has two repeated container creations that can be avoided. Run five consecutive blocks of 20 pairs in order on the same host. The pilot stays separate. Retain every arm, including failures, and allow no replacements. A missing or incomplete block makes the pooled comparison unavailable. The primary measure is repair through parent-observed exit. Report the even and odd order strata, the first mandatory creation and all avoided creation time separately. Check the pinned outputs and effects before interpreting speed. No result here permits changing the default in other projects.

Each pilot has a separate summary with exact check, effect and duration accounting. The reader accepts the lanes, checkout or CPython repair study. It imports only the standard library, opens local records and writes JSON to stdout. Save the report outside the capture. Keep pilot and confirmation directories separate.

A successful replay exits 0. Exit 1 means incomplete or inconsistent trials. Inspect `counts` and `rejected`. A missing directory means there is no observed arm. A nonzero recorded outcome counts as a failed arm. A partial or conflicting log is invalid. No ratios are available if any arm failed, a completion record is absent or the two sides differ on required behavior. An unreadable study header or unsupported format exits 2. A lower-level failure before a trial directory exists may be indistinguishable from a trial that never started. Keep the collection log.

## Read the output

- `per_check` creates a new outer container for each check. `per_task` restarts a stopped container with a fresh VM for each check. Only the fix invocation can use this option. The checkout export has its own default-profile recheck.
- `paired.primary_us.task_over_check` divides each task-launcher wall time by its paired control. Values below one are faster. The reported p50 is the median of these ratios. The p95 uses nearest rank. In a two-pair pilot it is the larger observation.
- Lanes and CPython measure launch through parent-observed repair completion. Parent exit detection can add delay. Checkout measures from the start of the scripted peer through the independent recheck. This includes a scripted review, export and validation. Human acceptance remains pending. Project setup, doctor and later explanation and recovery reads are outside the checkout timer.
- `arm_stats` distinguishes controller time to baseline grade, first eligibility and receipt completion. The two three-check repairs deliberately reject one intermediate edit. Its `fix_rejected_us` includes guest work, grade and recording. The measured arm can still succeed.
- `largest_median_bucket` identifies the biggest component by median duration. `per_check_minus_per_task` gives paired differences in microseconds. Positive means shorter with the stopped launcher. Each wall time is partitioned into packing, engine checks, creation, restart inspection, attachment, cleanup, other guest work, other controller time and the gap outside the receipt. The checkout total also includes review/export, the gap between timed calls and the recheck partition. Cleanup includes final launcher retirement. The gap outside a receipt cannot distinguish setup, shutdown, scheduling or decoding. The first container creation remains necessary. Only repeated creates can be avoided.
- The script checks these partitions **per sample** on one host clock. Medians need not sum. VM elapsed time falls within attachment. Guest driver time has its own clock. CPU can exceed elapsed time. Controller PSS and QEMU or worker RSS are distinct measurements. Worker pages may be counted in QEMU. Whole-workload peak, host storage cost and human review time are unavailable here.

## Confidence and replay

Use the original collector’s audit as well. This summary checks fixed source and outcome fingerprints, inventories, unique task and operation IDs, settlement, a serial timing path, each independent grade, controller and nested guest counters, the output streams bound by each format and the completion marker. The CPython collector hashes only the run stream. The remaining trace and recovery records are internally cross-checked. Digest checks detect inconsistency and cannot attest to authorship or independently recover the parent’s wall clock.

From the repository root, run `python3 -ISB PATH/test_report.py` to check the pinned reference data, the known rejected edit and synthetic controls for overlapping timing, inconsistent grades, missing evidence, wrong exits, inflated VM counters, unsettled work and incomplete delivery. `python3 -ISB PATH/pins.py PATH_TO/pair.py PATH_TO/checkout_pair.py` displays the expected fingerprints. The old CPython fixture supplies the repair behavior. Its contract is recomputed with the measured alpha.8 checker. Test fixtures never start a controller, provider or guest.

A few repeated tasks on one shared host do not establish a default. Keep paired setup, ambient pressure and every failed attempt in the interpretation.
