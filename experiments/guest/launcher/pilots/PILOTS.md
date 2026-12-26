# Two-pair guest pilots · 26 December 2026

Linux x86-64, Bolt alpha.8. All three pilots used ordinary then retained launchers in the first pair and the reverse order in the second. Every check started a fresh guest. Ratios compare each retained arm to its paired control. Guest CPU, overlapping QEMU elapsed time and the parent clock are separate measurements.

| Case | Primary wall, ordinary (s) | Primary wall, retained (s) | Paired median ratio | Guest starts | Largest median wall component |
| --- | ---: | ---: | ---: | ---: | --- |
| [lanes](lanes.json) | 15.328 | 10.314 | 0.6990 | 12 | fix attachment |
| [checkout](checkout.json) | 22.324 | 20.929 | 0.9388 | 16 | check attachment |
| [cpython](cpython.json) | 14.566 | 13.602 | 0.9317 | 12 | fix attachment |

| Case / pair | Ordinary (s) | Retained (s) | Ratio | Initial create in fix (s), ordinary / retained | Repeated creates in ordinary fix (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| lanes / 1 | 18.127 | 10.073 | 0.5557 | 5.915 / 0.891 | 2.090 |
| lanes / 2 | 12.529 | 10.554 | 0.8424 | 1.208 / 1.320 | 2.261 |
| checkout / 1 | 22.872 | 20.209 | 0.8836 | 2.608 / 0.876 | 0.992 |
| checkout / 2 | 21.777 | 21.649 | 0.9941 | 1.163 / 1.548 | 1.462 |
| cpython / 1 | 14.199 | 12.006 | 0.8455 | 1.381 / 1.084 | 1.809 |
| cpython / 2 | 14.933 | 15.199 | 1.0179 | 1.013 / 2.134 | 3.252 |

Checkout includes scripted review, export and an independent recheck using the default launcher in both arms. Its fix alone had paired ratios of 0.7460 and 1.0083. The other pilots end at parent-observed process exit. Their required clear-all or line-collapse counterexamples count toward the wall time. All 12 arms completed and matched their pinned outputs, covering 40 VM starts. No external inference or human review occurred.

The first ordinary lanes run spent 5.915 s creating its initial container. Its paired retained run spent 0.891 s. Both arms had to create this first container. The 5.024 s gap exceeds the 2.090 s spent on the two creates the retained arm avoided. Keep both observations and separate the effect of order and run-to-run variation before considering promotion.

These pilots do not estimate performance on fresh projects. A longer trial should retain all attempts, record same-host pressure and split initial from repeated creation costs. See [replay notes](../README.md) for counters and missing measurements.
