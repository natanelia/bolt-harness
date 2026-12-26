# Which file failed first?

A concurrent reader can reject the same directory as a serial reader and still report the wrong failure. [LeafWindow](LeafWindow.tla) checks one bounded window against a separate serial expression. It distinguishes the failing leaf and whether screening blocked the read or the byte limit stopped it.

## Two counterexamples

In both cases the window begins with `4 GiB − 1 GiB − 512 KiB` already consumed. The per-file ceiling is 1 GiB. The helper can read up to 512 KiB of later files. The dispatch test reserves space for just one unknown earlier file and the helper. A nonempty first leaf forces the caller to join the worker before it has examined the second leaf.

| Earlier leaves in order | First suffix leaf | Serial result | Experimental result |
| --- | --- | --- | --- |
| One valid byte, one invalid byte | Metadata exceeds the per-file limit | Blocked on second earlier leaf | Returning the helper error at the join reports an exhausted suffix |
| 512 KiB of valid text, a 1 GiB file beginning with invalid UTF-8 | One valid byte | The second earlier leaf brings the logical count exactly to 4 GiB. Screening blocks the read. | Delaying the helper error still debits the byte it read. The second earlier leaf now exceeds the cap before screening. |

The first case requires holding a later error until the earlier prefix finishes. The second case also requires enough budget for the entire outstanding prefix. Dropping the charge would hide work already done.

## One sufficient guard

1. Require a trustworthy upper bound on **all** prefix bytes that can still be read. Reserve that bound plus the helper’s complete allowance before dispatch. Keep the existing per-file and aggregate checks. If the reservation cannot fit, take the serial path.
2. Keep the helper’s data and error private until all earlier leaves have been resolved in order. Charge even a failed body read. A spill only inspects metadata and returns the unread body to the serial path.
3. Report the first failure in serial order. A successful result counts each body once.

For the model’s stable inputs, the bound can be the exact prefix sum. Without certified lengths, the conservative bound is the number of outstanding files times the per-file maximum. In the real 4 GiB profile that fallback allows at most three unknown earlier files even with an empty ledger. It would disable a full 1,024-file prefix. This is a correctness constraint to evaluate before choosing parallel reads. A metadata pass costs time. A live size estimate alone cannot supply this guarantee when writers can change files. Use checked arithmetic and stop if the bound cannot be justified at use.

## Scope and replay

The finite instance has a total of 12 units, a per-file ceiling of three and a helper allowance of one. These preserve the boundary inequalities for the two cases, without preserving physical size ratios. Two prefix leaves and one representative suffix leaf stand for a local ordering decision. The first always fits. The second may fail content validation. The suffix can succeed, fail on metadata or screening, or exceed the helper allowance and return to serial processing. The helper can finish before the first prefix read, during prefix processing or just before the join. Only stable inputs are modeled. Cancellation, live mutations, timestamps, cryptographic identity, OS resources, thread startup failure, the rest of the directory and runtime speed remain outside this model.

The [configuration](LeafWindow.cfg) checks six safety invariants and termination under weak fairness. The [driver](verify.py) also checks seven deliberate changes and six reachable witnesses. Each changed model must fail the predicted invariant. Each witness must disprove a claim that its exact terminal state is unreachable. The two faulty policies are modeled only as controls. This research exercise is separate from the release suite.

Run from the Bolt source root with Python 3.11 or later, Node and the pinned `tla-ts` dependency in `formal`. The second command requires Java and the pinned TLC 1.8.0 JAR.

```sh
LAB=experiments/search/leaf-window/model
python3 -ISB "$LAB/verify.py" > "$LAB/report.json"
python3 -ISB "$LAB/verify.py" --tlc-jar /absolute/path/to/tla2tools.jar > "$LAB/report-tlc.json"
```

The guarded base model ran under tla-ts 0.0.24 with 1,569 generated states, 1,241 distinct states and depth eight. [TLC](report-tlc.json) and [tla-ts](report.json) agree on all seven rejected mutations and six reachable examples. These bounded checks describe the candidate algorithm on stable files. They cannot establish that the Rust code is correct under concurrent changes.
