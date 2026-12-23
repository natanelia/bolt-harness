# Gate A evidence

[Open the interactive record](report.html) · [Release acceptance summary](acceptance/summary.json) · [Example patch](acceptance/python-patch/change.patch) · [Setup](../docs/RUNNER.md)

**Recorded 23 December 2026 on Linux x86-64.** The receipts are historical. Human review is pending. There was no paid inference and no user checkout was modified. This is one development fixture across three language runtimes. The results cannot establish general coding accuracy, production isolation, native compatibility on other operating systems or a 10× speedup.

## The three entry paths

All three Python paths reproduced the same stale AB edge from the input AB AC BA after deleting B. All three kept AC alone, preserved the old list, passed all 43 other cases and skipped none. The recipe and agent generated identical candidates. The independently authored external diff used a different predicate with the same typed output digest. The agent here is a deterministic local decision service.

| Recorded attempt | Pass count | Process time | Machine outcome |
|---|---:|---:|---|
| [Python recipe](acceptance/python-recipe.json) | 44 / 44 | 50.90 s | Verified |
| [Python agent](acceptance/python-agent.json) | 44 / 44 | 47.28 s | Verified |
| [Python external diff](acceptance/python-external.json) | 44 / 44 | 43.84 s | Verified |
| [Clear all links](acceptance/clear-all.json) | 2 / 44 | 51.00 s | Failed the first witness and 41 other cases |
| [JavaScript recipe](acceptance/javascript-recipe.json) | 44 / 44 | 50.51 s | Verified |
| [TypeScript diff](acceptance/typescript-external.json) | 44 / 44 | 48.20 s | Verified |
| [Rechecked exported patch](acceptance/recheck-export.json) | 44 / 44 | 35.12 s | Verified on two fresh guests |

In the agent acceptance run, the checks accounted for 46.89 of the 47.28 seconds. The candidate check lasted 24.52 seconds. The baseline took 22.37 seconds. The fake decision took 34 microseconds. Both clean guests must remain part of this comparison. The first eligible candidate appeared at 47.26 seconds. The controller's peak sampled PSS was 1.97 MiB. QEMU's peak RSS was 213.32 MiB. Its guest worker reached 12.23 MiB. These values overlap and have different meanings. The machine review and explanation commands together took 16.4 ms. Human time remains unknown.

The acceptance run overlapped cross-compilation. Use these elapsed values to understand individual attempts. They are unsuitable for ranking languages and agent routes. The separate latency trials use a fixed workload per condition.

## What failed safely

| Intervention | Expected exit | Observed evidence |
|---|---:|---|
| [Alter the tests](acceptance/changed-test.json) | 2 | The patch named another file. No code ran. |
| [Offer 128 MiB](acceptance/memory.json) or [zero seconds](acceptance/timeout.json) | 3 | The task stopped before model or guest work. |
| [Interrupt after creation](acceptance/cancelled.json) | 130 | Baseline stopped, teardown confirmed, no later operation. |
| [Change the preimage during execution](acceptance/changed-during-run.json) | 5 | The subsequent edit survived. No candidate guest ran. |
| [Review after a source edit](acceptance/old-revision.json) | 5 | The earlier positive receipt became stale. A subsequent export was denied. |
| [Remove the last journal byte](acceptance/torn-journal.json) | 6 | Recovery stayed unresolved. No claim or replay. |

The acceptance harness also checks the unchanged modes and bytes of every fixture file, including an untracked edit, a synthetic index, HEAD and a restricted sentinel. It tests denied host apply, attempts to export into the base and attempts to export a failed result. The [Rust tests](platforms/linux-offline-tests.txt) cover an absent, reordered or truncated result, incomplete durability barriers, corruption, output backpressure and a forged or inconsistent positive record. The [separate live probe](platforms/linux-guest-tests.txt) exercised all 44 baseline cases inside a new VM.

The [portable bundle](acceptance/python-patch) is an export made before the deliberate source edit. Its checksum establishes internal consistency. Anyone able to replace the entire bundle can change that checksum. The HTML view, bundle review and example downloads confer no authority over a live source.

## Measurement protocol

