# One goal in Bolt

## Trust a project

[ProjectTrust.tla](ProjectTrust.tla) models two ordinary requests across a restart. It checks that a one-time decision cannot survive the restart, buffered input cannot approve a task, and dispatch requires the same folder, destination and policy. A different terminal can revoke saved trust and issue a new grant for the same project. The original request must still stop.

The model treats the binding and generation as opaque identifiers and assumes a reliable private store. It does not model terminal byte parsing or filesystem operations. Run `python3 scripts/check_chat_goal.py /path/to/bh` on Linux to exercise the real input loop, changed model, folder replacement and a second terminal revoking access during an offline provider call.

From the repository root, run the following check with the pinned TLC jar and installed tla-ts package. Both engines explored 776 distinct states in this bounded model. Omitting the generation comparison deliberately fails `Authorized` after six states.

```sh
python3 -EsB - <<'PY'
from pathlib import Path
import os
import sys
sys.path.insert(0,'formal')
import check
m=Path('experiments/terminal/goal/model/ProjectTrust.tla')
src=m.read_text()
for engine,cmd,version in check.engines(Path(os.environ['TLC'])):
    cfg=m.with_suffix('.cfg').read_text()
    print(engine,check.run(cmd,m.stem,src,cfg))
    print(check.run(cmd,m.stem,src.replace('s.ticket = s.generation','TRUE',1),cfg,'Authorized'))
PY
```

## Detailed review

[TaskPreview.tla](TaskPreview.tla) covers the detailed, per-request review used with `--bare` in [interactive startup](../../../../src/chat/start.rs). It starts with a question or change request and no selected files. It ends with an answer, a private patch or a stopped task.

| Transition | Decision |
| --- | --- |
| Choose and capture | The developer approves a bounded local preview with a fresh **y**. The request defaults to ordinary chat. An explicit `/ask` or `/fix` can constrain its outcome. The old **1** and **2** inputs cannot start a preview. A changed or oversized selection stops here. |
| Approve and dispatch | A second fresh input authorizes the displayed request and any selected test. Revalidate the complete preview under current policy. Consume the permission even when revalidation fails. |
| Inspect and act | Bolt reads the approved inputs. Ordinary chat can finish with an answer or request a private edit. A question skips the test runner even with a test selected. Read-only access forbids edits. |
| Baseline and candidate | For ordinary chat the first proposed edit triggers the baseline. An explicit repair checks it up front. The selected test must fail on its expected assertion before the edit. A startup error or missing assertion stops the repair. Only a full independent pass on the exact patch supports verification. |
| Show and review | A missing result or absent test leaves the proposal unverified. A changed revision, cancellation or unresolved effect prevents release as current. A later human decision can record feedback. It cannot change verification or publish the patch. |

The model uses one source, one protected test and one omitted item. A suggested test becomes required only after the second approval. An ambiguous test or unavailable test runner follows the no-test branch when no test was offered. Once selected, a test cannot disappear from the required checks. A detected drift between the prompts blocks dispatch. After approval the driver separately mutates task, intent, project, path, identity, bytes, permissions, inventory, selected test, route and policy. Even a change of file identity that preserves the file bytes invalidates the grant.

The terminal input cases assume a trusted distinction between fresh, buffered and pasted keys. The ticket uses complete object identifiers. The model abstracts byte limits, file inspection, provider identity, guest execution, evidence validation and storage. It assumes those components report their observations accurately. It permits one proposed edit and one later review. The termination property assumes weak fairness. A model check cannot establish that a binary, operating system or provider upholds those assumptions.

## Check the specification

Run from the trusted project root. [The formal guide](../../../../formal/README.md) describes the pinned tools. The static command counts paths and checks the mutation sites. It runs neither checker.

```sh
d=experiments/terminal/goal/model
python3 -ISB "$d/verify.py" --static
python3 -ISB "$d/test_verify.py"
```

The path count predicts 629 generated states, 344 distinct states and depth 11. The driver checks 62 weakened variants and 21 reachable end states. A variant must violate its assigned invariant. A reachability probe adds an invariant denying the desired outcome and requires a counterexample. A parser error, a timeout or a different violated invariant fails the run.

Use a fresh directory for both reports. Point `TLC` at the pinned TLC jar. The driver uses [the standard engine launcher](../../../../formal/check.py) and [the paired report checker](../../../../scripts/audit_formal8.py).

```sh
out=$(mktemp -d)
python3 -ISB "$d/verify.py" > "$out/report.json"
python3 -ISB "$d/verify.py" --tlc-jar "$TLC" > "$out/report-tlc.json"
python3 -ISB "$d/verify.py" --audit "$out"
```

The offline audit checks both engine versions, model and configuration hashes, graph sizes, rule names, witness inventory and agreement on trace lengths. Review the driver and pin both reports when including them in a release. The historical release totals remain separate.
