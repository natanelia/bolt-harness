# How long does one Rust edit take?

[Compare edits, empty targets, unchanged runs and disk use in the offline report](report.html). The report includes each warm edit time. Regenerate it with `python3 -EsB scripts/report_build.py` or validate the saved page with `--check`.

## One focused test on the committed code

**8.47 s to 1.10 s** for the median warm edit on this Linux host. Both builds used the same `quick` profile. The smaller crate avoided compiling the rest of the controller. Use `cargo test --locked --profile quick -p bolt-core --lib editor::` to select the editor tests, or replace the filter with `projection::` or `disclosure::`.

| One status edit and the same passing assertion | [Original package](unit-before.jsonl) | [Core library](unit-after.jsonl) |
| --- | ---: | ---: |
| Empty target, one build | 105.02 s | 23.31 s |
| Unchanged, one repeat | 0.262 s | 0.126 s |
| Median of five warm edits | 8.469 s | 1.095 s |
| Warm edit range | 7.142–9.000 s | 0.993–1.298 s |
| All five edits | 41.10 s | 5.72 s |
| Initial target directory | 390.40 MiB | 82.72 MiB |

The trial changed the same status text five times and executed exactly one added assertion of the new value after every edit. An unchanged executable fails the probe. In the initial layout, Cargo had to build the CLI's unit-test binary for that one assertion. The new layout can build only the package containing the code under test. The same 29 ordinary module tests run under the workspace command. The focused probe alone cannot validate the complete controller. [The separate workflow comparison](#test-a-smaller-production-crate) includes those tests and subsequent application builds.

Source revisions `1f9a1a2` and `7742182` used the same Linux host, stable toolchain and private storage described below. The library series ran first. Results are observations on one machine, with no claim about the expected speedup for a different edit, a release build, an entire agent task or a rewrite in another language.

```sh
python3 -EsB scripts/bench_build.py --audit evidence/development/build/unit-after.jsonl
python3 -EsB scripts/bench_build.py --revision 7742182 --action unit --arms quick --edits 5 --out new-library.jsonl
python3 -EsB scripts/bench_build.py --revision 1f9a1a2 --action unit --arms quick --edits 5 --out new-original.jsonl
```

## What happens to an agent edit?

This comparison changed one validation message in `src/agent.rs`. Both revisions cover it in the checker source fingerprint. The executable check confirmed that the new text, source fingerprint and expected version were present. Type checking confirmed that Cargo rechecked the target with the right fingerprint and produced no executable. This measures developer waiting time. Running the coding agent has its own costs.

| Command on a controller edit | Empty target | Unchanged | Median of 5 edits | Edit range | Initial build files |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Original CLI, quick](controller-before.jsonl) | 97.40 s | 0.205 s | 7.49 s | 6.89–8.02 s | 361.41 MiB |
| [Split CLI, quick](controller-after.jsonl) | 110.50 s | 0.254 s | 7.15 s | 6.62–7.62 s | 370.26 MiB |
| [Split check, quick](controller-check.jsonl) | 68.20 s | 0.166 s | 3.30 s | 3.02–4.20 s | 137.22 MiB |
| [Split check, default](controller-check.jsonl) | 62.13 s | 0.180 s | 3.00 s | 2.86–3.67 s | 228.23 MiB |

The two runnable builds had overlapping edit times. Building the split CLI in an empty target took 13.10 s longer in this run. Both initial builds produced 104 nonlocal Cargo artifacts. For checking, the default profile gave the lower median in this sample. The quick profile saved about 91 MiB of build files. Keep the profile consistent with the rest of your work.

The paired check ran first with alternating edit order. Complete builds followed in original then split order. The test and build comparisons use the same revisions, machine, toolchain and storage. Empty targets are single observations. The median edit comparisons are descriptive.

```sh
python3 -EsB scripts/bench_build.py --revision 7742182 --action check --controller-edit --arms quick stock --edits 5 --out new-check.jsonl
python3 -EsB scripts/bench_build.py --revision 1f9a1a2 --action build --controller-edit --arms quick --edits 5 --out new-before.jsonl
python3 -EsB scripts/bench_build.py --revision 7742182 --action build --controller-edit --arms quick --edits 5 --out new-after.jsonl
```

## Stable compiler

