# Where the extra 708 KiB came from

The [100 paired launches](../../../evidence/alpha10/interactive/README.md) measured median proportional set size at the first prompt of 1,072 KiB for alpha.9 and 1,780 KiB for alpha.10. **684 KiB of the increase came from executable pages.** Other file-backed memory rose by 12 KiB and anonymous memory by 12 KiB.

A [separate probe](observed.json) observed four launch pairs per form (`bh`, `bh chat`, `bh tui`) after warm-up, with two executable copies per build. Each first prompt gave the same executable breakdown across all twelve samples per build. The probe uses its own child processes and records no source, virtual addresses or physical frame numbers. Its extra observation work disqualifies these launches from timing comparisons.

| Pages attributed to | Alpha.9 KiB | Alpha.10 KiB | Change KiB |
| --- | ---: | ---: | ---: |
| Inspection helpers | 52 | 408 | +356 |
| Unclassified executable code (`.text`) | 138 | 338 | +200 |
| Task and store helpers | 32 | 152 | +120 |
| Terminal | 176 | 220 | +44 |
| Argument parsing | 40 | 4 | −36 |
| Boundaries between sections | 12 | 12 | 0 |
| Network, provider, tool and decoder sections | 0 | 0 | 0 |
| **Total executable** | **450** | **1,134** | **+684** |

The section names refer to the [linker layout](../../../src/provider/pages.ld). They identify where the resident pages sit in the file. A page can become resident because Linux brought in neighbors of a requested page. For example 16 adjacent 4 KiB pages occupy 64 KiB. These figures cannot tell which functions ran, how much time they took or whether a network connection happened. The separate preview stage touched 64 KiB of the network section in both builds on an offline fixture.

## Reproduce

From the repository root, run the offline replay and the accounting tests with Python 3.11 or newer.

```sh
python3 -ISB experiments/terminal/preview-pages/observe.py --audit experiments/terminal/preview-pages/observed.json
python3 -ESB -m unittest discover -s experiments/terminal/preview-pages
```

To take new observations, use a Linux x86-64 machine with 4 KiB pages allowing the parent process to read the present bits of its children. Set `OLD` and `BH` to the two matching, trusted Linux release executables. The probe verifies their SHA-256 digests before creating private executable copies. Run in a new working area with an executable temporary filesystem. CPU 4 was used here.

```sh
taskset -c 4 python3 -ISB experiments/terminal/preview-pages/observe.py \
  --control "$OLD" --trial "$BH" --out /tmp/bolt-sections.json
```

The probe samples the executable mapping immediately before and after the normal memory snapshot. The page set must match, and its size must reconcile with executable PSS. Both binaries map their last executable page a second time for data. It contributes 2 KiB to the executable mapping. An overlap between two sections is counted once as a boundary. The offline replay rechecks the arithmetic, workload and build identities. It relies on the recorded section tables and the local capture for their origin.
