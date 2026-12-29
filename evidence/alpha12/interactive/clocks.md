# Time to type, read and resume

Linux x86-64, one CPU (1), release builds with a warm filesystem. Each entry is the median and p95 in milliseconds. Each launch form has 100 measured pairs per clock. The clocks use separate trials. A compiler was active on other CPUs. The terminal is a local PTY, and no prompts went to a model.

| Launch | First editable prompt, alpha.11 | First editable prompt, alpha.12 | First local result, alpha.11 | First local result, alpha.12 |
| --- | ---: | ---: | ---: | ---: |
| `bh` | 0.773 / 1.327 | 0.757 / 1.436 | 1.197 / 2.360 | 1.162 / 2.694 |
| `bh chat` | 0.783 / 1.749 | 0.796 / 1.497 | 1.228 / 2.153 | 1.172 / 1.907 |
| `bh tui` | 0.768 / 2.151 | 0.785 / 1.513 | 1.142 / 2.037 | 1.167 / 2.027 |

The default launch meets the 10 ms p95 prompt target here. Its slowest prompt took 23.47 ms. Both default launch p95 values increased, even though their medians improved. These paired observations do not support a general speed claim.

[First prompt](welcome.jsonl) · [First local read](continuous.jsonl) · [Driver](../../../scripts/bench_welcome12.py)

## History

| Operation | Alpha.12 p50 / p95 ms |
| --- | ---: |
| First page of 10,000 sessions | 31.336 / 44.441 |
| Resume a 5,000-turn chat at the prompt | 3.035 / 5.438 |
| Query session state | 4.347 / 6.199 |
| Audit every journal | 518.171 / 652.986 |

There were 100 measured trials per operation. A valid checkpoint permits a fast resume. Checking every journal is a separate workload. The first page and prompt meet the reference targets on this machine.

[Recovery observations](recovery.json) · [Recovery driver](../../../scripts/bench_recovery12.py)

Recheck locally from the source root with `python3 -EsB scripts/bench_recovery12.py --audit evidence/alpha12/interactive/recovery.json`. Run `python3 -EsB -m unittest discover -s scripts -p 'test_*12.py'` to exercise the replay controls.