The pinned Linux binary has SHA-256 `8ee068d03c4adbd5bfaa67a8dd8bc9ebeb40a0c062367e23a37fb546092e39a1`. The host reported Intel Xeon Platinum 8573C, Linux 6.18.64, five visible CPUs with a four-CPU quota and a 16 GiB cgroup limit. JSON Lines begin with binary, hardware and workload metadata. Each trial records ambient load, cgroup memory and CPU throttling when available. Pressure-stall data was unavailable. A separate final record summarizes the measured attempts.

The harness measures elapsed time outside the CLI, from process launch through complete output capture and exit. Each run has fresh state. Host page caches are uncontrolled. No machine restart or cache flush separates runs. Each condition has one uncounted warm-up. Nearest-rank p50 and p95 include observed failures. The time-loss measure charges the full 120-second deadline to failed or late attempts. The process metric excludes building, preparing the executable, and human review. Qualification here checks only machine evidence on the synthetic problem.

| Workload | Observations | p50 | p95 |
|---|---:|---:|---:|
| [Local readiness](trials/doctor.jsonl) | 100 / 100 succeeded | 3.195 ms | 6.596 ms |
| [One literal in a 96-byte Python file](trials/ask.jsonl) | 100 / 100 succeeded | 3.909 ms | 9.847 ms |

The first candidate optimization removes repeated Python standard-library compilation when the trusted guest starts. The control and experimental runners independently boot the baseline and candidate. The second build adds precompiled bytecode for trusted imports only. The controller pins a different image and contract digest per arm. Candidate code, expected outputs, timing budget, memory limits and the number of checks are fixed. The primary comparison is the ratio of mean time loss. The arm order is shuffled within each pair with seed 20261220. The normal release uses the control image. Repeated measurements on one fixture cannot meet the PRD's multi-project promotion rule.

## Development observations kept separate

- The [five-pair pilot](trials/development-pilot.jsonl) used earlier image and executable identities during other builds. The median changed from 44.91 s to 28.60 s. The observed p95 rose from 50.86 s to 53.14 s. These data cannot justify a default change.
- An earlier wrong-patch run hit a guest budget during compilation. It ended with exit 3. A separate isolated experiment showed the expected exit 1. The pinned acceptance run also rejected the patch with exit 1. A timeout alone cannot demonstrate an assertion failure.
- A debug acceptance pass encountered a binary replacement between execution and review. The changed checker identity correctly produced exit 5. The harness now pins a copy of the chosen executable for the entire session.
- Development observations, gate cases and controlled timing runs are different experiments. No earlier failures have been converted into qualified observations.

## Reproduce from source

Run these commands from a trusted checkout. Use a new output path for each experiment. The first command verifies receipt identities, precise patch preimages and postimages, trace ordering, trial pairing and agreement between the report and its sources. The optional browser smoke test uses Python Playwright and installed Chromium in a fresh, offline test context.

```sh
python3 scripts/report.py --check
python3 scripts/test_report.py
python3 scripts/native_smoke.py --binary target/release/bh --bundle evidence/acceptance/python-patch
python3 scripts/measure.py --scenario ask --binary release=target/release/bh --rounds 100 --out /tmp/bh-ask.jsonl
python3 scripts/measure.py --scenario doctor --binary release=target/release/bh --rounds 100 --out /tmp/bh-doctor.jsonl
```

The guest commands require the [offline runner](../docs/RUNNER.md). To repeat the two-arm experiment on a trusted Linux host, build both variants and retain separate copies before timing. Newly built images can have distinct IDs.

```sh
work=$(mktemp -d)
sh scripts/build-linux.sh
cp target/release/bh "$work/control"
sh scripts/build-linux.sh --experimental-bytecode
cp target/release/bh "$work/bytecode"
python3 scripts/gate_a.py --binary "$work/control" --out "$work/acceptance"
python3 scripts/measure.py --scenario demo --language python \
  --binary control="$work/control" --binary bytecode="$work/bytecode" \
  --rounds 100 --out "$work/paired.jsonl"
```

Do not combine results across binaries, capacities or policy versions. More work remains on paid entitlement, real tasks, human review, independent sealed grading, native hosts and whole-workload memory. None is inferred from this development record.
