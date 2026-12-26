# Repair through paired export

26 December 2026 · Rust release builds · Linux x86-64

For a one-line edit in a 112,911-byte TypeScript file, the local repair plus paired export took **25.32 ms** at the median, down from **29.22 ms**. On a file with 130,000 blank lines it took **26.83 ms**, down from **69.16 ms**. The smallest fixture shows no consistent speed benefit. Its p95 was slower in the combined trial.

## What changed

1. [Render from matching boundaries](../../../src/edit/line.rs) when one line changes and the complete suffix matches. Multi-line, insertion and deletion cases still go through the general diff. [Render trial](render.jsonl) compares `636d0ec` with `f1d002c`.
2. Find distant line boundaries by counting newlines in 4 KiB blocks. Copy untouched bytes between hunks in one operation. Check the exact old and new offsets and every hunk line. [Cursor trial](cursor.jsonl) compares `f1d002c` with `7a89d47`.
3. [Combined trial](combined.jsonl) directly compares `636d0ec` with `7a89d47`. This separate run measures both changes together. The two individual gains cannot be added.

## Combined results

Each cell gives the original and revised values. Peak RSS is the median of the larger of the two process peaks in each run, in KiB. Times are milliseconds. Wins count pairs where the revised build finished sooner.

| Shape | Bytes | Median | p95 | Median CPU | Peak RSS | Wins / 100 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Small | 51 | 16.59 → 16.29 | 26.88 → 32.01 | 13.72 → 13.13 | 5,840 → 5,780 | 50 |
| TypeScript declarations | 112,911 | 29.22 → 25.32 | 43.01 → 35.45 | 26.72 → 21.71 | 6,224 → 6,164 | 81 |
| Repeated comment lines | 126,051 | 37.64 → 26.10 | 59.57 → 40.71 | 34.71 → 23.01 | 6,840 → 6,248 | 96 |
| 130,000 blank lines | 130,051 | 69.16 → 26.83 | 123.14 → 41.64 | 66.89 → 24.15 | 11,188 → 6,264 | 99 |
| CRLF, no final newline | 120,051 | 35.06 → 25.95 | 52.07 → 39.79 | 32.35 → 23.18 | 6,480 → 6,232 | 91 |
| Two distant edits | 120,066 | 32.89 → 28.86 | 48.05 → 43.95 | 29.74 → 26.28 | 6,352 → 6,292 | 72 |

### Separate trials

| Shape | Render median | Cursor median |
| --- | ---: | ---: |
| Small | 15.19 → 14.48 | 14.87 → 15.43 |
| TypeScript declarations | 28.63 → 25.15 | 25.44 → 22.97 |
| Repeated comment lines | 34.92 → 28.51 | 29.36 → 23.84 |
| 130,000 blank lines | 65.53 → 39.95 | 41.12 → 24.55 |
| CRLF, no final newline | 32.37 → 26.75 | 28.26 → 24.77 |
| Two distant edits | 31.67 → 31.19 | 31.08 → 28.14 |

## Scope and checks

The [driver](../../../scripts/bench_patch.py) ran on an Intel Xeon Platinum 8573C under a four-CPU quota with a 16 GiB memory limit. The inputs and private state were on RAM-backed storage. Both builds used the Linux musl checkpoint profile, release ThinLTO and LLVM IR capture. Each trial used one warm-up pair and 100 measured pairs per shape. The driver shuffled shape order and alternated which build ran first. The logs include input and executable hashes, environment samples and each individual measurement.

Every result requires two new processes. `bh fix` receives one or two scripted inspections and a private change via the attached session route. A text contract verifies the old and new spellings and an unaffected declaration. `bh export --with-undo` reads the receipt and writes both directions. Wall time sums those sequential process intervals through exit. The driver checks the exact observations, source and candidate identities, receipt, both patches and original checkout. It excludes fixture setup, driver-side grading and teardown. All 3,600 measured repairs and exports passed. The [Git round trip](../../../scripts/check_undo.py) and [bounded cursor model](../../../formal/PatchCursor.tla) check other failure modes separately.

These are development fixtures on one shared machine. Process startup, memory layout and scheduling affect small measurements. No inference, human review, guest code execution or physical disk latency is included. The literal checks establish only the stated text contract. Real task performance and the PRD's cross-project promotion criteria remain open.

## Repeat or audit

From the repository root, set `CONTROL` and `TRIAL` to the two release executables and `RAM` to a private directory on a memory filesystem. Use a fresh output path.

```sh
python3 -EsB scripts/bench_patch.py --control "$CONTROL" --trial "$TRIAL" \
  --control-revision "$(git rev-parse 636d0ec)" --trial-revision "$(git rev-parse 7a89d47)" \
  --work "$RAM" --storage ram --samples 100 --out patch-combined.jsonl
for trial in render cursor combined
do
  python3 -EsB scripts/bench_patch.py --audit "evidence/development/patch/$trial.jsonl"
done
```
