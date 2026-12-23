# Bolt 5.0

**Rust CLI · first engineering preview · Revision 2**

Bolt runs one maintenance problem from an observed failure to a private patch. A recipe, one decision from a local fake service, or another editor's diff can supply the change. The same independent checker decides whether the evidence supports it.

The included problem is small enough to audit. Deleting lane B should remove A→B and B→A, keep A→C, and leave the previous map untouched. A patch that clears every link fails the first check.

```text
Before     AB AC BA   − B   →   AB AC
After      AB AC BA   − B   →   AC
Boundary   remove nothing   →   AB AC BA   ·   previous map unchanged
Required   44/44 passed   ·   0 skipped
```

[Master PRD](docs/PRD.md) · [Evidence](evidence/report.html) · [How the checker works](docs/DESIGN.md) · [Guest setup](docs/RUNNER.md) · [Platform validation](docs/PLATFORMS.md)

## Try it without a guest

In an individual platform archive the executable is in the top directory. In the all-platform archive select `bin/<platform>/bh` or `bh.exe`. The examples below assume the executable is on your path. Use `./bh` in a Unix archive or `.\bh.exe` in PowerShell.

```sh
bh doctor
bh ask --base examples/python --path graph.py --query return --query gone
bh review --bundle evidence/acceptance/python-patch
```

These commands work offline. The portable review checks the bundle for internal consistency and displays the recorded witness. It cannot authenticate a run on another machine. The checked-in sample is safe to open in a text editor.

## Run a repair on Linux x86-64

The controller uses a pinned, offline QEMU guest under a local rootless Docker engine. The [runner guide](docs/RUNNER.md) covers loading the separate image or building both parts from source. The command will stop if the required isolation is missing.

```sh
bh demo
bh demo --language typescript --via recipe
bh demo --via clear-all
```

The first two should return 0 and the third should return 1. Each task prints its ID before executing. The initial example needs no working directory. To inspect a real diff on disk, create a fresh example and keep the export outside it.

```sh
bh fixture --language python --out example
bh fix --base example --contract stale-link --via agent
bh check --base example --patch example/correct.patch --contract stale-link
bh check --base example --patch example/clear-all.patch --contract stale-link
```

Use the full ID of a successful task in place of `TASK_ID`.

```sh
bh review TASK_ID
bh explain TASK_ID
bh export TASK_ID --out reviewed-patch
bh review --bundle reviewed-patch
```

The export contains `change.patch`, `base.json`, `receipt.json` and a `COMPLETE` checksum. The checker never applies the diff to your checkout, commits, pushes, or publishes. `bh apply` returns a policy denial in this preview.

## What is supported

| Surface | Scope |
|---|---|
| `bh ask` | A rechecked, explicitly selected UTF-8 source file up to 512 KiB. Repeat `--query` up to eight times. Each literal gets its own limit. No project code runs. |
| `bh fix` and `bh run` | One private repair for `stale-link`. Use `--via recipe` for zero model calls or `--via agent` for the local fake service. |
| `bh check` | One exact text diff for a bundled graph fixture in Python, JavaScript or TypeScript. The baseline may have LF or CRLF endings. The function signature and structure are protected. |
| `bh review` and `bh explain` | Current local evidence, behavior, patch, cost, timing and memory. An imported bundle is advisory. |
| `bh export` | An inert patch for the exact verified revision in a new directory. An unavailable or changed preimage blocks export. |
| `bh doctor` | A local report without starting the guest. `--live` explicitly runs the synthetic recipe and full check pair. |

Use `--base snapshot:TASK_ID` to reuse a prior sealed base while the same working preimage remains current. There is no automatic cache of check results. The root can contain unrelated files, a Git index and untracked edits. Only the selected graph file is imported into the virtual machine.

This is a narrow first contract. Arbitrary repositories, arbitrary code changes, project test commands, TypeScript type checking, paid inference, global learning, hosted workers and direct host publication remain outside this build. A positive result covers the frozen witnesses for this contract only.

## Limits and receipts

- The default task ceiling is 120 seconds. `--timeout` covers both runs. Ctrl+C stops dispatch and reconciles the guest.
- `--memory-mib` defaults to 1,024. Admission requires 640 MiB plus 128 MiB of headroom. The guest has 256 MiB RAM and the emulator has a 512 MiB virtual address limit. Whole-machine consumption is measured only in part.
- The only accepted spend ceiling is zero. No provider credentials are read. Wall time and human review are separate. The human decision stays pending until recorded explicitly.
- `--state DIR` selects private state outside the base. Use the same directory for later commands. The Unix directory must be owner-only. Evidence expires after seven days. This preview has no automatic deletion service. Keep or remove private state deliberately.
- `--json` produces versioned JSON Lines. Require one final `terminal` event, a zero process exit and `status == "verified"` for a change job. Missing output is unknown. `-p` or `--print` reduces progress. `--bare` preserves the compiled policy.

```sh
bh run --base example --via recipe --json --timeout 120 --memory-mib 1024 --max-spend 0
bh review TASK_ID --record accept --revision FULL_CANDIDATE_ID --review-ms 12000
```

The second command is an example of self-reported review time. It does not grant publication rights.

| Exit | Meaning |
|---:|---|
| 0 | Verified within scope, or a successful read-only or administrative command |
| 1 | Confirmed required assertion failure |
| 2 | Policy, isolation or unsupported input |
| 3 | Budget exhausted |
| 4 | Provider failure, reserved for a future route |
| 5 | Incomplete or stale evidence |
| 6 | Unresolved effect or inconsistent recovery |
| 130 | Cancellation after reconciliation |

## Build and test

Rust 1.91 or newer with Cargo is required. A normal build includes the fixed image identity for this preview. From a trusted source checkout, use `sh scripts/build-linux.sh` to compile for a new local image. The initial build downloads dependencies. The CLI runtime never fetches packages.

```sh
cargo build --release --locked
cargo test --locked
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
python3 scripts/native_smoke.py --binary target/release/bh
```

With the approved local guest available, the live probe and acceptance suite are separate opt-in tests. The suite creates temporary fixture projects and writes only shareable test evidence into a new output directory.

```sh
cargo test --locked guest::tests::live_probe -- --ignored --nocapture
python3 scripts/gate_a.py --binary target/release/bh --out /tmp/bolt-gate-a
```
