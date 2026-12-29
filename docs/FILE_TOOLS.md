# File search and source reads

During an investigation, NymCode can return the one matching line and its citation together. When the task needs complete files, the client can request a group in one decision. Use a line range for a focused question. Sending whole files to a model can increase context use and exposure even when the local read is fast.

The direct ChatGPT provider can use these search shortcuts without an attached client. Run `nymcode login`, then try `nymcode ask "Where are shipping and pricing calculated?" --base examples/checkout --context shop`. A literal search in this mode includes a citation when a unique short line qualifies. A grouped request can explicitly ask for those lines. Only the approved selection can be searched. Whole-file group reads stay local to the attached session interface.

## Find a file by name

Use `nymcode files` when you know part of a name and want to choose which files to inspect. The directory is required. The source rules and optional positive glob filters are shared with `nymcode search`. To list two of the three Python paths in the checkout example, run

```sh
nymcode files --base examples/checkout --context . --glob '*.py' --limit 2 --json
```

The terminal event contains `result.paths`, `files`, `omitted`, `revision`, `more` and `next_offset` under `bolt.files/1`. Zero matches is a complete empty answer. The CLI returns up to 32 names by default. Use `--limit 256` for a larger page. The limit accepts 1–256 names. Each page also stops at 32 KiB of combined path bytes (`path_bytes`), so use the returned offset even when the page is shorter than requested. If `more` is true, repeat the request with `--offset` set to the zero-based `next_offset` and `--expected-revision` set to the full 64-character `revision`. Start from the beginning if the list changes.

