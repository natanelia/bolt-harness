# Bolt 5.0

**Rust CLI · 5.0.0-alpha.2 · Revision 2**

**Bolt is a command-line coding assistant that prepares a bug fix, tests it in isolation and leaves you in control of your files.** You set limits on time, memory and spending. Bolt shows the failing example, the proposed change, what passed and what still needs review. You can also give it a patch from another coding tool.

This preview handles one bug in Python, JavaScript and TypeScript. It can make a private patch using a built-in repair or a simulated agent. Both paths and an outside patch have to pass the same checks. All work stays local, and the spending limit is zero. A Linux x86-64 machine with the offline guest can run the checks. Other builds focus on inspecting source, previewing a change and reviewing saved evidence.

## Try the example

A map shows connections between lanes A, B and C. When you delete B, two links should disappear. A→C must survive, and the original map must stay intact. Clearing every link looks like a fix if the only test asks whether B is gone. Bolt also checks that A→C survives.

```text
Before     AB AC BA   − B   →   AB AC
After      AB AC BA   − B   →   AC
Boundary   remove nothing   →   AB AC BA   ·   previous map unchanged
Required   44/44 passed   ·   0 skipped
```

[Bolt in plain language](docs/PRODUCT.md) · [Interactive example](evidence/report.html) · [Test results](evidence/README.md) · [Master PRD](docs/PRD.md) · [TLA+ and tla-ts](formal/README.md) · [How the checker works](docs/DESIGN.md) · [Guest setup](docs/RUNNER.md) · [Platform validation](docs/PLATFORMS.md)

## Inspect a patch on your platform

In an individual platform archive the executable is in the top directory. In the all-platform archive select `bin/<platform>/bh` or `bh.exe`. The examples below assume the executable is on your path. Use `./bh` in a Unix archive or `.\bh.exe` in PowerShell.

```sh
bh doctor
bh preview
bh preview --example both-removed
bh preview --base examples/python --patch examples/python/agent.patch
bh ask --base examples/python --path graph.py --query return --query gone
bh review --bundle evidence/acceptance/python-patch
```

Try `bh preview --example both-removed` to see a patch that passes the original example. A second test catches a link from B back to B that the patch would leave behind. The preview reads the diff and produces a full revision ID without running project code, storing a task or issuing a verification receipt.

The [interactive evidence report](evidence/report.html) works from disk. Compare the three Python routes, switch to either bad patch, change the four filter choices or step through a model counterexample.

The portable review checks the bundle for internal consistency and displays the recorded witness. It cannot authenticate a run on another machine. The checked-in sample is safe to open in a text editor.

## Run a repair on Linux x86-64

The controller uses a pinned, offline QEMU guest under a local rootless Docker engine. The [runner guide](docs/RUNNER.md) covers loading the separate image or building both parts from source. The command will stop if the required isolation is missing.

```sh
bh demo
bh demo --language typescript --via recipe
bh demo --via clear-all
bh demo --via both-removed
```

The first two should return 0. The last two should return 1. The second failure should name case 5, where B→B survives and only the two A→A links should remain. Each task prints its ID before executing. The initial example needs no working directory. To inspect a real diff on disk, create a fresh example and keep the export outside it.

```sh
bh fixture --language python --out example
bh fix --base example --contract stale-link --via agent
bh check --base example --patch example/correct.patch --contract stale-link
bh check --base example --patch example/clear-all.patch --contract stale-link
bh check --base example --patch example/both-removed.patch --contract stale-link
```

To bind a check to a previous review, run `bh preview --base example --patch example/correct.patch`, inspect the diff, then add `--expected-revision FULL_CANDIDATE_ID` to `bh check`. The full 64-character identifier covers the path, file type, mode and postimage bytes. A mismatch stops before guest creation. See the [CI consumer](docs/PROTOCOL.md) for a fresh verification job.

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
| `bh preview` | Non-executing analysis of a supported exact patch or bundled example. Returns four endpoint predictions and a full candidate ID. |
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

## Model checking

The [TLA+ models](formal/README.md) cover repair ordering, evidence binding, cancellation, safe output, recovery and export. A TypeScript model checked by `tla-ts` explores all 16 endpoint rules. Event traces, 26 journal recovery cases and 48 real language and filter trials are compared with separate specifications. A counterexample to early journal recovery led to a mandatory delivery record in the Rust implementation. Older journals without that record cannot authorize an export in this build.

```sh
cd formal
npm ci --ignore-scripts --no-audit --no-fund
python3 check.py --traces ../evidence/acceptance --matrix ../evidence/trials/filter-matrix.jsonl --recovery ../evidence/platforms/linux-guard-tests.json
cd ..
```

Use the pinned TLC jar in the [reproduction guide](formal/README.md) for an independent run of the plain TLA+ models. The executable has no dependency on Node, Java or a model checker for its portable commands.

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
