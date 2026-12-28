# Supervising the local worker on Linux

The released `bh-local` 0.2.0 hands its listener to Python with `exec`. An interpreter that exits before entering Python cleanup can leave the private socket and profile behind. This [standalone patch](supervision.patch) keeps the existing Rust listener responsible for their lifetime. It applies to `9d781369c048d8db8cb8c868243643f84579fc0c`. The shipped launcher, controller and saved profile format remain unchanged in this checkout.

## What the prototype does

- **Before the first request** the one idle listener waits for the original controller or a connection. It checks the private launch socket's PID and UID and compares the current directory's device and inode with the launcher's pin before claiming any endpoint. It pins both files after creation. The controller still inherits the launcher's PID at exec. A bounded private launch frame and an abort byte let a failed controller exec ask the listener to clean up before it is reaped.
- **On the first connection from that PID and UID** the listener checks both Python files against the build and starts one child. The private frame carries separate controller and supervisor identities. The child checks its parent, verifies the controller's inherited pidfd using Linux fdinfo and checks the actual controller's peer credentials on every connection. The existing authenticated exchange, model descriptor and lazy loading stay in place. The supervisor drops its model, listener, connection and job, then blocks on two process descriptors.
- **On terminal exit** the worker can exit normally. After a 300 ms grace period, the supervisor requests SIGKILL for a stuck worker. It waits for the child and attempts cleanup even when startup, monitoring or the child fails. Unexpected worker death ends that peer without a retry or a second model route. The UI can stay open.
- **On cleanup** Rust compares the original filesystem identity, type, owner, link count, size and timestamps before unlinking each name in its pinned working directory. It uses an empty-directory removal only if the absolute path still names that directory. A mismatch leaves the affected entry alone. There is no sweep of temporary folders. Direct Python startup keeps its original cleanup path.

## Linux terminal checks

[The driver](terminal.py) runs the released `bh` in a fresh 90×24 pseudo-terminal with a synthetic `label.ts`, disposable home, no provider credentials and the local scripted fixture. A successful turn must include the expected answer and `label.ts:1`. No model, inference, guest or external network is used. The driver becomes a child subreaper, records the specific pidfds, bounds waits, checks process exits and requires no live or unreaped descendants after each completed case.

| Exercise | Observation |
| --- | --- |
| Idle exit and SIGKILL, permission changes, two turns, active terminal SIGKILL | Python stayed deferred through Sandboxed and Read only. Both turns used one child. The wrong client received EOF before and after activation. |
| Missing interpreter, changed bridge, early exit 0 or 1, worker SIGKILL | The prototype removed its endpoint while the terminal remained open. Failed activation blocked the request. The released early-exit control left both files. |
| SIGSTOP on the worker followed by SIGKILL on the terminal | The supervisor forced termination and reaped the worker. |
| Modified and replaced profiles, redirected socket, extra file, renamed directory | Foreign entries survived. Unchanged owned files were removed, including in the original moved directory. |
| SIGKILL on the supervisor itself | Responsive Python detected parent loss and exited. **Both private entries remained.** The driver removed only its matching fixture entries for this and the released negative control. |
| Direct Python launch | Two turns and abrupt terminal exit still worked. |
| Separate listener protocol tests | Non-socket input, short or oversized frames, a different owner PID and a mismatched directory left the unclaimed directory intact. A simulated failed-controller-exec abort after binding removed the owned endpoint and directory. |

## Local cost

The [recording](fixture.json) contains 100 warm paired trials on a shared Linux 6.18.64 x86-64 host, Intel Xeon Platinum 8573C, CPU 4, Python 3.12.14 and Rust 1.100.1 for the release-profile musl candidate. Each launch had a new home and terminal. The functional runs warmed both launchers. A fixed shuffle put each first 50 times. The cgroup allowed four CPUs and 16 GiB. The one-minute load average went from 3.92 to 3.42. Pressure stall counters were unavailable.