A one-line production change invalidates the executable even if every third-party crate is already built. Repeating a command on unchanged input measures a different operation. These [28 wall times](stable.jsonl) include the Cargo command, compiler, linker and one passing Rust test. The [driver](../../../scripts/bench_build.py) runs on an isolated copy and checks the actual new text and the source fingerprint after every edit.

| Test build | Empty target | Unchanged | Median of 5 edits | Edit range | Initial target size |
| --- | ---: | ---: | ---: | ---: | ---: |
| Stock Cargo, full debug information | 142.58 s | 0.40 s | 9.83 s | 8.70–13.43 s | 674 MiB |
| Line information | 126.29 s | 1.00 s | 9.91 s | 7.98–10.92 s | 502 MiB |
| No debug information | 117.82 s | 0.94 s | 8.73 s | 8.36–15.73 s | 350 MiB |
| No debug information, incremental off | 109.26 s | 0.42 s | 38.65 s | 35.37–45.46 s | 207 MiB |

**Keep incremental compilation enabled for development.** The last row reproduced a session override for a nearly full disk. Cargo enables incremental compilation of local crates by default in its development and test profiles. The session override was never a Bolt repository default. Turning it off saved 144 MiB after the initial build but added 142 seconds across five edits compared with the same settings with caching on.

The three incremental arms took 53.30, 48.23 and 53.10 seconds respectively across all five edits. Their ranges overlap. The arm with the lowest median took longer in total than the arm with line information. The data supports a space tradeoff and an incremental cache benefit. A small difference between these debug settings cannot establish a universal winner.

### Method and limits

- Linux x86-64, Intel Xeon Platinum 8573C, four CPU equivalents and a 16 GiB shared cgroup. Rust 1.100.1, LLVM 23.1.5, GCC 14.2.0. The hardware and other load are not controlled. Source and target directories were in private memory-backed storage. File sizes count logical bytes, including the incremental cache and Cargo timing reports, with hard links counted once. They are separate from compiler RAM.
- Bolt revision `09a452d773a504fc59d4c483b4233096e477eca4`. Each arm had a new target directory and used four build jobs. The registry was populated, offline and shared. No package installation, network transfer, Git extraction or post-build size walk was charged. An empty target can still benefit from warm operating-system caches.
- Each arm builds once with an initial status text and a unit probe in `src/problem.rs`, reruns unchanged and then changes the same literal five times. Edit order alternates by round. Initial order is fixed. The first build produced 104 nonlocal Cargo artifacts. Every edit recompiled one local test target, with unchanged dependencies. All arms use optimization level zero and debug assertions. There are no release, cross-compilation or application runtime claims.
- This is one synthetic edit shape on one shared Linux machine. Larger structural edits and changes to dependencies, build flags, proc macros, features and toolchains can invalidate much more. No distribution tail, macOS or Windows inference is justified.

### Replay

From a trusted checkout with the toolchain and dependencies installed, run the offline audit or collect a new series. Fresh trials require enough free storage for all four targets. Each temporary tree is discarded after collection.

```sh
python3 -EsB scripts/bench_build.py --audit evidence/development/build/stable.jsonl
python3 -EsB scripts/bench_build.py --revision 09a452d --arms lean session stock lines --jobs 4 --edits 5 --out new.jsonl
```

## How much does the integration test layout cost?

The [initial layout comparison](layout.jsonl) built Bolt and its dependencies **once** in 119.54 s, then compiled the same 245 Linux integration tests as 31 executables or as modules in one executable. The controller digest stayed fixed. The runner required every test name to pass in every sample, including unchanged builds. It used four jobs and four test threads, the same machine, source revision and offline registry as the stable trial, and incremental development builds without debug symbols.

| Work after building the CLI | 31 executables | One executable |
| --- | ---: | ---: |
| First integration compilation | 29.21 s | 14.82 s |
| No change | 0.37 s | 0.47 s |
| Edit one acceptance test module, median of 3 | 1.05 s | 3.66 s |
| Edit the shared helper, median of 3 | 9.51 s | 3.06 s |
| Execute the entire suite, median of 8 | 29.77 s | 25.12 s |
| Initial test executables, total | 55.82 MiB | 4.60 MiB |

