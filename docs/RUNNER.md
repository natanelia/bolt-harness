# Offline Linux runner

## Requirements

Use an x86-64 Linux machine with a local rootless Docker engine, seccomp, a working Unix socket and sufficient free memory. The trusted child startup path uses Linux `close_range` with `CLOSE_RANGE_CLOEXEC` to prevent unrelated open descriptors from reaching Docker. A host or outer sandbox that blocks this operation cannot use the execution profile. The preview uses QEMU software emulation. KVM access is unnecessary. The profile was exercised on Linux x86-64. WSL2, Linux ARM64, Windows and macOS can use the source reader and portable inspection commands. They do not gain local execution rights from a successful cross-build.

The controller searches `/usr/local/bin/docker` and `/usr/bin/docker`. It checks the conventional local socket at `/var/run/docker.sock` and then the user-owned rootless socket under `/run/user/UID`. It pins the selected socket identity within the task. The daemon must identify as rootless Linux x86-64 with seccomp. A different Docker context, remote daemon, TCP endpoint or repository configuration cannot supply a runtime.

## Load the preview image

Keep the optional `bolt-guest-linux-amd64-4b06583614ff.tar.gz` and `GUEST-SHA256SUMS` in one directory. Verify the fingerprint independently before trusting a download. Load it only into the intended local rootless engine. This example uses the conventional socket and falls back to the standard rootless location if absent.

```sh
sha256sum -c GUEST-SHA256SUMS
socket=/var/run/docker.sock
if [ ! -S "$socket" ]; then socket="/run/user/$(id -u)/docker.sock"; fi
docker --host="unix://$socket" image load --input bolt-guest-linux-amd64-4b06583614ff.tar.gz
bh doctor
bh doctor --live
```

| Item | Expected identity |
|---|---|
| Compressed archive SHA-256 | `5118773b5d250481a7c8c2d9b9c227800ea055b85fa216f812bbb3f786cf271a` |
| Docker configuration and image ID | `sha256:4b06583614ff0d7874c89f3b8d01cec9bf01d8eb1341153ebf0e12562601ce75` |
| Runtime profile | `linux-amd64/qemu-tcg/2` |
| Container user | `65534:65534` |
| Source of expected values | Rust controller outside the guest |

A normal `doctor` reports local readiness only. `doctor --live` runs a full synthetic task with two new guests. Use `--language javascript` or `--language typescript` for the Node driver. No provider credentials or live endpoint are involved.

## Rebuild locally

From a reviewed source checkout with Rust 1.91 or newer, run the following on the intended host.

```sh
sh scripts/build-linux.sh
./target/release/bh doctor --live
```

This step requires access to the Rust and Alpine package repositories. The build script verifies the local daemon profile, builds from the selected Dockerfile, reads the full image ID and embeds it at compile time using `BOLT_TRUSTED_GUEST`. It preserves any session-specific build CA as a BuildKit secret only. Use the resulting executable with that exact image. A subsequent ordinary `cargo build` without the variable restores the packaged identity. Rebuilds can differ in their creation metadata, package closure and image identity. Local trust in a rebuilt image must come from reviewing the entire build and rerunning its tests.

The optional `--experimental-bytecode` build argument precompiles the trusted Python driver's standard-library imports. It never caches candidate code. The default build keeps the control variant. The experiment has a separate image ID and requires its own receipt and validation.

## Execution boundary

The outer carrier starts a trusted emulator under a numeric non-root user. It has a read-only root, no network, no host filesystem mounts, no shared IPC, no Linux capabilities, no new privileges, no Docker logging and a 64 MiB private tmpfs. The host controller invokes fixed CLI arguments with a cleared environment and credential-free Docker configuration. It never dispatches an input string to a host shell.

| Domain | Enforced limits |
|---|---|
| Emulator | 1 virtual CPU, 512 MiB virtual address space, 32 MiB translation buffer, 45 CPU seconds, 50-second watchdog |
| VM | 256 MiB guest RAM, no network adapter, no shared disk, no monitor, new initramfs for every run |
| Guest worker | UID and GID 65534, empty supplementary groups, no new privileges, 64 descriptors, 16 processes per user, 14 CPU seconds, 30-second supervisor timeout |
| Storage | 4 MiB non-executable guest tmpfs, 128 KiB per-file hard limit, core dumps disabled |
| Evidence | 16 KiB typed input payload, 65,536 bytes of results, exact framing, required worker exit, full ordered inventory |

The worker receives `graph.py`, `graph.js` or `graph.ts` as sealed text plus case inputs, all inside a single constant-name JSON entry. The guest's PID 1 owns the serial console. It drains the worker, rejects stray descendants, bounds the result, emits measurements and powers down. The controller independently drains both Docker pipes, accounts for original bytes, checks guest framing and compares the typed outputs. Truncated streams cannot pass.

The profile does not establish an aggregate cgroup for the whole desktop. Host memory admission uses available physical memory and any visible cgroup headroom. Reports keep controller PSS samples, controller high-water estimates, emulator RSS and nested worker RSS separate. Docker daemon, other services and pressure counters may be unavailable. A hard whole-workload ceiling remains a release gate.

## Interruption and recovery

Ctrl+C seals new dispatch. Bolt checks the exact per-effect container label and the ID acknowledged by the local engine. It terminates a remaining matching instance and queries the engine again. If termination cannot be established, the result is unresolved. The controller never turns a lost acknowledgment into a successful task or an automatic retry.

A crash can leave a journal without a final delivery decision. A complete prepared receipt alone is insufficient. Keep the journal and use `bh review TASK_ID` to diagnose the pending effect. A local operator can inspect the exact label with `docker container ls --all --filter label=org.bolt.effect=EFFECT_ID` on the same pinned engine. Never remove an unrelated container. Automated reconciliation after a crash is outside this preview.

The optional [fault lab](../scripts/fault_lab.py) deliberately fills a 4 KiB tmpfs in a locked-down container with no host mounts. It also sends interrupts and kills one disposable test controller. It inspects only the selected test carrier, checks an outstanding effect remains unresolved after restart and waits for the independent guest watchdog and automatic carrier removal. It does not restart the failed task.

## Components and distribution

The image uses a digest-pinned Alpine 3.22 base, Linux virt 6.12.123-r0, QEMU 10.0.0-r1, CPython 3.12.16-r0 and Node.js 22.24.0-r0. `guest/Dockerfile` and `guest/pack.sh` identify the direct package versions and build steps. Alpine verifies its signed package indexes. The archive is a private development artifact. Linux, QEMU, the runtimes and the distribution packages retain their upstream licenses. Consult the matching [Alpine packaging tree](https://gitlab.alpinelinux.org/alpine/aports/-/tree/3.22-stable), [Linux sources](https://www.kernel.org/), [QEMU sources](https://www.qemu.org/download/), [Python sources](https://www.python.org/downloads/source/) and [Node.js sources](https://nodejs.org/dist/) for the corresponding upstream software. Complete a license and corresponding-source review before third-party redistribution.
