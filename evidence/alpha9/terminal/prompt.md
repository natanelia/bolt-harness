# Linux terminal comparison

Timing and controller-memory cells show p50 / p95 across 100 pairs. The final table shows medians. Δ is alpha.9 minus alpha.8 within each pair.
Each condition excluded one warm-up and rotated 8 copies per build.

| Elapsed time in ms | Alpha.8 | Alpha.9 | Δ ms |
| --- | ---: | ---: | ---: |
| `bh` prompt | 0.619 / 2.169 | 0.589 / 2.492 | -0.042 / 1.367 |
| `bh` through preview | 2.379 / 5.446 | 2.231 / 5.533 | -0.064 / 2.290 |
| `bh chat` prompt | 0.660 / 2.949 | 0.595 / 2.079 | -0.014 / 1.277 |
| `bh chat` through preview | 2.062 / 4.460 | 2.337 / 5.634 | 0.257 / 2.841 |
| `bh tui` prompt | 0.707 / 2.496 | 0.689 / 2.770 | -0.009 / 1.820 |
| `bh tui` through preview | 2.110 / 5.125 | 2.185 / 4.315 | -0.010 / 2.621 |

| Controller memory in KiB | PSS alpha.8 | PSS alpha.9 | Δ PSS | RSS alpha.8 | RSS alpha.9 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `bh` prompt | 1,000 / 1,004 | 1,072 / 1,076 | 72 / 80 | 1,004 / 1,008 | 1,076 / 1,080 |
| `bh` preview | 1,876 / 1,880 | 2,076 / 2,080 | 200 / 268 | 1,884 / 1,888 | 2,084 / 2,088 |
| `bh chat` prompt | 1,000 / 1,004 | 1,072 / 1,076 | 72 / 76 | 1,004 / 1,008 | 1,076 / 1,080 |
| `bh chat` preview | 1,876 / 1,880 | 2,076 / 2,080 | 200 / 264 | 1,884 / 1,888 | 2,084 / 2,088 |
| `bh tui` prompt | 1,000 / 1,004 | 1,072 / 1,076 | 72 / 76 | 1,004 / 1,008 | 1,076 / 1,080 |
| `bh tui` preview | 1,876 / 1,880 | 2,076 / 2,080 | 200 / 264 | 1,884 / 1,888 | 2,084 / 2,088 |
| Plain prompt | 2,284 / 2,288 | 2,296 / 2,300 | 12 / 20 | 2,288 / 2,292 | 2,300 / 2,304 |
| Plain preview | 2,696 / 2,760 | 2,772 / 2,900 | 76 / 204 | 2,704 / 2,768 | 2,780 / 2,908 |
| Before citation | 4,328 / 4,392 | 4,340 / 4,468 | 12 / 136 | 4,336 / 4,400 | 4,348 / 4,476 |
| After citation | 4,780 / 4,844 | 4,856 / 4,984 | 76 / 204 | 4,788 / 4,852 | 4,864 / 4,992 |

| Median PSS in KiB | File alpha.8 | File alpha.9 | Anonymous alpha.8 | Anonymous alpha.9 |
| --- | ---: | ---: | ---: | ---: |
| `bh` prompt | 940 | 1,016 | 60 | 56 |
| `bh` preview | 1,772 | 1,976 | 104 | 100 |

Editor prompt and memory use the run with a prompt sample. Time through preview comes from a separate uninterrupted launch, read grant and live file view. Timings end at the PTY.

The plain prompt already has a read grant. The citation uses a separate process. PSS apportions shared pages. RSS counts every resident page mapped into the process. These snapshots exclude the driver, kernel buffers, guest and inference.

Blocked output and cancellation have their own measurements.