A single executable reduced repeated helper compilation, linking and executable storage. It also made a narrow change more expensive. We tested a local edit by adding a different anonymous constant to one file each round, then another to the helper. This measures invalidation and compiler cost for minor changes. CLI code and the test logic stayed constant. The compile clock includes Cargo startup. Execution is the sum of the test binaries run sequentially, including process launches, excluding separate inventory checks. The number of concurrent tests can differ by module size. These are small observed samples on a shared host.

The [driver](../../../scripts/bench_suites.py) takes a trusted revision with top-level integration tests. It writes to a private temporary tree. The command below with `--edits 3` executes 3,920 test cases including local fixtures. Use just the audit to check existing data without compiling or running the project.

```sh
python3 -EsB scripts/bench_suites.py --audit evidence/development/build/layout.jsonl
python3 -EsB scripts/bench_suites.py --revision 09a452d --edits 3 --out new-layout.jsonl
```

## Does a different Rust backend help?

The [nightly series](nightly.jsonl) uses the same one-line test probe as the stable experiment, with a separate empty target per backend. Both arms used the same nightly (`rustc 1.103.0-nightly 33686a574`, LLVM 23.1.8). The requested backend applies only to the local test target. Cargo's verbose compiler command had to contain the expected `-Z codegen-backend` for `bh` on every build that recompiled it. Both kept incremental compilation on and debug symbols off. The trial used the same Linux machine and revision `09a452d` as the stable run.

| Backend for the Bolt test | Empty target | Median of 5 edits | Range | Total of 5 edits | Initial test binary |
| --- | ---: | ---: | ---: | ---: | ---: |
| Cranelift | 149.01 s | 9.41 s | 8.84–11.16 s | 48.50 s | 32.35 MiB |
| LLVM | 156.10 s | 9.56 s | 8.06–12.79 s | 49.38 s | 26.97 MiB |

Cranelift won two of five individual rounds. The small aggregate difference and overlapping ranges do not justify adding a nightly prerequisite. Initial times include all 104 nonlocal artifacts, built with the normal toolchain backend. The single empty-target samples have a fixed order. The stable run used a different compiler version and host load. None of these timings compare production runtime, application size or code quality.

The first command audits this result offline. The second collects fresh data if the pinned nightly, its `rustc-codegen-cranelift-preview` component and the locked dependencies are already installed. Normal Bolt builds do not require these tools.

```sh
python3 -EsB scripts/bench_build.py --audit evidence/development/build/nightly.jsonl
RUSTUP_TOOLCHAIN=nightly-2026-12-25 python3 -EsB scripts/bench_build.py \
  --revision 09a452d --arms cranelift llvm --jobs 4 --edits 5 --out new-nightly.jsonl
```

## Four integration suites

[The second trial](families.jsonl) compared 31 executables with four independently compiled suites for actions, checks, protocols and source access. Both layouts used the same prebuilt controller binary as the first comparison. Building that controller and its dependencies took 135.38 s in this run, excluded from both columns. The complete 245-test inventory had to match across all 16 executions and the first trial. No individual test was removed.

| Work after building the CLI | 31 executables | Four executables |
| --- | ---: | ---: |
| First integration compilation | 35.61 s | 12.74 s |
| No change | 0.35 s | 0.35 s |
| Edit one acceptance module, median of 3 | 1.01 s | 1.64 s |
| Edit the shared helper, median of 3 | 9.44 s | 3.21 s |
| Execute the entire suite, median of 8 | 29.50 s | 25.90 s |
| Initial test executables, total | 55.82 MiB | 10.22 MiB |
| Compile and execute all eight rounds | 305.20 s | 244.24 s |

