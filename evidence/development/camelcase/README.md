# A successful repair can still miss related cases

Bolt reproduced [camelcase issue 119](https://github.com/sindresorhus/camelcase/issues/119) in the offline JavaScript guest on v10.0.0. The attached Codex session inspected the boundary loop, edited it once, then cited the retained revision. The patch preserved the capital in the report's decomposed spelling of caféBar. It passed the 22 frozen examples. Additional public upstream examples exposed ten related behaviors outside that contract.

## Original scope

The [source, license, contract and patch](../../../tests/fixtures/camelcase/) are fixed in the repository. The first 22 examples were committed at `fe60ec4` before the run. The patch and [interaction](repair.jsonl) were committed at `8350251` before consulting the upstream fix or tests. The same Codex session saw the report, wrote the first expectations and drove Bolt. No hidden judge or separate human review was involved. The attached client used Bolt's JSON Lines over a pseudo-terminal. The saved actions can replay the decisions, but cannot reproduce the live pauses.

The [trace](explain.jsonl) shows 59.160 seconds through controller delivery. The first candidate became eligible after 50.916 seconds. Three client waits totaled 34.791 seconds, including time spent reading results and issuing actions from this session. Guest stages took 24.315 seconds. The controller's peak PSS sample was 4,352 KiB. QEMU and the guest worker reported 221,216 and 45,076 KiB peak RSS respectively. Do not add them. No downstream inference request was issued by Bolt. Attached inference cost and usage are unavailable. [Review](review.jsonl), [recovery](recover.jsonl) and [export](export.jsonl) are separate operations. No source changed on the host.

## Expanding the contract

I added 10 cases from the release's composition, acronym, digit and locale behavior after the first run. The [draft](../../../tests/fixtures/camelcase/draft.json) incorrectly uppercased the E after the digit in a decomposed spelling of `foo2éBar`. The original v10.0.0 acts as a reference for composed and ASCII spellings. A [five-case control](control-release.jsonl) confirmed that `foo2éBar`, `foo2eBar` and `foo2é-bar` preserve that lowercase letter, while `foo2ébar` becomes `foo2Ébar`. The [revised contract](../../../tests/fixtures/camelcase/extended.json) changes only the expected output of case 26 to preserve this distinction. Every attempt remains available.

| Patch against the same base | Draft score | Revised score | Remaining failures under the revised contract |
| --- | ---: | ---: | --- |
| Attached session | [23/32](draft-codex.jsonl) | [22/32](extended-codex.jsonl) | Marked capitals, digit boundaries, Turkish and Greek case handling |
| [Upstream issue fix](https://github.com/sindresorhus/camelcase/commit/d0ca7964bc995909bc2b8b2ef2d47eb19b0beb29) | [27/32](draft-issue.jsonl) | [28/32](extended-issue.jsonl) | Four Greek locale examples |
| [Release 10.0.1](https://github.com/sindresorhus/camelcase/tree/78cb275991c513b7fc824a4ba8f6a99de021df57) | [31/32](draft-release.jsonl) | [32/32](extended-release.jsonl) | None observed |

Use the release-level result for the expanded behavior. The original patch remains useful to show why a positive verdict requires its contract ID. Extending the test cases after seeing upstream behavior makes these development checks. They cannot support a general coding success rate.

## Reproduce

Run `python3 scripts/test_camelcase.py` to verify the captured evidence offline. The script checks Git blob IDs, the retained revision, the distinct contracts, exact changes to expectations, grades and the durable launcher lifetime.

For a fresh run, use the [checkpoint guest profile](../../../docs/RUNNER.md) and a fresh private state directory. These commands start with repository-relative paths.

```sh
fixture=tests/fixtures/camelcase
bh fix "Preserve word boundaries across combining marks. Explain the change." \
  --json --provider session --task-launcher --explain-change --max-decisions 6 --max-edits 2 \
  --base "$fixture" --file index.js --contract "$fixture/acceptance.json" < "$fixture/actions.jsonl"

bh check --json --task-launcher --base "$fixture" --file index.js \
  --contract "$fixture/extended.json" --patch "$fixture/release.patch"
```

Check `codex.patch` and `issue.patch` the same way. Expect exit 1 on both expanded checks. The exact result is a statement about the 32 examples in this runner. The case imports no additional package and runs none of the project's source on the host.
