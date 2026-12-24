# Isolated test groups on Linux x86-64

A single interleaved run of `scripts/compare_launchers.py` exercised 32 fresh QEMU guests in eight invocations of the same development binary using rootless Docker with VFS. The [raw pairs](launcher-pairs.jsonl) include the binary digest, order, kernel, verdict, tool spans and creation, attachment and teardown intervals. Each task used frozen example and regression files on both base and candidate. The test files exclusively created the same scratch filename on every start to expose carryover. Both arms returned identical evidence, rejected changed inputs at review and left the original sources unchanged.

| Synthetic patch | Per-file launch, s | Per-group launch, s | Check |
|---|---:|---:|---|
| Python targeted | 24.026 | 21.299 | Verified |
| Python clear-all | 22.507 | 19.663 | Failed |
| JavaScript clear-all | 37.689 | 36.081 | Failed |
| JavaScript targeted | 39.222 | 38.147 | Verified |

Across the four pairs the median grouped-to-default command wall-time ratio was 0.922. In the first pair, creation fell from 7.13 to 2.84 seconds while attached execution rose from 16.12 to 17.35 seconds. Attached execution was the longest interval on every path. Guest execution and interpreter timing are nested within this interval.

There is only one observation per arm and condition. OS cache state and host pressure were uncontrolled. These are synthetic patches with no model, paid service or human review. The experiment does not qualify a default or estimate end-to-end agent speed. Use `--group-launcher` only if its recovery and trust conditions in [the runner guide](../../docs/RUNNER.md) are acceptable.