**Use the four suites.** They saved 61 seconds in this mix and retained most of the narrow-edit advantage of the original layout. Each helper edit saved about six seconds at the medians, enough to offset roughly ten extra narrow recompiles of this size. Individual modules can still be run separately using [a suite and filter](../../../docs/BUILD.md#integration-tests). A developer changing only one test module can experience the slowdown without seeing any of the helper saving.

For this trial use the earlier method with `--families`. The different first-build times of the unchanged control in the two trials illustrate machine variation. Compare within one trial. No claim follows about a production build or a user project.

```sh
python3 -EsB scripts/bench_suites.py --audit evidence/development/build/families.jsonl
python3 -EsB scripts/bench_suites.py --revision 09a452d --families --edits 3 --out new-families.jsonl
```

## Test a smaller production crate

An individual filter can avoid running tests, yet Cargo must still build their entire test executable. To change **what gets compiled**, we moved the editor and terminal, source screening, model context projection and error types into the `bolt-core` library. The full CLI uses that library directly. The library has no provider or project execution dependencies. The workspace keeps the same locked third-party versions and includes both packages by default.

In [this comparison](split.jsonl) a fresh target ran 29 existing tests and a new probe of one edited status message. The same 30 names, normalized for the change of module root, passed in all ten samples. Both arms used `--profile quick` on the stable Linux toolchain above. We then built the complete CLI **in the same target directory** for each arm. Every application binary had to contain the changed message and expected source identity and report the expected version.

| Wall time or size | Original package | Split workspace |
| --- | ---: | ---: |
| Compile and run the same 30 tests, empty target | 120.82 s | 28.64 s |
| Re-run those tests unchanged | 4.41 s | 4.32 s |
| Edit the status text and run those tests, median of 3 | 11.87 s | 4.48 s |
| Target size after the first test | 390.27 MiB | 82.66 MiB |
| Build the complete CLI after the test series | 37.27 s | 88.88 s |
| Edit the shared status text and rebuild the CLI, median of 3 | 6.25 s | 7.12 s |
| All ten commands per arm | 217.19 s | 156.74 s |

For a contributor working on the extracted code, `cargo test --profile quick --locked -p bolt-core --lib` avoids the rest of the controller. The first run needed 32 nonlocal artifacts instead of 104. A later complete CLI build then needed 79 more nonlocal compilation steps. These are Cargo artifacts and can include several builds of the same dependency. Editing the shared code also invalidates both the library and controller, so a repeated whole-CLI build took longer here. The 60.45 s saving in the complete sequence depends on its mix of tests and builds. The comparison contains one initial build per arm and three short edits per phase on a shared host. It does not measure cold application-only builds, release performance or a different language.

### Reproduce the prototype

[The original experiment](prototype.py) is frozen with its raw samples. It copies the trusted `1f9a1a2` tree to two new temporary directories, applies the proposed extraction only in one, and adds a title probe only during the test phase. The `build` phase removes the probe. Each phase starts with a different status title, runs again unchanged and makes three new one-line edits, alternating arm order. No package downloads are part of the measurement. The earlier draft caught two references to the old module when compiling the full application. The recorded retry includes both corrections. Final source formatting and subsequent changes can alter the checker identity.

From the repository root, run the audit first. The second command performs the full compilation experiment on a Linux host and requires the trusted historical revision, the offline toolchain, a private temporary parent directory and a fresh output name.

```sh
python3 -EsB scripts/test_build_loop.py
python3 -EsB evidence/development/build/prototype.py 1f9a1a2 /path/to/scratch new-split.jsonl 3 core,mono
```

## What still takes minutes?

[One release trial](release.jsonl) built the native Linux executable from `7742182`, ran it unchanged, then changed the same agent diagnostic as the quick build. The offline command took **325.52 s** with an empty target, **0.38 s** unchanged and **286.55 s** after the edit. The build log shows a single non-fresh local artifact after the edit and zero recompiled third-party artifacts. The final native executable is 6.94 MiB. The release build uses level 3 optimization, one code generation unit per crate and ThinLTO across the program. The edit still requires a new optimized CLI.

This is one observation per condition. Other work on this host included checking and compiling parts of an experimental port. That makes these observations unsuitable for estimating a precise ratio against another language. They motivate using the cheaper test and check paths.

| Repeat on the split workspace | Initial | Unchanged | Edit median, n = 5 | Initial target |
| --- | ---: | ---: | ---: | ---: |
| [Core unit, stock](unit-profiles.jsonl) | 28.58 s | 0.110 s | 1.26 s | 130.29 MiB |
| [Core unit, quick](unit-profiles.jsonl) | 25.30 s | 0.119 s | 1.43 s | 82.72 MiB |
| [Controller test, stock](test-profiles.jsonl) | 125.03 s | 0.177 s | 9.79 s | 683.62 MiB |
| [Controller test, quick](test-profiles.jsonl) | 95.75 s | 0.187 s | 8.31 s | 395.28 MiB |

Each pair changes the same status text. The controller test also checks the whole checker source identity. A test of only the owning library saves the most time on this edit. The earlier 1.10 s core median and this repetition's 1.43 s are both retained. With the original layout, the [quick controller check](controller-check-before.jsonl) had a 3.63 s median across five edits. The split layout gave 3.30 s in the prior trial.

```sh
python3 -EsB scripts/bench_build.py --revision 7742182 --arms stock quick --action unit --edits 5 --out check-library.jsonl
python3 -EsB scripts/bench_build.py --revision 7742182 --arms stock quick --action test --edits 5 --out check-complete.jsonl
python3 -EsB scripts/bench_build.py --revision 7742182 --arms release --action build --controller-edit --edits 1 --keep-binary ./bh-original --out check-release.jsonl
```

The optional `--keep-binary` stores the verified initial executable in a new file before editing the private snapshot. It refuses to replace an existing file. The timed interval excludes this copy.

## Which compiler stage is expensive?

The [nightly diagnostic](diagnostics.jsonl) compares the compiler's default frontend with four frontend workers. Only the final CLI received the flags. The four Cargo jobs, quick profile, compiler and source revisions were unchanged. The setup order was fixed and the edit order alternated each round. All edited products were checked for the correct version, new text and updated source identity.

| Median seconds for five edits | Default | Four frontend workers |
| --- | ---: | ---: |
| Whole Cargo command | 9.524 | 9.670 |
| Final rustc process | 8.892 | 9.405 |
| Macro expansion | 1.219 | 1.225 |
| Type checking | 0.382 | 0.287 |
| MIR checking | 0.174 | 0.264 |
| Code generation | 2.356 | 2.182 |
| LLVM passes | 1.114 | 0.897 |
| Running the linker | 0.801 | 0.715 |

The rows overlap, so adding them would overstate the work. This nightly includes instrumentation overhead. Other compilation and filesystem activity affected the run. The two empty targets took 207.32 s and 123.92 s. Most third-party work in those builds had identical flags, so those two times also illustrate the size of the confounding effects. There is insufficient evidence to require nightly or to force a worker count. Faster linking alone could only remove a fraction of the observed edit latency.

```sh
python3 -EsB scripts/bench_compiler.py --audit evidence/development/build/diagnostics.jsonl
RUSTUP_TOOLCHAIN=nightly-2026-12-25 python3 -EsB scripts/bench_compiler.py --revision 7742182 --edits 5 --workers 4 --out passes.jsonl
```

## Did the journal changes change the edit loop?

On 26 December the same controller edit took about 4.3 seconds to build in both revisions. Cargo compiled 104 dependency artifacts in each initial build and zero on every edit. Median timings differed by just 11 ms. This sample is too small to distinguish that from noise.

| Source | Empty target | Unchanged | Five edits, in order (seconds) | Median | Largest sampled target |
| --- | ---: | ---: | --- | ---: | ---: |
| [`7a89d47`](replay-before.jsonl) | 56.623 s | 0.147 s | 4.500, 4.181, 4.327, 3.965, 5.388 | 4.327 s | 370.6 MiB |
| [`9b47a29`](replay-after.jsonl) | 56.986 s | 0.113 s | 4.467, 4.217, 4.456, 3.926, 4.316 | 4.316 s | 367.5 MiB |

This measures a runnable `quick` binary after changing a message in `src/agent.rs`. The driver confirms the actual new message and checker source identity. The [journal changes](../replay/README.md) affect the same binary. Linux x86-64 on a shared Xeon Platinum 8573C, four Cargo jobs, Rust 1.100.1, cached dependencies, private RAM-backed build directories and no incremental override. The earlier revision ran first. Ten terminals in a separate retention test could briefly read files every five minutes. Machine load and storage can move the absolute times substantially between days.

```sh
d=evidence/development/build
python3 -EsB scripts/bench_build.py --audit "$d/replay-before.jsonl"
python3 -EsB scripts/bench_build.py --audit "$d/replay-after.jsonl"
python3 -EsB scripts/bench_build.py --revision 9b47a29 --action build --controller-edit \
  --arms quick --edits 5 --jobs 4 --out new-controller.jsonl
```
