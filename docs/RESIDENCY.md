# NymCode terminal memory and responsiveness

[Replay the recording](../evidence/development/residency/debug.jsonl) from 27 December 2026. The run used a **debug build** of NymCode 5.0.0-alpha.10 on a shared Linux x86-64 cloud machine. A fresh 90 × 24 color terminal showed NymCode’s usual composer, accepted a keystroke, redrew the prompt and restored the terminal on exit. The persistent session then checked repeated reads near the end of a synthetic 4 MiB Python file.

The finding to investigate is the **9,005 KiB median idle PSS** of this debug build. It crosses the [8 MiB threshold](PRD.md). Most of the process footprint came from the mapped executable. Repeat the measurement with a release binary before drawing a conclusion about shipping memory use.

## Measurements

Each row has 100 observations. Latency percentiles use nearest rank and monotonic wall time in the driver. The file and executable were warm. One launch and five reads warmed the respective paths and stay outside these percentiles.

| Operation | Median | p95 |
| --- | ---: | ---: |
| New process to complete editable prompt | 2.811 ms | 3.897 ms |
| First keystroke to redraw | 0.153 ms | 0.629 ms |
| Read the final 192 lines, verify freshness and return to the prompt | 146.445 ms | 238.082 ms |
| Keystroke to redraw after a completed read | 0.103 ms | 0.648 ms |
| Submit exit through process collection, fresh sessions | 0.986 ms | 1.483 ms |
| First prompt PSS | 9,005 KiB | 9,321 KiB |

The same controller stayed open for all 100 measured reads. Its **PSS grew 12 KiB**, with no growth in anonymous PSS, file descriptors or threads. Peak PSS at the measured prompts was 11,896 KiB. Linux attributed the 12 KiB difference to file-backed pages. PSS varies with sharing even when RSS is constant.

| Persistent controller | Before first input | After five warm-ups | After 100 more reads |
| --- | ---: | ---: | ---: |
| PSS, KiB | 9,068 | 11,884 | 11,896 |
| Anonymous PSS, KiB | 700 | 952 | 952 |
| File-backed PSS, KiB | 32 | 36 | 48 |
| Shared-memory PSS, KiB | 8,336 | 10,896 | 10,896 |
| Executable code mappings, KiB of PSS | 6,908 | 9,276 | 9,276 |
| Other executable mappings, KiB of PSS | 1,984 | 2,176 | 2,176 |
| RSS, KiB | 9,688 | 12,568 | 12,568 |
| Approximate RSS high-water mark, KiB | 9,688 | 12,568 | 12,568 |
| File descriptors | 3 | 4 | 4 |
| Threads | 1 | 3 | 3 |

Mapping categories and page types are two views of the same memory. Never add them together. The driver ran a single private executable copy on tmpfs, so Linux counted many executable pages as shared-memory PSS. Per-mapping PSS rounds down. The binary was 28,354,240 bytes on disk. Its SHA-256 was `b7607f8f9a45d98c70a34446a3f73c42f97dcd932c624d6eb612920a51b6b6ee`. The system used Linux 6.18.64 and Python 3.12.14.

## Reproduce

Use a trusted local executable below 90 MiB, ordinary Python 3.11 or newer on Linux, a writable executable temporary filesystem, accessible child process counters in `/proc` and kernel support for `pidfd_open`. From the repository root, set `NYMCODE` to the binary and `TMPDIR` to your chosen private scratch directory. Choose a new output path. Set the profile to match the binary. It is a label supplied by the operator.

```sh
python3 -EsB scripts/bench_terminal_residency.py run "$NYMCODE" \
  --profile release --cycles 100 --out "$TMPDIR/terminal-release.jsonl"
python3 -EsB scripts/bench_terminal_residency.py audit \
  "$TMPDIR/terminal-release.jsonl" --binary "$NYMCODE"
```

The audit reads the capture and optionally checks the executable digest. It does not launch NymCode. Replay the committed debug evidence and run the regression cases independently.

```sh
python3 -EsB scripts/bench_terminal_residency.py audit evidence/development/residency/debug.jsonl
(cd scripts && python3 -EsB -m unittest test_bench_terminal_residency)
```

The run emits a JSON summary and writes raw JSON Lines without overwriting an earlier file. The summary reports `drivers_match` against local driver files. An incomplete or changed recording fails the audit. A local checksum detects accidental changes and cannot prove who produced the recording.

- With 100–500 measured cycles the retention guard checks **every** 100-read window against a strict 2,048 KiB PSS growth ceiling. It also checks for any extra descriptor or thread at measured prompts relative to the warm baseline. A failed guard returns exit 1.
- A 1–99 cycle smoke test returns a null retention guard. Invalid data or a failed run returns a nonzero exit. Keep the raw recording when investigating a failure.
- Idle PSS above 8 MiB and prompt PSS above 32 MiB are separate investigation flags. Active peaks between prompts can be higher.

## What the probe checks

1. Start one normal, option-free NymCode process at a time with a private home and synthetic project, an empty executable search path and no inherited credentials. Wait through the composer’s final cursor movement. Time from immediately before process creation. Sample the controller, type one character, verify the echo and clear the draft with Ctrl+U.
2. After the launch trials, grant the persistent session local read access to the synthetic file. Request lines 65,345–65,536. Check all 12,288 source bytes at the end of the file, line and byte bounds, file size, omission count, displayed revision and live freshness marker. The median process `rchar` delta was 4,197,289 bytes. This counts logical reads including terminal traffic. Only the excerpt went to the terminal.
3. Measure the next keystroke separately. Inspect the child’s PSS, mappings, descriptors, thread count and approximate high-water mark outside the timed intervals. Reject a child process still present at a sampled prompt. There are no pacing sleeps.
4. After the measured reads, replace the last line with different bytes of the same length on the same inode. Require the new contents and changed revision. Confirm that NymCode left the private project as expected, created no history and exited cleanly. All 102 pseudo-terminals restored their settings. The driver checked its own descriptor count and removed its private copy and scratch directory.

These results describe one debug process at a time. The machine was shared and background load was uncontrolled. No model, guest, project code, real display or cold-cache workload ran. The timings end when the pseudo-terminal delivers the draw bytes. They do not measure physical screen refresh, input during a 500 MiB flood, a 48-hour soak or whole-machine memory. The [earlier paced studies](RUNTIME.md#sustained-reads-on-ten-terminals) exercised ten plain terminals with different builds and workloads.
