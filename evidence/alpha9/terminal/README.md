# Terminal and recovery

Linux x86-64 · kernel 6.18.64 · Intel Xeon Platinum 8573C · CPU quota of four cores · 16 GiB memory limit. These tests share a cloud machine. Run-to-run scheduling affects the tails. The measurements cover local work with no live model. Each timed condition below includes 100 measured trials. See [startup and memory by entry point](prompt.md) for the separate paired startup experiment.

## Input under load

| Measurement | p50 | p95 | Records |
| --- | ---: | ---: | --- |
| Idle editor echo | 0.134 ms | 1.719 ms | [Terminal](chat.json) |
| Echo halfway through 500 MiB of stderr | 0.136 ms | 1.789 ms | [Independent floods](flood.jsonl) |
| Editor echo after the command | 0.120 ms | 2.274 ms | [Independent floods](flood.jsonl) |
| Flood command | 2.869 s | 4.713 s | [Independent floods](flood.jsonl) |
| Interrupt to process exit with a blocked client | 20.244 ms | 26.209 ms | [Paired cancellation](interrupt.md) |

The terminal line discipline produces the middle-of-stream echo. The editor handles the post-command keystroke. Neither timing measures display paint. The largest controller PSS sample was 4,872 KiB. Sampling can miss short spikes. External processes, producer memory and the terminal emulator are outside that value.

The [paused terminal](flow.jsonl), [required-stream overflow](streams.json) and [lost output](client-output.jsonl) trials check how failures are handled. A stream that ends without its final event remains unknown even when the local journal contains a cancellation.

## Memory after repeated reads

The [burst test](churn.jsonl) sent three reads per round for 100 rounds to one controller and then to ten. With one controller, peak prompt PSS was 3,128 KiB and final growth was 224 KiB. With ten, aggregate prompt PSS reached 5,442 KiB and the largest individual final increase was 109 KiB. The shared executable pages contribute fractional shares when several controllers map them. These short runs cannot establish long-term stability.

## History

| Operation | p50 | p95 | Records |
| --- | ---: | ---: | --- |
| First prompt with a valid checkpoint, 5,000 turns | 3.438 ms | 5.055 ms | [Session](session.json) |
| Checkpoint command through exit | 4.964 ms | 7.521 ms | [Session](session.json) |
| Full replay through exit | 911.717 ms | 1,475.605 ms | [Session](session.json) |
| First 10 of 10,000 sessions through exit, alpha.8 | 52.024 ms | 87.689 ms | [Paired window](window.json) |
| First 10 of 10,000 sessions through exit, alpha.9 | 53.291 ms | 76.899 ms | [Paired window](window.json) |

Constructing the 5,000-turn fixture took 140.642 s. Constructing the 10,000-session fixture took 225.662 s with three workers. The timed commands exclude setup. The first-page study measures listing historical records and receiving all output through process exit. It excludes fresh validation of the displayed work. The two versions used the same store after a warm-up pair. Alpha.9 finished first in 49 of 100 pairs. Its p95 missed the 50 ms target.

Run `python3 -EsB scripts/audit_tty9.py` at the repository root to check these records offline. The [release audit](../RESULTS.md) also checks the startup and interruption studies.