The [Linux filename comparison](../evidence/development/paths.md#one-larger-bounded-page) measures full answers, extra pages, empty results and a warm Codex command.

In chat, select a single live directory with `/context shop` or `/scope shop`. Use `/glob *.py` if desired, then `/files` and `/more`. An active private branch or a selection of several unrelated files is outside the listing scope. The command needs no sign-in and saves no task.

A fresh listing walks the complete scope twice, including names after the displayed page. In the same chat, `/more` walks the full directory once and compares it with the last complete path revision. A changed directory, filter, object identity or policy stops the continuation. The path revision covers the root and traversed directories, selected paths, object identities, modes, filters and omission count. A replacement can change it even if the name stays the same. In-place edits can leave it unchanged. File bodies are neither read nor screened. The listing alone cannot establish what a file contains, authorize an edit or supply a content revision to another command.

## Read distant lines without a model

Use `--lines` to compare several parts of a long file in one request. To inspect where shipping comes from and how it enters the order total, try the bundled example.

```sh
nymcode read shop/pricing.py --base examples/checkout --lines 1,6-7 --json
```

With the same project open in chat, grant `/read shop/pricing.py` and use `/view shop/pricing.py:1,6-7`. The same selector works on an already selected private revision. A grouped view ends after the requested ranges. For contiguous pages use `/view PATH` and `/more`.

- Select one to eight nonoverlapping ranges in a file. Each contains 1–200 complete lines. Use positive decimal line numbers with no leading zero. The bounds are inclusive and start at one. Keep `--offset` and `--line` for individual pages.
- The shared limit on source bytes is 12 KiB by default, including the original line endings. The CLI accepts `--bytes` from 4 to 32,768. A single oversized result withholds every excerpt and returns exit 3. A missing line returns exit 5. A final newline does not create another line. An empty file permits an empty first line.
- The JSON terminal event contains `result.ranges` in request order. Each member has `path`, `start`, `end`, zero-based `offset`, exclusive `next_offset` and exact `text`. The offsets refer to UTF-8 source bytes. There is one `result.revision` for the complete file. Pin it on another read with `--expected-revision`.
- The live reader screens the complete file and reopens it for an independent comparison before returning any excerpts. It retains just the bounded selections between passes. A changed tail invalidates the read, even if every excerpt matches.

The [alpha.9 read trial](../evidence/alpha9/files/README.md#eight-excerpts-from-32-mib) requested eight excerpts totaling 2,048 bytes from a 32 MiB file. Across 100 warm-cache rounds on Linux x86-64, the median was 75.949 ms for a fresh NymCode process with screening and recheck, 136.778 ms for sed through warm Codex and 63.808 ms for direct sed. A separate trial measured median peak RSS of 3,020 KiB for NymCode alpha.9 and 3,192 KiB for alpha.8. It measured no Codex or sed memory.

See the [earlier range timings](../evidence/development/range-reads.md) and [large-file development trials](../evidence/development/large-file/README.md) for the reader experiments.

## Keep a revision across reads

Use the entire lowercase 64-character `revision` returned in JSON as an opaque value. Pass it unchanged to `--expected-revision` when repeating a read or search. A shortened terminal label is for display only. A fresh command rechecks the selected file even when the revision matches.

For one live file of at least 1 MiB, a new read or search returns `revision_scheme` set to `bolt.live-file/2`. If your client supplies a matching older revision for that same file, NymCode returns the original ID and `bolt.live-scan/1`. Comparing an old ID can take longer because the second pass checks both formats. A changed file fails the comparison. To adopt the new format, start a fresh observation and review it before relying on the new revision.

This change leaves smaller inputs, directory searches, name listings, private changes and saved receipts on their existing formats. A live read can show a large file that exceeds the private edit limit. Reading it grants no editing authority.

## Continue through a large file

Select one live file with `/read PATH` or a single code directory with `/context DIR`. Use `/view PATH` and then `/more`. Each page is at most 12 KiB and ends at a complete UTF-8 character. The first page requires two observations. NymCode keeps the next byte offset, path, approved policy identity and complete revision in this terminal. The cursor holds no file contents.

A continuation consumes that cursor. NymCode checks the current grant, reopens and screens the entire file, and compares its fresh identity, mode and full contents with the previous observation. It checks access again before displaying the next page. A change beyond the requested text can block the result. A failed continuation, selection change, task, branch switch or `/forget` discards the cursor. Start a fresh `/view` to continue.

The [paired terminal measurements](../evidence/development/terminal-pages.md) cover all three pages, read volume and memory. Standalone commands, including `nymcode read --expected-revision`, still perform both passes. Directory listings, retained private revisions and multi-file selections have separate checks. These live reads cannot establish a simultaneous snapshot of a changing project.

## Pick files for the agent

Start locally, then narrow the selection before giving the agent a task. The directory can exceed the agent's input limit.

```text
/context src
/glob *.ts
/find checkoutPrice
/pick matches
/show
/ask What happens to shipping when the coupon expires?
```

With `/pick matches`, NymCode proposes one opening range for each distinct matching line. If two literals occur on the same line, it appears once. The preview follows term order, then file and byte order within each term. Use `/find-all ["checkoutPrice","shippingRate"]` to find a definition and a caller together.

Every term must match, all matches must be visible and the result must fit eight distinct lines. The terminal keeps just those locations and the search identity for this selection. It rechecks the entire filtered tree against that identity before previewing the files. Changing a nonmatching file in scope, adding a new caller, or changing a selected line cancels the pick. A failed attempt leaves the existing grants in place. Run a fresh search before trying `/pick matches` again. A file listing, a private lookup or a partial result cannot serve as the search.

Use `/pick src/cart.ts:47-64` to include surrounding context or choose a subset yourself. For a question spanning a call and its definition, use `/pick src/cart.ts:47-64,src/tax.ts:9-14,src/cart.ts:80` in place of the single-file pick. This shows the three excerpts in the requested order. Both files stay available for later reads. Selecting them sends nothing to a provider.

- Use `/pick src/cart.ts,src/tax.ts` to preview the first 100 lines of each file, stopping at the end of shorter files. Select up to eight distinct paths. The openings together must fit within 12 KiB. A single plain path can show a shorter preview if it hits that limit.
- To select exact lines, give up to eight comma-separated `PATH:LINE` or `PATH:START-END` selections. Give line numbers for every member. Use nonoverlapping ranges, at most 200 lines each and 12 KiB total.
- Every path must match the same directory and glob selection. Repeating a path adds another view with the same permission and a single whole-file pin.
- The preview lists the access each file keeps. A successful pick drops the tree and glob grants. The agent can request other lines within the selected files. Configured checks and any other inputs you explicitly add still apply. Use `/show` and `/checks` to review the selection.

Start with `/scope` to preserve permission for private edits in that directory. A narrowed read-only grant stays read-only. Tests and protected files stay read-only in either case. Picking requires one live tree. Use `/base` to leave a private branch first. A pending different focus, follow-up or tree pin can block narrowing. An error leaves the old selection in place.

The selected files must fit the agent's 128 KiB per-file and 384 KiB total allowances. The next task checks each file's identity and full contents, including bytes outside the preview. A change to any of them blocks the task before inference. A pick captures a fresh view of those files. A question about all callers still needs the full relevant tree. Use `/clear` to release the selection, pins made in chat and configured checks. To withdraw just the chat pins, use `/require clear`. Startup requirements still apply.

The [offline terminal run](../evidence/development/interactive.md) records the exact selected filenames, lines and prompt sizes observed by a local fixture.

## Ask several local questions together

When the terms are independent, submit up to four distinct literals in one interactive command. For example, after selecting a project tree with `/context .`, enter the following.

```text
/find-all ["calculateTax(", "vatRate", "export class Invoice"]
```

In the editor, you can also type `/find calculateTax(`, add another line with Ctrl+J, type `vatRate` and press Enter once. Each line is a literal. The JSON form preserves leading and trailing spaces and works in plain mode. A single-line `/find` always treats its argument as literal text, including brackets. Each term is at most 160 UTF-8 bytes and must fit on one line.

The live scanner reads the selected files once per required pass for the whole group. Counts use non-overlapping matches within each literal. Different literals can overlap. Each term keeps its own count and first eight locations. A bad term or an unsafe input withholds the entire answer. Grouped searches also work on several selected files or the current private candidate. A private view cannot become a live scan requirement.

These searches stay local. `/require` pins the full live selection for subsequent tasks. To send initial searches to the agent on the next turn, use `/focus-query` separately for each term.

The [alpha.9 search study](../evidence/alpha9/files/README.md#four-literal-queries) used 100 randomized warm-cache rounds per workload. Grouping had a lower median than four separate NymCode searches on all six. On one 32 MiB file, the median was 74.937 ms in a warm NymCode terminal and 127.869 ms for four-worker ripgrep through warm Codex. Across **8,192 files totaling 4 MiB**, NymCode took 223.153 ms, Codex took 151.907 ms and direct four-worker ripgrep took 62.817 ms. NymCode finished before Codex in 14 of 100 rounds. Startup and selection were excluded. The [earlier experiment](../evidence/development/grouped-search.md) used a different build.

## Repeat a local lookup

In one terminal, run `/find shipping` followed by `/find voucher` in the same directory, or alternate `/find` and `/view` on a single file. NymCode keeps the last successful live content revision and its policy in memory. Each lookup searches or extracts its own results from a complete new read, including screening all selected bytes. If that read matches the previous revision for the same selection, it supplies the second observation. No old text or search hits are copied into the answer.

If the source changed, an independent request makes a second fresh pass. A continuation with `/more` instead stops on a mismatch. Changing grants, switching branches, starting a task, a failed lookup or `/forget` clears the comparison. An explicitly required revision still applies until cleared. A list of names, a supplied revision string and a private branch cannot shorten a content scan.

The [600 paired terminal trials](../evidence/development/terminal-lookups.md) include the 128 KiB slowdown, timings for repeated queries, and checks on the volume of data read.

## Start with a known symbol or message

When a traceback or issue gives you a literal but no reliable path, add `--focus-query TEXT` to an investigation or repair. Repeat it for up to four distinct terms. For example, the checkout project has two pieces of code involved in computing a total.

```sh
nymcode ask "How does shipping affect the total?" --base examples/checkout --context shop \
  --focus-query 'shipping' --focus-query 'voucher'
```

In the terminal, use `/focus-query shipping` and `/focus-query voucher` before the next task. Use `/focus-query` alone to clear the selection. The terms apply to one submission, including a failed dispatch. `/forget` and `/clear` discard them. Use `/find` for local-only inspection. **A preselected search sends the terms and permitted matching excerpts to the selected provider with your goal.**

The selected files and glob filters determine the search scope. A term is case-sensitive, single-line and 1–160 UTF-8 bytes. A validated batch returns separate counts, hits and truncation for each term. Exactly one match can supply a short line and an editable handle if that path already allows edits. A miss covers the entire selection. An unrelated directory, a missing file outside the selection or a spelling variant could still contain the behavior. A private edit invalidates previous scope-wide search results.

The ordinary checks, decision limits and billing rules still apply. The opening search runs after any required baseline and private restoration. Use it instead of `--focus` or `--follow`. The optional `nymcode_start` input `focus_queries` takes an array of terms. A malformed group issues no partial handles. The plan displays the term count. Task metadata uses a digest, while the connected client can see the actual requested search and results.

In a [scripted direct repair](../evidence/development/focus-query.json) of a TypeScript label, four separate searches required five requests (40,030 body bytes). Grouping the four terms required two requests (15,937 bytes). Preselecting those terms required one (9,046 bytes). All three paths produced the same private revision, host-side grade and preserved adjacent line. This offline experiment held the decisions fixed and used a synthetic service. It cannot predict live model quality, latency, tokens or subscription use.

## Start with known files

When you know the files but do not yet have line numbers, supply one comma-separated list of approved paths. This repair starts with the pricing calculation and the delivery rule. Only the pricing file is editable.

```sh
nymcode fix "Apply vouchers to merchandise only" --base examples/checkout \
  --file shop/pricing.py --read shop/shipping.py \
  --focus 'shop/pricing.py,shop/shipping.py' --test tests/test_checkout.py
```

The default model route can consume subscription quota. The [offline comparison](../evidence/development/opening-files.json) used a scripted test peer for the direct ChatGPT protocol. Reading the files separately took three requests and 21,792 bytes across the request bodies. Starting with both paths took one request and 7,649 bytes. Naming both exact line ranges had the same cost in bytes. Every run used a fresh baseline and candidate guest, produced the same private patch, passed all four Python tests and replayed the same receipt on review. The [driver](../scripts/check_opening_files.py) uses a fixed decision script. Actual model behavior, tokens, billing and latency remain unknown.

- Choose up to eight distinct files. Every path is relative to the project root and must already be granted. Keep spaces inside filenames and omit spaces around commas.
- A group includes the first 100 lines per file or all lines of a shorter file in the order supplied. The combined excerpts must fit in 12 KiB. If any member would be cut short by the byte limit, the group returns no excerpts. Select fewer paths or exact ranges.
- In chat, use `/focus shop/pricing.py,shop/shipping.py` to keep the current grants. Use `/pick shop/pricing.py,shop/shipping.py` to narrow an approved tree and pin both files. The attached `nymcode_start` tool accepts the same list in `focus`. No form extends the current grant.
- Opening lines govern the first observation. A change anywhere in a selected file can still invalidate the result.

## Start at known lines

A traceback or a review comment can already identify the relevant lines. Select the files first, then pass the locations as one argument. This example asks about two matching parts of the checkout example.

```sh
nymcode ask "Can a voucher cover shipping?" --base examples/checkout \
  --context shop --focus 'shop/pricing.py:4-7,shop/shipping.py:1-7'
```

In chat, use `/focus shop/pricing.py:7,shop/shipping.py:4-7` before submitting your request. See the selection with `/show`. Use `/focus` alone to clear it. The MCP `nymcode_start` field `focus` takes the same string. The source grants still control what the model can read and change.

- Use `--focus shop/pricing.py,shop/shipping.py` to open the first 100 lines of both files. Short files end at the last available line. Up to eight distinct files can share the 12 KiB limit. If the group exceeds it, select fewer files or specify exact ranges. A single plain path may show fewer lines at the byte limit. A single `PATH:LINE` supplies exactly one line.
- For an exact group, separate up to eight `PATH:LINE` or `PATH:START-END` items with commas. Give line numbers for every member. Include the full project-relative path each time. Use positive decimal line numbers without leading zeros. Both endpoints count. Limit each range to 200 lines and the whole group to 12 KiB.
- The response has the same current span handles as an ordinary inspection. A group keeps input order. A missing line, overlap or oversized group prevents the entire observation. A fresh task validates the requested line bounds before launching its first guest. After a private restore, NymCode reads the restored revision.
- A selection narrows the opening observation only. The agent can still inspect the rest of its approved scope in later decisions. Use `--follow` separately to reopen actual citations.

In a [scripted TypeScript repair](../evidence/development/repair-focus.json) over the direct ChatGPT protocol, three exact reads and an edit took four requests with 29,614 bytes of combined JSON request bodies. Grouping the reads used two requests and 14,719 bytes. Specifying those same lines in `--focus` used one request and 7,828 bytes. The resulting revision and all three checks agreed. The last route assumes the operator already knew the locations. This counts protocol bytes on a local fixture. Live tokens, reasoning, billing and latency were unmeasured.

## Work in a large directory

Use `--glob` with `--context` or `--scope` to narrow code trees before reading file contents. Quote patterns in the shell. Paths are relative to `--base`, even if you selected a subdirectory. Here the search and repair both select the same view of the included example.

```sh
nymcode search --base examples/checkout --context shop --glob 'shop/**/pric*.py' invoice_total --json
nymcode --json ask "Where is the voucher deducted?" --base examples/checkout \
  --context shop --glob 'shop/**/pric*.py' --provider session --expect-tree shop=REVISION
```

Replace `REVISION` with the full `result.revision` from the search. To use the same selection in a private repair, pass the matching `--scope`, `--glob` and `--expect-tree` with the acceptance contract. In chat type `/context shop`, then `/glob shop/**/pric*.py`, `/find invoice_total` and `/require`. No shell quotes are needed in chat. `/clear` resets the selection and its filters.

- Use a basename like `*.ts` anywhere in the tree or a project-relative path with `/`. Matching is case-sensitive. `*` matches any part of one name, `?` matches one portable character and `**` as a whole component matches zero or more path components.
- Repeat up to eight distinct patterns. A file matching any pattern qualifies. Negative patterns, character classes, hidden paths, parent components and backslashes are unsupported. The default excluded directories, path rules and read-only protections still apply. Links, special files and nested repositories can block the operation even if their contents would not match.
- Explicitly named files and required test files remain selected. Unselected code bodies are never searched or sent to the model. An absence claim covers only the selected inputs. The scan binds the filter set itself, so changing a pattern can make the scan stale even with the same hits.
- A filtered task can walk up to 65,536 entries and 2,048 folders, with a 512 KiB directory-record allowance. It still accepts at most 64 files, 128 KiB per file and 384 KiB in total. Directory identities, selected membership and omission counts are rechecked. Changing only the contents of an unselected file does not invalidate an answer. Use exact file grants for the least directory work.

## Reuse an exact span

Once an inspection returns `s1`, use `handle` alone to reopen exactly those bytes. The operation rechecks the active selection and revision. It counts as a repeated read and consumes one decision. It cannot resurrect an old edit handle after a private change. Handles issued by a whole-file group use the same paged file response and transport limits when recalled.

```json
{"op":"inspect","handle":"s1"}
```

During a change task the entire span can serve as the preimage, including its original line ending. This example replaces a one-line span while preserving the final LF.

```json
{"op":"change","base":"r0","edits":[{"span":"s1","replace":"export const label = \"Gray\";\n"}]}
```

To edit only part of a span, use `span`, `old` and `new` together instead. Both forms may appear in one batch when their intervals are disjoint. An unknown, stale, ambiguous, overlapping or unchanged edit rejects the entire batch before checks. Neither form authorizes additional files or host writes.

## Find a specific line

Begin with an approved read-only selection. This example uses the included Python fixture from the repository root. The controlling client sends each JSON object on a separate line after `decision_required`.

```sh
nymcode --json ask "Where is the total calculated?" --provider session \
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

## Read known lines together

When the line numbers are known, the agent can inspect multiple files or several disjoint parts of one file in one decision. Both investigations and repairs support this form. The example reads the two related functions from the checkout project.

```json
{"op":"inspect","ranges":[{"path":"shop/pricing.py","start":4,"end":7},{"path":"shop/shipping.py","start":4,"end":7}]}
```

Use 2–8 ranges in the requested order. Every range needs explicit inclusive bounds from line 1 onward, a maximum of 200 lines, and an approved path. The complete group must fit 12 KiB. A missing last line, unapproved path, overlap or size error rejects the entire group before NymCode issues any handles. When the end is unknown, request a single page first.

Each `result.ranges` entry includes exact text, line numbers, an edit flag and a revision-bound `span`. Read-only spans can supply citations. Use only editable spans for a change. Reordering old spans counts as a repeated read. After a private edit, NymCode drops ranges from changed files and reissues the others with current handles in the next model context. The `omitted_stale` count records how many were removed. Attached clients must get fresh handles after a change.

## Search for several independent names

When all the names are known up front, use one `inspect` with 2–4 distinct, single-line literals. On MCP, omit `op` and pass the remaining arguments to `nymcode_inspect`.

```json
{"op":"inspect","queries":["def invoice_total","def delivery_fee"],"include_line":true}
```

The grouped form searches all selected files. Do not add `path`, `files`, `query` or line numbers. Each item in `result.results` has its own `query`, count, first 24 hits and optional citation in the request order. A missing match is a separate result. The same span can serve two literals on one line. Cite only returned handles.

NymCode validates the group before searching. It checks the approved snapshot once for this action and runs the usual literal matcher for each query. When a second query depends on what the first one found, wait for the first result. Reordering old queries supplies no new evidence.

## Retrieve complete files

For a grouped read, send only `op` and `files`. This example uses the same selection in a fresh investigation. On MCP, use `nymcode_inspect` with just the `files` argument.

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

The examples above show the attached JSON protocol. The same grouped searches work in `ask`, `fix` and `run`. Direct ChatGPT, Bedrock, the local model and the optional CLI adapter use a strict shape with both `queries` and `include_line`. Single-literal searches through those routes include a unique short line automatically. For each literal in a group, a model receives at most 8 KiB of encoded hit previews. A shortened preview sets `truncated`. Counts and citations remain independent. The attached protocol retains up to 24 hits per term.

## Edit from an exact search result

An attached repair can inspect the target and its neighbor in one decision. If the first result includes an editable `citation` with the expected text, use its actual base and handle in the next decision.

```jsonl
{"op":"inspect","queries":["Grey","saved = 42"],"include_line":true}
{"op":"change","base":"r0","edits":[{"span":"s1","old":"Grey","new":"Gray"}]}
```

Always inspect a range if the exact line is absent or lacks context. A search excerpt alone grants no edit. The receipt tracks each search against the entire selected revision, including negative results, and each inspected line against its own file. Editable handles expire on the next private revision. A read-only reference stays read-only. Read about [direct sign-in](CHATGPT.md) and [attached sessions](CODEX.md) for account and permission boundaries.

The [offline protocol fixture](../scripts/check_search_repairs.py) performed the same checked TypeScript repair with [five separate requests and two grouped requests](../evidence/development/repair-search.json). This includes one edit request in each run. Request bodies totaled 37,255 and 14,827 UTF-8 bytes respectively. The fixture also checks dense result limits and a cited explanation after the edit. It uses a scripted loopback peer and synthetic account. These numbers measure request bodies, with no live model, billing or latency comparison.

A [second recording with the range schema](../evidence/development/repair-ranges.json) compared three known line requests and a change with one range request and the same change. The serial run sent four requests and 29,642 request-body bytes. The grouped run sent two requests and 14,733 bytes. Both produced the identical private revision and passed the same three text checks. A separate explanation round verified that two stale line observations disappeared and the unchanged read-only range got a fresh handle.

The larger schema and instructions also added 562 bytes per request to the established literal-search fixture. Grouped literal search grew to 15,951 bytes. Use the range form when the exact locations are known and independent. These scripted exchanges measure request count and UTF-8 body size. Model quality, elapsed inference time and charges remain unmeasured.

## Run the short diagnostic without a client

On Linux with Python 3.11+, run `./compare.sh` from the package or source root. It measures NymCode alone even if another CLI is installed. The explicit `--local` flag does the same thing.

The three measured cycles check a single citation, four grouped citations, nine files and one 128 KiB file. Each run replays the saved receipt and checks the requested bytes. Process time includes source selection, checks and shutdown. Tool time starts after the selected files are ready. The separate review subprocess is outside both intervals.

The launcher checks `./nymcode`, `bin/<platform>/nymcode` and `target/release/nymcode` in order, relative to the script. It prints the selected executable and ignores old releases in `dist/`. For a source checkout, run `cargo build --locked --release` first. With coreutils `timeout`, short live runs of one to three cycles have a 15-second deadline plus two seconds for shutdown. Use `./compare.sh --cycles 100` for a longer series. The drivers keep their individual operation deadlines. A missing final `end` record means the report is incomplete.

## Replay the packaged five-CLI comparison

Run `./compare.sh --recorded` with Python 3.11+ on Linux from the complete alpha.12 source or developer package. It checks the [alpha.12 trials](CLI_LAB12.md) for NymCode, Codex, Antigravity, Claude Code and Pi before printing a table. No installed CLI or account is required. For earlier studies use `--recorded-alpha11`, `--recorded-alpha10`, `--recorded-alpha9`, `--recorded-alpha8` or `--recorded-alpha7`. Missing or mismatched reports stop replay.

Use `python3 -EsB scripts/report_files10.py --alpha12` for the separate search, excerpt and peak memory results. Add `--json` for machine-readable output. Neither replay runs a benchmark.

Each time column reports p50 and p95. A sign-in screen and an editor allow different actions. Claude Code reached an offline warning. The read and edit tasks used scripted providers. Antigravity had no matching tested offline route for those tasks. Artifact time includes collection of the result after exit, including NymCode’s private patch export. First-screen PSS comes from a separate session. It accounts for shared memory across the CLI and observed helpers. Missing samples appear as a count without percentiles. The `--help` figure is the median process peak, which can include the largest reaped child. Neither measure establishes peak memory during a coding session.

## Compare with the Codex CLI

Use a trusted Linux binary package or a local release build, a native Codex CLI, ripgrep, Python 3.11+ and a working read-only Codex command sandbox. The lab uses procfs and cgroup v2. Run this from the extracted package directory.

```sh
./compare.sh --codex
```

The default uses three measured cycles per workload after a warm-up. It reuses one empty-profile Codex app-server and creates a new NymCode task and state directory per trial. It prints results as each workload finishes and saves JSON Lines in a new owner-only directory under `$HOME`. An incomplete file without the final `end` record has no verdict. The driver measures generated source files only. It does not run a project, start a test VM, load your Codex home or request model inference.

```sh
./compare.sh --codex --cycles 100
```

At 100 cycles or more the driver hashes every executable before and after the trial. A short diagnostic checks file metadata and version only. To compare two releases with the same grouped file API, use the paired driver. `PREVIOUS` points to alpha.5 and `NYMCODE` to alpha.6. Use private fixture permissions to reproduce the recorded revisions.

```sh
umask 077
lab=$(mktemp -d "$HOME/nymcode-files.XXXXXXXX")
export TMPDIR="$lab"
python3 -EsB scripts/compare_releases.py "$PREVIOUS" "$NYMCODE" --out "$lab/paired.jsonl"
python3 -EsB scripts/bench_queries.py "$NYMCODE" --out "$lab/queries.jsonl"
```

Both scripts default to three cycles. Use `--cycles 100` for a longer series. The first compares local tasks including repair and receipt delivery. The second compares separate NymCode lookups, one grouped NymCode request and one fixed multi-pattern ripgrep command through Codex. The legacy `compare_codex.py --previous` path uses alpha.4's older read protocol.

For an interactive client, measure calls in one open Codex app-server. Each trial still gets a new ephemeral thread, a fresh NymCode task, independent review and a thread unsubscribe. The focus trial checks the same one-edit repair with and without the initial excerpt. These scripts send no model requests.

```sh
python3 -EsB scripts/bench_client.py "$NYMCODE" --case search --out "$lab/client-search.jsonl"
python3 -EsB scripts/bench_client.py "$NYMCODE" --case read --out "$lab/client-read.jsonl"
python3 -EsB scripts/bench_client.py "$NYMCODE" --case focus --out "$lab/client-focus.jsonl"
```

For a comparison that includes client restarts, run the separate paired trial below. `NYMCODE` is the path to the trusted Linux executable. Each iteration uses a fresh client and temporary profile. Both read paths share that client and the same synthetic inputs. The default runs two cycles. Use `--cycles 100` for the longer series.

```sh
python3 -EsB scripts/measure_attached.py "$NYMCODE" --out new-attached-pairs.jsonl
```

The paired driver records each observed child exit and returns a nonzero status after the series if it saw abnormal termination. Read `abnormal_exit_trials` in the final record. The direct transport comparison uses the same ten files and checks full receipt equality without a Codex process.

```sh
python3 -EsB scripts/measure_transports.py "$NYMCODE" --cycles 100 --out new-transports.jsonl
```

[Alpha.9 file measurements](../evidence/alpha9/files/README.md) · [Alpha.8 file measurements](../evidence/alpha8/files/README.md) · [Alpha.7 file measurements](../evidence/alpha7/files/README.md) · [Alpha.6 results and limitations](../evidence/alpha6/RESULTS.md) · [Earlier file experiments](SEARCH.md) · [Release LLVM IR](LLVM.md)

### Isolate startup and controller memory

The discovery experiment changes only the order and scope of tool inventory. The control discovers tools globally before opening the ephemeral thread. The second opens that thread first and supplies its ID to `mcpServerStatus/list` so Codex can reuse the connection. It pairs the same file operations and requires all ten citations to survive review. Check the recorded child statuses even if the answer matches. The default is two measured pairs. A full run starts 202 local app-server processes, including warm-ups.

```sh
python3 -EsB scripts/bench_connection.py "$NYMCODE" --cycles 100 --out connection.jsonl
```

For memory attribution, supply the previous and current NymCode executables. This experiment runs without Codex and reads Linux `smaps_rollup` while each fresh NymCode process waits for the first decision and again after returning one line. The previous and current controllers must find and cite the same bytes. Timings from instrumented reads are discarded.

```sh
python3 -EsB scripts/bench_residency.py "$PREVIOUS" "$NYMCODE" --cycles 100 --out residency.jsonl
```

See the [paired full scan experiment](../evidence/development/word-blocks.md) for the screening change, repeated small-command trials, raw samples and interpretation limits. To repeat the terminal memory exercise, see [repeated reads](RUNTIME.md#repeated-large-reads-on-linux).

## Search a larger working tree

Run the Linux driver from the project root. Supply the release binary to measure. Omit `--codex` for a local ripgrep comparison.

```sh
python3 scripts/bench_tree.py ./nymcode --files 1024 --width 512 --cycles 3 \
    --codex "$(command -v codex)" --out tree.jsonl
python3 -EsB scripts/audit_reader.py tree.jsonl
```

The `bolt.tree-search/2` log records all seven expected locations on each trial. The offline audit derives these locations independently from the generated file layout. It checks trial order, source revisions, counters when enabled, scope, completeness and the summary percentiles. It cannot authenticate the machine or detect coordinated edits to a complete log. Earlier version 1 logs did not retain the individual match locations.

The driver writes only synthetic Python and TypeScript files to a temporary project. It runs one search for eight independent literals, with seven unique hits and one absence. The caller checks each returned path, line, match count and byte offset against the generated answers. NymCode starts a fresh process for each `nymcode search` and screens and rechecks all selected bytes. The raw ripgrep arms start a fresh `rg` process with one or four workers. The optional Codex arms run those exact same commands in an already initialized, read-only app server with network access disabled for the command. Its profile is empty. The driver never starts a model turn. It records initial server startup separately.

One warmup precedes the measured pairs. Use `--control /path/to/older/nymcode` to include a second NymCode build and `--cycles 100` for a longer trial on an idle machine. Timing ends when the command response has arrived, before the independent comparison. A report is incomplete unless the last line has a summary and checked end state. Startup, output encodings and authority differ. Direct ripgrep performs a literal lookup without NymCode's complete disclosure and freshness checks. These times cannot establish an agent's end-to-end repair speed.
