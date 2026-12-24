# Timing and memory evidence

`bh explain TASK_ID --json` emits one progress record per obligation and operation. The terminal receipt contains the longest single operation and a separate critical path. The two identify different opportunities for reducing latency.

## Timing

- Operation identity is the pair of task ID and sequence number. Parent IDs are one-based sequence numbers in the same task. Bolt captures dependencies at the start of an operation. The next synchronization point depends on all completed branches.
- All host timings are monotonic microseconds. A decision gap starts when the last parent finished. Uninstrumented time is unknown. A session interval includes the client's own compute, transport and idle time. It cannot identify human review time. Review durations are reported separately by the reviewer.
- Each operation contributes its own elapsed time plus the largest dependent cost among its parents. Two parallel ten-second operations can contribute ten seconds to that path. The measured elapsed time remains the wall-clock result. The difference includes uninstrumented gaps, setup and durability barriers. Tool durations alone cannot establish an end-to-end improvement.
- First-byte measurements are subsets of request durations. A model request includes inference, client processing and transport. Billing can remain unknown. QEMU and its driver execute inside the guest interval. Do not add their times to it or subtract timestamps from different clocks.
- A failed grade remains in the trace after a successful repair. First eligibility measures the first fully passing private revision. Qualification and time to human acceptance need independent review.

### Request timing

In `bh explain`, `response_clock` identifies where a response was observed. Each duration starts at the corresponding request, CLI launch or guest attachment. A missing clock means the timing is unavailable or from an older controller with a different epoch. Bolt excludes it from aggregates.

- `http_body` records when the HTTP reader first returns nonempty bytes. `headers_us` separately records receipt of the response headers. For direct ChatGPT, `first_text_us` records the first nonempty decoded text event. A heartbeat can arrive earlier. Bolt waits for complete, checked output before accepting any action.
- `local_frame` records the first byte of a local peer's reply length, before content authentication. `cli_stdout` and `guest_stdout` refer to the first observed stdout bytes. An attached session only reports a whole-message wait.
- `critical_path.included_in_model` contains separate sums and sample counts. All these phases overlap. Missing values are unknown. These counters measure when Bolt observes data. Provider computation and visible terminal rendering need separate observations.

## Memory

At task start and finish, the controller records a platform sample. Missing counters are JSON null. Peak counters have different time windows and memory domains.

| Counter | Meaning |
| --- | --- |
| `controller_pss_peak_sample_kib` | Highest sampled proportional set size of this Linux process. Sampling can miss short peaks. |
| `controller_vmhwm_estimate_kib` | Linux process high-water estimate. A reused terminal may already have a higher peak from a previous task. |
| `host_start.cgroup_v2` and `host_finish.cgroup_v2` | Current and lifetime peak, limit, high threshold, swap, pressure stall totals and OOM counters where available. May include other work or omit guest services. |
| `macos_footprint_bytes` and `macos_peak_footprint_bytes` | Process physical footprint and lifetime peak from Darwin resource usage. Host pressure level is a separate system signal. |
| `windows_working_set_bytes` and `windows_peak_working_set_bytes` | Working set and lifetime peak for the controller. |
| `qemu_peak_rss_kib` and `guest_worker_peak_rss_kib` | Separate maxima reported by the launcher and guest. Worker pages also contribute to QEMU. |

On Linux, admission checks available memory and the tighter remaining high or hard limit on the visible cgroup ancestry. On macOS, free and inactive pages are an estimate. Critical system pressure blocks new work. On Windows, available physical memory comes from GlobalMemoryStatusEx. The local model budget includes its declared reservation, controller and margin, plus the guest requirement when selected. These are admission checks. Dedicated whole-workload enforcement remains unverified, and the receipt exposes `aggregate_enforced` accordingly. The VM retains separate hard limits.

## Guest timing

On Linux each guest span includes host times for bounded input packing, Docker container creation, attached execution and verified cleanup when reached. The critical path shows their totals under `guest_host_intervals`. Attached execution includes emulator startup and runtime, guest work and some daemon overhead. QEMU and the driver report their own durations inside this interval. Adding them to host time would double-count the work. The observed CLI wall time also includes process startup and final output.

Use `python3 scripts/check_groups.py PATH_TO_BH --language python --variant correct --out FILE` for a focused offline measurement on a configured guest host. With no filters the test exercises both correct and wrong fixes in both runtimes. The result includes the raw guest spans, external wall time, a review-command interval and drift checks. Human review and inference are absent.
