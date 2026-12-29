# Offline execution and recovery

**The guest runs your project’s code.** Python, JavaScript and TypeScript tests and function contracts run in isolated Linux VMs. NymCode itself runs in your terminal on the host. Chat, local reads, eligible edits and exact text checks can work without this guest.

Isolated project checks require native Linux x86-64. A missing requirement blocks execution. NymCode never moves a failed guest check to the host. If you explicitly choose [Full access](TERMINAL_GOALS.md), the agent can separately run unsandboxed commands on your machine with your OS privileges and network access. A host command cannot establish a verified guest result.

## Probe the installed guest

After [installing the separate guest](#install-the-separate-guest), run `./nymcode --bare doctor --live --probe-guest tests/fixtures/lanes` from the Linux x86-64 package root. You can supply the absolute path to the same directory from elsewhere. NymCode checks the working bytes of the Python source, acceptance cases and patch against its bundled fixture before starting isolation. A changed fixture, denied guest or unsupported host cannot produce a verified result. Keep original LF endings when moving these files between platforms.

The doctor sends the approved repair through the independent checker. It preserves both the six baseline observations and the six expected outcomes including the surviving connection, order, duplicates and unchanged input. The task consumes two guest launches and zero model decisions. Its deadline is the smaller of 120 seconds and the task ceiling. The receipt lives in the ordinary private task store and can be reviewed with `nymcode review ID`. A passing probe says nothing about an unrelated project, model or endpoint. Use `python3 scripts/check_probe.py PATH_TO_NYMCODE --out FILE` for an independent comparison of the probe and its durable review.

## Install the separate guest

Use a trusted Linux x86-64 host with a **local rootless Docker engine** and seccomp. The profile rejects WSL kernels reporting Microsoft in the OS release. The packaged controller looks for `/usr/local/bin/docker` or `/usr/bin/docker`. It checks `/var/run/docker.sock` first, then `/run/user/<uid>/docker.sock`. A world-writable socket is rejected. A selected system socket pointing to a rootful engine will fail the profile check. NymCode ignores remote Docker contexts and network endpoints. The runner needs Linux support for `close_range` with close-on-exec.

The controller reads the engine profile through one fixed `GET /v1.47/info` on that same local Unix socket. The daemon must support API v1.47. The peer UID must match the socket owner. NymCode uses no TCP, credentials, URL parameters, redirects, connection pool or alternate endpoint for this probe. It accepts one complete JSON response of at most 64 KiB including headers and framing. An unsupported, ambiguous or incomplete response blocks launch. The temporary buffer is wiped after extracting the profile. All image and container operations continue to use the trusted CLI. In [100 paired readiness commands](../evidence/development/engine/README.md), live median time fell from 195 to 64 ms on one Linux host. Offline readiness was roughly unchanged.

Start in the extracted [Linux x86-64 package](NATIVE_VALIDATION.md). Put the guest archive and a trusted `SHA256SUMS` in its parent directory. The guest is a Docker image backup. Keep the archive intact. Verify it before loading.

```sh
guest=Bolt-5.0.0-alpha.11-preview-linux-guest.tar.gz
(cd .. && grep -F "  $guest" SHA256SUMS && sha256sum "$guest")
```

**Stop unless there is exactly one entry for this filename and all 64 digest digits match.** Use the same local socket and Docker CLI that NymCode selects. Substitute `/var/run/docker.sock` if your rootless engine uses the system path.

```sh
socket="/run/user/$(id -u)/docker.sock"
docker --host="unix://$socket" info --format '{{json .SecurityOptions}}'
```

Check for `name=rootless` and `name=seccomp`. Then load the verified guest and check readiness.

```sh
docker --host="unix://$socket" image load -i "../$guest" &&
  ./nymcode --bare doctor --live
```

Compare the loaded image ID with `./nymcode --bare doctor --json`. This ID identifies the Docker image. The archive digest covers the downloaded bytes. NymCode pins the image at build time and checks it before every isolated task.

| Profile | Image for the supplied builds |
| --- | --- |
| `linux-amd64/qemu-checkpoint/1` · alpha.4 through alpha.11 previews | `sha256:76f580fd5647c763898ef52218a465a8bad1916a9db7d72a4ccaa8445c7c4e4f` |
| `linux-amd64/qemu-project/1` · default Cargo build and earlier release | `sha256:0784d784eed4a506814ca9a3a081fc02f7aa47eceb67f3de7c3d9f289f789da3` |

If your rootless engine already has the exact pinned image, you can skip the download and load steps. The original image remains usable with its matching build. Keep the original executable for reading its historical tasks. Each checker ID binds the source, policy, guest profile and image. Use a separate `--state` directory when comparing builds. `nymcode doctor --live` checks the engine, image metadata and NymCode’s own ChatGPT registration locally when the relevant permissions allow it. Use `--bare` to skip the account lookup. This readiness check starts no VM or inference. To execute the bundled witness, run the [guest probe](#probe-the-installed-guest). To check a project, use a specific patch and contract.

To build your own guest, see [Build and validation](BUILD.md). The [Dockerfile](../guest/Dockerfile) pins the base image and principal packages. A rebuild may have a different ID. The controller and guest must match. The controller never pulls an image at task time.

A live task pins the engine identity it observed with the rootless, Linux x86-64 and seccomp requirements during setup. The accepted seccomp options are the built-in profile, the default profile and the daemon's unqualified seccomp flag. Each check repeats that identity and profile observation before creation or restart and after that blocking operation, before sending source. It also checks that the original socket is still present. Cleanup requires the original engine and confirms absence by both label and full ID. If the engine changes while a launcher is outstanding, NymCode keeps the task unresolved. These checks assume a trusted local engine and operating system. They cannot authenticate a malicious administrator.

## Verify the installation

From the extracted package directory, run the included JavaScript patch against the supplied function examples. The named test file is included read-only so the selection matches the original task.

```sh
./nymcode --bare check --base examples/web --scope src --read tests/routes.test.mjs \
  --patch evidence/release/web-patch/change.patch \
  --contract examples/web/acceptance.json
```

The expected case `slash in data` changes from `/products/abc/def?sort=id` to `/products/abc%2Fdef?sort=id`. All five examples must match. To check the original three tests independently, expect one failing assertion on the base and three passes on the patch.

```sh
./nymcode --bare check --base examples/web --scope src --test tests/routes.test.mjs \
  --patch evidence/release/web-patch/change.patch
```

Both examples run offline without a model.

## Boundaries and costs

Each baseline and candidate gets a fresh offline QEMU process and private guest memory. The default profile boots Linux normally. The preview restores Linux from a pristine, read-only image. A local Docker container runs the emulator as an unprivileged user, with a read-only root, no host mounts, no network, no IPC namespace sharing, dropped capabilities and no new privileges. The controller passes an archive over stdin. It contains selected source bytes, any frozen suite adapter and the public call inputs. Function expectations stay with the controller. Project code cannot select the host command or control the verdict.

| Layer | Limits in this profile |
| --- | --- |
| Admission | 640 MiB reservation plus 128 MiB margin. Host headroom must be known. No speculative checks. |
| Carrier | No image pulls. 64 MiB temporary filesystem, 128 descriptors, zero core dump. The emulator supervisor bounds address space to 512 MiB, CPU time to 45 seconds and wall time to 50 seconds. |
| VM | One emulated CPU, 256 MiB RAM, no network interface. Clean in-memory boot or restore. The guest supervisor has a 30-second timer. |
| Project process | UID and GID 65534, clear environment, no new privileges, 4 MiB temporary filesystem, 16 processes, 64 descriptors, 128 KiB file limit, 14 CPU seconds. |
| Transport | 512 KiB input archive, 64 KiB framed guest response. The host drains stdout and stderr with bounded buffers. Missing or truncated evidence cannot verify a result. |

If a run ends with incomplete observations, the receipt names the first failed validation step. Check the launcher exit, bytes sent, lost ranges and available emulator timings with `nymcode explain TASK_ID`. A missing emulator report, empty guest stream, malformed frame and invalid response body have separate messages. The controller withholds raw guest diagnostics and parser excerpts. A failed step identifies where evidence stopped, which can leave the underlying cause unknown.

The profile uses CPU emulation for portability of the image. Guest boot and test startup can take tens of seconds. `nymcode explain TASK_ID` reports actual intervals. Controller memory samples, emulator peak RSS and in-guest counters describe different domains. They cannot simply be added together. The task's memory flag controls admission. It is not an aggregate operating-system memory limit for Codex, the Docker daemon and the whole host.

This alpha trusts the controller binary, engine, local operator, guest image, emulator and host kernel. It has not undergone a production security audit. A hostile module could influence the interpreter collecting its own test results. Review changes and prefer additional external checks for sensitive work.

## What the checkpoint contains

A network-disabled image build starts the pinned emulator with an empty `/src`. Linux PID 1 prepares its mounts and devices and waits. The builder uses QMP to save the machine before it receives any task bytes, forks a worker or starts an interpreter. The final container image includes two read-only states, one for each runtime. The build monitor and checkpoint writer are absent during dispatch.

At runtime the controller sends the same bounded archive. A fresh container passes it to QEMU through a private read-only `fw_cfg` entry with a new 64-byte random seed and the host epoch. Restored PID 1 reads the entry, revokes port access, sets the guest wall clock, reseeds Linux, validates the complete archive and creates only the expected new paths. The worker starts after those steps under the usual limits. Installation errors discard the VM. Nothing writes back to the checkpoint. A replayed result, writable guest or interpreter is never shared across checks.

The sealed kernel state, including its initial address layout and boot identity, is common to guests created from one image. Do not rely on a unique boot ID, process ID, independent kernel layout or a freshly booted system clock in this profile. The guest's boot-time counter includes time from the image build. Use the host's QEMU elapsed metric and controller spans for timing. No subtraction across guest and host clocks is valid. The profile needs a separate security review before production use.

## Lost acknowledgement

An unresolved task exits 6. NymCode records the effect ID and stops. Review with the original state directory. For a lost local guest reply, inspect the effect first. An inspection can complete the durable record of an earlier removal if the exact container is confirmed absent on the original engine.

```sh
nymcode reconcile TASK_ID
```

For a create request the runner must return a successful exit and one complete 64-character container ID. A nonzero response can carry a bounded hint about storage space or a timeout. Other messages distinguish local deadlines, cancellation, truncation, an invalid ID and a missing process status. NymCode keeps raw stderr and application paths out of these hints. No hint proves that the operation failed before reaching the engine. A missing acknowledgement still prevents execution, retry and verification.

If the matching container exists, has never started and has the expected owner, image, task label, name, state, read-only filesystem, isolation settings and zero mounts, NymCode reports its full ID. An inspection alone leaves the operation unresolved. To clean up that exact unused container, deliberately supply the full ID it showed.

```sh
nymcode reconcile TASK_ID --remove-unstarted FULL_CONTAINER_ID
nymcode reconcile TASK_ID
```

A group or task launcher with a completed, clean exit can remain after an interruption between two checks. For this case the preview reports both its full container ID and an observation digest. A subsequent start changes that digest, even if it reuses the same container ID. A stopped launcher needs both values.

```sh
nymcode reconcile TASK_ID --remove-stopped FULL_CONTAINER_ID --observed STATE_DIGEST
```

NymCode accepts only a pinned, same-runtime launcher with a stopped PID, clean exit, no OOM or automatic restart and the expected runtime, isolated storage, image, networking, timestamps, name and labels. A running, paused, restarting, dead, failed or ambiguous launcher requires separate investigation. A creation approval cannot remove a previously started launcher. This path never starts a container or reads its test output.

Before requesting a new physical guest, NymCode records a digest of the selected engine in the private launch intent. A task launcher stores it once in its lease. Logical starts and provider calls cannot authorize a physical removal. Replay rejects a change of engine between the baseline and candidate, including a mix of bound launches and older unbound launches. Only the effect ID is shown in recovery output. The digest is specific to the daemon and kept out of shared receipts.

Reconciliation acquires the private-state maintenance lock on Linux. The controller writes a durable cleanup intent bound to the engine identity, rechecks policy, the original pending request and exact container state, removes only that ID without force, confirms absence by label and ID on the same engine and saves a separate resolution. A repeated inspection can read that resolution without a new removal. A changed ID, a running guest, an unavailable engine or a lone observation of absence without an earlier confirmed identity cannot authorize deletion. A torn or damaged journal needs separate investigation.

A cleanup receipt only records the observed absence of the selected guest. An older dispatch without its original engine identity can still be reviewed, and an existing complete cleanup proof can be read. It cannot authorize a new removal. The original check remains unverified. Start a fresh check only when the previous effect has been accounted for. No source, test, model request or publication is automatically replayed. This command cannot resolve a provider's billing or lost response. For a provider effect, consult the account's usage history before deciding what to do.

## Image provenance

The included image is provided separately for this private development workspace. It contains Alpine packages, Linux, QEMU, Python, Node.js and their dependencies under their respective licenses. Build inputs are in [guest](../guest/). Before redistributing a guest, review package licenses, preserve required notices and supply corresponding source for copyleft components as required. The source archive includes NymCode's build recipes and drivers. It does not bundle upstream source distributions.

## Experimental per-group launcher

`--group-launcher` is an explicit option for two to four Python test files or two to four JavaScript and TypeScript test files. The default creates a new container and a new VM for every file. The experiment reduces Docker storage setup on hosts where that cost is significant. It only reuses the stopped, read-only outer container within one frozen group on one revision. Each start has a fresh PID 1, QEMU process, scratch mount, guest and interpreter. The baseline and candidate use different launchers. There is no live pool.

A durable effect identifies the complete ordered group. Each permitted member has its own journal entry, reservation against the group limit, and source, contract, memory and policy checks before launch. A restart requires the exact stopped container, successful prior exit, matching start and finish records, private tmpfs configuration, no persistent mounts, the pinned image and expected user and network isolation. A reused start must produce different process timestamps. The effect remains outstanding until teardown is confirmed. Cancellation, startup failure, missing records or changed source withhold verification.

An abrupt host failure can leave a stopped container because the experiment needs to restart it. Keep the state directory. Use `nymcode recover TASK_ID` to inspect the latest durable effect. Reconciliation requires the exact never-started or cleanly stopped state and explicit approval. An ambiguous or running container requires operator investigation. This is one reason the experiment is opt-in. A daemon administrator is outside the threat model.

## Experimental per-task launcher

On one scripted [stale-link repair](../experiments/guest/launcher/blocks/README.md) with a rejected candidate and a correct retry, reusing the outer launcher reduced median time through exit from 14.35 to 11.40 seconds. The alpha.8 study measured one Linux host and a repeated three-check workload.

`--task-launcher` can retain the stopped outer container between baseline, model decisions and candidate checks. Use a single language runtime and either a function contract or a selected test suite. Never combine it with `--group-launcher`. Under managed policy both `guest` and `task_launcher` must be allowed. Ordinary tasks still use a new container per check.

```sh
nymcode check --task-launcher --base tests/fixtures/cpython --file Lib/textwrap.py \
  --contract tests/fixtures/cpython/acceptance.json --patch tests/fixtures/cpython/codex.patch
```

Each run still starts a new VM and has a distinct request, revision, journal intent and resource check. A stopped launcher consumes storage until the task finishes. No VM or writable scratch survives between starts. NymCode checks the engine, the complete stopped profile and the preceding start and finish timestamps before restarting. A failed observation ends this path. A complete observation of an incorrect result can support another edit within budget. The maximum is the number of test files times the original revision plus the permitted edits, capped at 36 starts. Confirmed removal and a durable retirement record are required before a candidate can be eligible.

`nymcode recover TASK_ID` lists the physical launcher in `launcher` separately from a logical guest run or model dispatch in `pending`. A missing creation reply keeps the hold open. Cleanup never consumes a provider reservation. If a complete unresolved receipt exists, `nymcode reconcile` inspects only the physical launcher on the original engine. Removing it leaves any independent pending request unresolved. A torn receipt grants no cleanup rights. See the [finite model](../formal/TaskLauncher.tla) for the modeled failure cases.

## Probe evidence

One Linux x86-64 [release probe](../evidence/development/doctor-guest.json) completed both QEMU launches in 12.53 seconds including task setup. Its replayed receipt matched. This was one local run on the checkpoint profile. The [direct login tests](../evidence/development/doctor-login.json) and [local peer tests](../evidence/development/doctor-local.json) used debug builds with synthetic services. No live provider traffic or usage was tested.