| Measure | Released p50 / p95 | Supervised p50 / p95 | Median paired change |
| --- | ---: | ---: | ---: |
| Launch to prompt, ms | 3.158 / 5.907 | 2.902 / 9.020 | −0.066 |
| First fixture answer, ms | 72.107 / 222.590 | 75.734 / 281.051 | +3.575 |
| Second fixture answer, ms | 11.750 / 21.222 | 12.127 / 35.758 | +0.579 |
| Clean exit and reap, ms | 9.190 / 21.508 | 9.528 / 28.065 | +0.319 |
| Idle process tree PSS, KiB | 5,152 / 5,156 | 5,152 / 5,160 | 0 |
| Active process tree PSS, KiB | 18,806 / 18,814 | 19,593 / 19,604 | +786 |

The parent alone used **712 KiB median PSS** and eight descriptors including standard I/O and the directory handle. Its Linux scheduler runtime counter showed no increase over any second answer. The binary grew by 8,192 bytes to 693,080. The stopped-worker shutdown took 301.650 ms. Every observed latency p95 rose in this run. Recheck tail latency before promotion. Shared-host variance and the absence of inference preclude a speed claim.

The prompt timer starts before launch. Answer timers cover submitting the question through the returned input prompt. Preparation, permission input and memory probes are separate. Clean exit includes the terminal driver's wait and collection of descendants. Each PSS measurement sums the live processes once at a stable prompt. Peak workload memory remains unmeasured. The paired change takes the median of per-pair differences. P95 uses nearest rank. Raw rows hold a first-arm flag (0 released, 1 supervised), then the released and supervised columns in fixed order.

## Reproduce

Use Linux x86-64 with pidfds, openat2, procfs, private Unix sockets and a PTY. You need Python 3.11 or later, Git with the frozen commit, a cached Rust musl toolchain and locked crates, and the matching extracted alpha.10 bundle. Set `RELEASE` to that bundle directory. The [materializer](materialize.py) writes a fresh directory outside the checkout, verifies the patch digest and applies it to the selected Git objects. Run from the repository root.

```sh
set -eu
here=experiments/local/supervision
work=$(mktemp -d)
export CARGO_TARGET_DIR="$work/target" CARGO_BUILD_JOBS=1 CARGO_INCREMENTAL=0
native=$(taskset -c 4 python3 -ISB "$here/materialize.py" "$work/candidate")
export CARGO_NET_OFFLINE=true
target=x86_64-unknown-linux-musl
taskset -c 4 cargo test --manifest-path "$native/Cargo.toml" --offline --locked --target "$target"
taskset -c 4 cargo clean --manifest-path "$native/Cargo.toml" --offline --target-dir "$CARGO_TARGET_DIR"
taskset -c 4 cargo build --manifest-path "$native/Cargo.toml" --offline --locked --release --target "$target"
cp "$CARGO_TARGET_DIR/$target/release/bh-local" "$work/candidate/bh-local"
taskset -c 4 python3 -ISB "$here/check.py" --run "$RELEASE" "$work/candidate" --record "$work/trial.json"
taskset -c 4 python3 -ISB "$here/check.py" --verify "$work/trial.json"
```

For a short run append `--pairs 2` to the measurement command. On another machine choose one available CPU. With no arguments [check.py](check.py) checks source hashes, the paired schedule and recorded statistics without building or starting a terminal. The calculation can be checked independently. Recording provenance still relies on the trial operator.

## Remaining boundaries

The listener and interpreter are trusted local programs with the same OS rights. The identity checks cannot make metadata comparison and unlink atomic against a malicious concurrent writer under that account. Failure to acquire an ownership pin, disk or directory errors, loss of the supervisor and interruption before the listener starts may leave residue. A pidfd controls one process. Uninterruptible kernel waits, hostile descendants and simultaneous loss of the supervisor and terminal are outside this experiment. The grace period bounds waiting before escalation. Time spent inside the kernel can exceed it.

Promotion would require updating the shipped process probes that assume the listener becomes Python, exercising real CPU bindings, updating the [lifecycle model](../launcher-model/README.md) and repeating platform and release validation. This result covers a single Linux fixture.
