# CPython regression replay on Bolt bb3495c

[Bolt's checker](../../../scripts/check_dedent.py) rejected an edit that could consume the separators between blank lines and accepted a correction on the same private branch. A separate `bh check` accepted both the small alternative and the larger published CPython change. Their revisions differ. Their complete observation digests match across these 16 examples.

```text
Input          "a\r\n\r\n\r\n"
Before         "a\r\n\r\n\r\n"
Wrong edit     "a\r\n"
After          "a\r\n\n\n"
Preservation   "\tkey\n  value" stays unchanged
```

| Operation | Result | Guest launches | Process wall time |
| --- | --- | ---: | ---: |
| [Scripted repair and explanation](repair.jsonl) | 10/16 after the first edit, 16/16 after the correction | 3 | 24.98 s |
| [Check the external Codex alternative](codex.jsonl) | 16/16 | 2 | 15.06 s |
| [Check the newline-consuming edit](collapse.jsonl) | 10/16, rejected | 2 | 12.65 s |
| [Bind the wrong edit to the corrected revision](stale.jsonl) | Stale, no candidate accepted | 0 | 0.02 s |
| [Check the merged upstream implementation](upstream.jsonl) | 16/16 | 2 | 15.37 s |

The [repair trace](repair.trace.jsonl) records 24.960 s to the first eligible patch and 24.967 s to controller delivery. The longest single span was the baseline at 9.166 s. Together the three guest stages occupied 24.923 s, including 11.190 s of outer container creation, 13.148 s attached to the guest worker and 0.256 s for cleanup. These are nested timings. The sampled controller peak was 4,396 KiB PSS, QEMU reported 176,304 KiB peak RSS and the worker inside the guest reported 9,796 KiB. These measure different memory domains and must be kept separate.

One run per path on a shared Linux x86-64 host, using the musl checkpoint build and rootless Docker. The script used an attached client with prewritten decisions, launched no provider requests and measured no model latency or subscription cost. The [review rendering](review.jsonl) and [inert export](export.jsonl) are mechanical checks. Their durations in [the report](report.json) exclude human review. The upstream maintainers accepted the upstream revision. No human acceptance is recorded for the alternative. Evidence is limited to these public examples. [Provenance, scope and instructions](../../../tests/fixtures/cpython/README.md) explain the limits.
