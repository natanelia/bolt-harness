# File tools for an attached Codex session

During an investigation, Bolt can return the one matching line and its citation together. When the task needs complete files, the client can request a group in one decision. Use a line range for a focused question. Sending whole files to a model can increase context use and exposure even when the local read is fast.

## Find a specific line

Begin with an approved read-only selection. This example uses the included Python fixture from the repository root. The controlling client sends each JSON object on a separate line after `decision_required`.

```sh
bh --json ask "Where is the total calculated?" --provider session \
  --base examples/checkout --read shop/pricing.py --read shop/shipping.py
```

```json
{"op":"inspect","path":"","query":"def invoice_total","start":0,"end":0,"include_line":true}
```

Use `path:""` for the selection or specify one selected file. A single unambiguous occurrence on a line of at most 1,024 bytes can return `result.citation` with exact line bytes and a span. The literal must be a single line of 1–160 bytes. For a long line, missing result or ambiguity, inspect a permitted range or report the gap. Regular search counts non-overlapping occurrences and shows at most 24 hits. Overlap also suppresses the citation shortcut. For example, `aba` occurs twice with overlap in `ababa`.

A line request is one-based and inclusive. The normal maximum is 200 lines and 12 KiB. In an attached `ask`, a request for 201–512 lines raises the byte ceiling to 32 KiB. Check the returned end line. A byte boundary can shorten a range.

```json
{"op":"inspect","path":"shop/pricing.py","query":"","start":1,"end":10}
```

## Retrieve complete files

For a grouped read, send only `op` and `files`. This example uses the same selection in a fresh investigation. On MCP, use `bolt_inspect` with just the `files` argument.

```json
{"op":"inspect","files":["shop/pricing.py","shop/shipping.py"]}
```

- The group must contain 1–16 distinct, existing files in the approved read-only selection. Its total size can be at most 128 KiB. The controller validates the entire group before assigning handles.
- Each observation has a zero-based `result.part`, total `result.bytes`, `result.more` and an ordered `result.files` list. Each part identifies `path`, `span`, total file `bytes`, byte `offset` and UTF-8 `text`. A file can cross pages without splitting a code point. A zero-byte file still has a handle.
- Verify consecutive part numbers, offsets and byte counts in request order. The last observation has `more:false`. Wait for `decision_required` before submitting the next action. A partial stream never authorizes completion.
- A JSON Lines page carries at most 40 KiB of source. The MCP tool combines the pages in its result. Its JSON-quoted text has a separate 134 KiB allowance. Highly escaped inputs may need smaller groups. Any valid group up to 32 KiB fits this escaping allowance.
- Cite the returned handles, once per file. Do not reuse them in a different task. A change in the selected files or directory inventory can invalidate an answer even when the cited file itself is unchanged.

For example, if the response assigned `s1` and `s2`, a final decision can cite both.

```json
{"op":"finish","answer":"The pricing function and shipping helper are defined in the two selected files.","refs":["s1","s2"]}
```

These extra fields are available for attached read-only decisions. Private changes still require exact handles and preimages. Model-controlled standalone invocations retain the strict original schema. Read [the connection guide](CODEX.md) for account and permission boundaries.

## Compare with the Codex CLI

Use a trusted Linux binary package or a local release build, a native Codex CLI, ripgrep, Python 3.11+ and a working read-only Codex command sandbox. The lab uses procfs and cgroup v2. Run this from the extracted package directory.

```sh
./compare.sh
```

The default uses three measured cycles per workload after a warm-up. It reuses one empty-profile Codex app-server and creates a new Bolt task and state directory per trial. It prints results as each workload finishes and saves JSON Lines in a new owner-only directory under `$HOME`. An incomplete file without the final `end` record has no verdict. The driver measures generated source files only. It does not run a project, start a test VM, load your Codex home or request model inference.

```sh
./compare.sh --cycles 100
```

At 100 cycles or more the driver hashes every executable before and after the trial. A short diagnostic checks file metadata and version only. Use the Python entry point to include a previous Bolt build as a control.

```sh
lab=$(mktemp -d "$HOME/bolt-files.XXXXXXXX")
TMPDIR="$lab" python3 -EsB scripts/compare_codex.py "$BH" \
  --previous "$PREVIOUS" --codex "$(command -v codex)" \
  --cycles 100 --out "$lab/files.jsonl"
```

To measure the extra cost of calling Bolt through Codex MCP, run the separate paired client trial below. `BH` is the path to the trusted Linux executable. Each iteration uses a fresh client and temporary profile. Both read paths share that client and the same synthetic inputs. The default runs two cycles. Use `--cycles 100` for the longer series.

```sh
python3 -EsB scripts/measure_attached.py "$BH" --out new-attached-pairs.jsonl
```

The paired driver records each observed child exit and returns a nonzero status after the series if it saw abnormal termination. Read `abnormal_exit_trials` in the final record. The direct transport comparison uses the same ten files and checks full receipt equality without a Codex process.

```sh
python3 -EsB scripts/measure_transports.py "$BH" --cycles 100 --out new-transports.jsonl
```

[Results, timings and limitations](../evidence/alpha5/RESULTS.md) · [Earlier file experiments](SEARCH.md) · [Release LLVM IR](LLVM.md)
