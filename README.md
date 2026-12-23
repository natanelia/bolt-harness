# Bolt Harness

**bh 0.1.0 · developer preview** · Windows, macOS and Linux · x64 and ARM64

Check a patch from a coding agent before it reaches your working tree. Bolt snapshots the candidate, puts each check in its own directory, and identifies the exact Git tree that passed. It can also expand a reviewed edit recipe or ask a local command or model for a fix.

## Start in a minute

Unpack the ZIP for your operating system and processor. Install a current Git (2.31 or later) on your PATH. No Go installation, account or model key is needed to run a packaged binary.

| Platform | From the extracted directory |
| --- | --- |
| Windows PowerShell | `.\bh.exe demo` |
| macOS or Linux | `./bh demo` |

The first candidate in the demo makes all sales free. It passes a narrow coupon test but fails the full checkout suite. The second fixes the bug and preserves normal sales. Expect **FAILED** followed by **VERIFIED**, with exit code 0 for the demo. The repository is temporary.

The builds are unsigned developer artifacts. Check the archive against the supplied SHA256SUMS.txt and its binary against BINARY.sha256. Checksums detect changes but do not authenticate the publisher. If your OS requires a trusted signature, build from source. The examples below assume `bh` is on your PATH. You can also call it by absolute path.

## Check a change

Run these examples from a Git repository with at least one commit. Use `--repo PATH` to select a different working tree.

```sh
bh check
bh check --staged
bh check --patch ../fix.patch -- go test -count=1 ./...
bh check --base main --rev HEAD --compare -- python -m unittest
bh check --json --require-verified --plan ../review.json
bh watch --plan ../review.json --state ../bolt-receipts
bh history --state ../bolt-receipts
```

**Trust boundary** — Plain `bh check` runs Git plumbing and diff hygiene checks. An explicit plan, command or agent runs with your host permissions, including potential access to your home directory, network and other files. A disposable checkout isolates ordinary relative writes. It cannot contain malicious code. Inspect unfamiliar patches statically and use a separate OS sandbox or VM for untrusted execution. Never give a model-generated plan automatic approval.

- **Working changes** include the current files, staged and unstaged edits, deletions and non-ignored untracked files. Use `--tracked-only` to omit new untracked files.
- **Staged** selects the index. **Revision** compares a committed tree to `--base`. **Patch** applies a file or stdin (`--patch -`) to the base, independently of local edits. The default base is HEAD.
- `--` introduces one executable and its literal arguments. There is no implicit shell. A reviewed JSON plan can run several commands. Bolt never discovers and executes a check plan on its own.
- Checks start at the snapshot root without a .git directory, ignored dependencies, submodules or local build outputs. Install dependencies through a trusted toolchain or use an external wrapper that prepares and tests its own copy in one command.
- A **checked** diff passed the checks that ran. **Verified** also requires a changed tree and a freshly passing unconditional final check. Use `--require-verified` in CI if a static-only pass or unchanged tree should fail. Test coverage and test quality remain the developer's responsibility.

## Generate a patch

Use a repeatable operation for a known transformation. The example recipes illustrate a Go call rename and a dependency version update. Review the paths, expected values and match count before running them.

```sh
bh edit --recipe ../rename-call.json --out ../rename.patch -- go test ./...
```

For a new problem, provide a trusted final check and explicitly choose what a model can read. This example uses the default local Chat Completions endpoint at `http://127.0.0.1:11434/v1/chat/completions`. Substitute an installed model name.

```sh
bh run --task "Clamp negative totals to zero" --model local-model --file cart.go --plan ../review.json --out ../fix.patch
```

Or provide an executable that reads a JSON request on stdin and writes a Git patch on stdout.

```sh
bh run --task "Clamp negative totals to zero" --plan ../review.json --out ../fix.patch -- my-proposer
```

Both generation commands start from the selected commit. They ignore uncommitted edits. Bolt exports only a verified patch, checks that its bytes reproduce the tested tree and refuses to replace existing files. Choose a new file outside the repository on a filesystem supporting hard links. Inspect it before applying.

```sh
git apply --stat ../fix.patch
git apply --check ../fix.patch
```

## Build from source

Use Go 1.25 or newer and Git. From the source directory, run `go mod verify`, `go test ./...`, and `go build -o bh ./cmd/bh` (on Windows use `-o bh.exe`). The initial build needs access to the Go module registry or a populated module cache. Python 3.10+ is optional for packaging and benchmarking.

- [Check plans, evidence and exit codes](docs/CHECKS.md)
- [Edit recipes, proposer protocol and model privacy](docs/PROPOSERS.md)
- [Working PRD and source status](docs/PRD.md)
- [Development, tests and performance](docs/ENGINEERING.md)
