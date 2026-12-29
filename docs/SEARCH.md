# Historical file experiments on alpha.4

For alpha.5 use [the current file tools and benchmark](FILE_TOOLS.md). The pilot changes described below have already been incorporated into this version. The archived patches and their compile instructions refer to the alpha.4 inputs only.

[Results and raw samples](../evidence/optimization/SEARCH.md) · [Controller and VM timings](OPTIMIZATION.md)

## Quick local check

From the source or extracted all-platform archive on Linux x86-64, set `NYMCODE` to the absolute path of the preview executable. The all-platform path is `bin/linux-x86_64/nymcode`. Use a trusted native Codex CLI, Python 3.12 and ripgrep. This command measures NymCode against the **official Codex app-server**. It needs no login, subscription turn, project test VM or JavaScript dependency installation.

```sh
lab=$(mktemp -d "$HOME/nymcode-files.XXXXXXXX")
TMPDIR="$lab" python3 scripts/compare_files.py "$NYMCODE" \
    --codex "$(command -v codex)" --out "$lab/files.jsonl"
```

The driver opens a single app-server in an empty home. Three measured cycles follow one warm-up per workload. A fresh NymCode task and private state keep each grant separate. Each condition prints as it finishes. Use a new output filename for another run. An interrupted JSON Lines file has no final `end` object. Never report it as a complete series.

For the extended trial, set `PILOT` to the combined Linux pilot. The following command also checks how the real Codex client discovers and calls NymCode's read-only MCP tools. It keeps the client launch test short.

```sh
TMPDIR="$lab" python3 scripts/compare_files.py "$NYMCODE" --pilot "$PILOT" \
    --codex "$(command -v codex)" --cycles 100 --client-checks 3 \
    --out "$lab/extended.jsonl"
python3 scripts/page_memory.py "$NYMCODE" "$PILOT" --out "$lab/memory.jsonl"
```

The Linux drivers use procfs and cgroup v2. System commands must be available on the restricted search path. The sandboxed command API needs an environment with permission to establish that sandbox. If it cannot do so, the trial stops.

## What counts as a comparison

The [generated selections](../scripts/search_fixtures.py) contain identical ASCII TypeScript sources in UTF-8 with LF endings. No inference, authentication requests, user checkout, project code or network access is required. The test uses the official Codex app-server's local APIs. The numbers cannot predict the quality or speed of an entire Codex coding session.

| Workload | Required result |
| --- | --- |
| 61 files, 369,651 bytes | Find the only `x + 111 + 69.5` and read `support/module59.ts` line 112 including its newline. |
| Nine files, 99,000 bytes | Return all nine 200-line files in order. |
| 128 KiB file | Read 2,048 lines of 64 bytes each. The client checks every byte. |
| Ambiguous search | Find the 60 matches for `x + 111 +`, keep the first 24 locations and read the first hit in selected path order. This measures the pilot's fallback. |

The session clock starts after source selection in NymCode and after initialization in Codex. NymCode rechecks the selected sources before operations. Each trial requires a cited answer and a matching receipt on review. The direct Codex file transport returns whole files, including the whole matching file after a search. The controller table also measures complete tasks including opening, decisions and delivery through process exit. The last check reopens the receipt after the timer stops.

For the search, Codex uses `command/exec` with an explicit read-only network-disabled sandbox to run one fixed literal ripgrep command. It then uses `fs/readFile`, including base64 decoding. We show the command alone separately since its output already includes the requested line. API transport, per-request source validation, setup costs and response sizes differ. Nothing here measures what tools the model itself would choose.

After the main native API trials, the optional client test uses ephemeral Codex threads and fresh read-only MCP servers. It checks discovery, the search, the returned handle and a cited answer. No `turn/start` or sign-in operation is available in this driver. Launching an entire client on every request would measure a different workload.

### Shortening the command

The default run avoids repeated project VM launches, starts the native file app-server once and retains no project index. It uses executable version and local metadata for a quick diagnostic. It never reuses the result as acceptance evidence. A 100-cycle run instead checks full SHA-256 byte identities at both ends with bounded streaming reads. The [published trial](../evidence/optimization/search/files.jsonl) uses that setting. Its 100 trials per condition are interleaved in seeded order, after a warm-up cycle. The report uses nearest-rank percentiles. The optional three-cycle client check is a smoke test.

All timings are on a shared Linux machine with warm filesystem caches. One 128 KiB file is the largest single source permitted by this alpha. There are at most 64 selected files and 384 KiB of source total. A multi-megabyte log or a large repository would require separate engineering and measurement. The memory diagnostic varies the backing file of the executable to reduce bias from shared pages. It records the controller at its first prompt, after reading and at sampled peaks. It cannot establish a hard memory bound.

## Optional inspection pilot

The [first patch](../experiments/read-window.patch) allows explicit ranges of 201–512 lines to read up to 32 KiB of complete lines during attached read-only investigations. Ordinary snippets, edit sessions, retries and standalone Codex prompts retain the 12 KiB cap. A client checks `end` and `more` to decide where to continue. A line that cannot fit is withheld.

The [second patch](../experiments/search-citation.patch) makes `include_line` optional. In an attached `ask`, use it with a literal query, `start = end = 0` and an approved path or an empty path. If exactly one occurrence matches and the line fits 1 KiB, `result.citation` contains the exact line, byte-bound span handle, path and line number. Other searches still return locations. Overlapping occurrences, duplicate matches and long lines require separate inspection. The pilot reuses ordinary citation validation and rechecks the entire selection before delivery.

Sample decisions for the generated search fixture follow. Send the second decision only if the first returns the indicated handle. Never treat an excerpt or a missing handle as a verified reference.

```jsonl
{"op":"inspect","path":"","start":0,"end":0,"query":"x + 111 + 69.5","include_line":true}
{"op":"finish","answer":"The offset appears in the last module.","refs":["s1"]}
```

The pilot has the same version string as the preview and a different checker identity. Use the [published SHA-256](../evidence/optimization/SEARCH.md) and keep its state separate. Changes to the client schema and context size still need review on real tasks and other platforms. The pilot is an optional Linux experiment and is excluded from the regular platform binaries.

For a local build apply both patches, in order, to an expendable copy of the unmodified preview source. See the [toolchain guide](BUILD.md).

```sh
git apply --check experiments/read-window.patch
git apply experiments/read-window.patch
git apply --check experiments/search-citation.patch
git apply experiments/search-citation.patch
cargo test --locked --all-features
cargo build --locked --release --features checkpoint
```

The pilot tests include fully escaped MCP output, unchanged edit bounds, multibyte sources, CRLF, stale uninspected bytes and another selected file gaining a second match. The [finite TLA+ model](../formal/Citation.tla) separately checks eligibility and withholding a stale citation.

## Offline audit

Run from an unmodified source copy. No Codex executable is needed to inspect the recordings.

```sh
python3 scripts/check_search.py
python3 scripts/test_search.py
```

The audit reconstructs the fixtures, both proposed patches, checker ID, timing components, randomized schedule, output sizes and citation identities. At measurement time the driver compared all returned bytes with the fixtures. The archive stores match flags and identities instead of a copy of every response. These checks detect inconsistencies. They do not prove the origin of the observations.
