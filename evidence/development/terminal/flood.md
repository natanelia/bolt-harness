# Input during 100 independent 500 MiB floods

The [first test](../../alpha7/terminal/README.md) sent 100 keys during one command. This follow-up starts **100 separate terminals**, one command and one midstream keystroke each, after a single excluded warm-up. The Linux x86-64 alpha.7 executable handled all 100 synthetic tasks. Each task produced a fresh effect ID. Each private receipt recorded the complete byte counts and which diagnostic regions had been lost or withheld.

| Interval in ms | p50 | p95 | Maximum |
| --- | ---: | ---: | ---: |
| Launch to prompt | 2.738 | 5.859 | 12.479 |
| Canonical PTY echo during the flood | 0.178 | 1.665 | 3.698 |
| Editor echo after the prompt returned | 0.090 | 1.569 | 3.185 |
| Command through the next prompt | 2,256 | 2,954 | 3,692 |
| Whole trial including setup and receipt checks | 2,274 | 2,968 | 3,719 |

The foreground task owns the terminal during the flood. The operating system echoes the first key. The [driver](../../../scripts/repeated_flood.py) verifies canonical mode and echo, waits for the producer to cross 250 MiB and confirms the measurement finished before 500 MiB. It clears this pending input and verifies the answer. At the next prompt it confirms that kernel echo is off and times a key handled by the editor. Both timings end at the PTY bytes. Neither establishes terminal emulator paint time or editor redraw latency while a task runs.

At the midstream probes, controller PSS had a median of 5,268 KiB and a maximum of 5,288 KiB. The highest controller sample in each measured receipt was 5,772 KiB. These observations exclude the synthetic producer, page cache and kernel buffers. Peaks between samples are unknown. This test uses an explicitly selected local adapter fixture. It needs no installed Codex CLI, model, login, external service or project execution.

[Raw measurements](flood-100.jsonl) · Linux x86-64 · Intel Xeon Platinum 8573C · shared four-CPU quota · 16 GiB cgroup · 26 December 2026. The cgroup samples include unrelated work. All launches share this host and warm executable cache.

## Reproduce

Check the recorded results without running a command through Bolt.

```sh
python3 -ISB scripts/repeated_flood.py --audit evidence/development/terminal/flood-100.jsonl
```

For a fresh run, set `BH` to the absolute path of the Linux executable. The smoke option runs two 16 MiB trials with one separate warm-up. The full study streams about 49 GiB across pipes including its warm-up. It retains only counters and bounded diagnostic metadata in the report.

```sh
python3 -ISB scripts/repeated_flood.py --binary "$BH" --smoke --out smoke.jsonl
python3 -ISB scripts/repeated_flood.py --binary "$BH" --out full.jsonl
python3 -ISB scripts/repeated_flood.py --binary "$BH" --audit full.jsonl
```
