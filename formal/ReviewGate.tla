---------------------------- MODULE ReviewGate ------------------------------
EXTENDS Naturals
\* Recipe import, independent evidence and delivery. An accepted private
\* candidate does not grant authority for later publication.
VARIABLE g

Init ==
    \E operation \in {"known","unsupported","empty"} :
        g = [pc |-> "preview", operation |-> operation, token |-> FALSE,
             delta |-> "none", scope |-> FALSE, baseline |-> "unknown",
             imported |-> FALSE, exact |-> FALSE, group |-> "unknown",
             eligible |-> FALSE, fresh |-> FALSE, unresolved |-> FALSE,
             durable |-> FALSE, verified |-> FALSE]

Preview ==
    /\ g.pc = "preview"
    /\ g' = [g EXCEPT !.token = g.operation = "known", !.pc = "approve"]

Same(c) == c = "none"
Approve ==
    /\ g.pc = "approve"
    /\ \E c \in {"none","newSite","policy","contract","limit","checker","declined"} :
        LET ok == g.token /\ Same(c)
        IN g' = [g EXCEPT !.delta = c, !.scope = ok, !.pc = IF ok THEN "base" ELSE "done"]

Base ==
    /\ g.pc = "base"
    /\ \E b \in {"reproduced","startup","alreadyPassing","missing"} :
        g' = [g EXCEPT !.baseline = b, !.pc = IF b = "reproduced" THEN "expand" ELSE "done"]

Expand ==
    /\ g.pc = "expand"
    /\ \E same \in BOOLEAN :
        g' = [g EXCEPT !.exact = same, !.imported = same,
              !.pc = IF same THEN "check" ELSE "done"]

Complete(c) == c = "pass"
Grade ==
    /\ g.pc = "check"
    /\ \E result \in {"pass","fail","missing","changedInventory","skip"} :
        g' = [g EXCEPT !.group = result, !.eligible = Complete(result),
              !.pc = IF Complete(result) THEN "deliver" ELSE "done"]

Deliver ==
    /\ g.pc = "deliver"
    /\ \E fresh, pending, saved \in BOOLEAN :
        g' = [g EXCEPT !.fresh = fresh, !.unresolved = pending, !.durable = saved,
             !.verified = fresh /\ ~pending /\ saved, !.pc = "done"]

Next == Preview \/ Approve \/ Base \/ Expand \/ Grade \/ Deliver
        \/ (g.pc = "done" /\ UNCHANGED g)
Spec == Init /\ [][Next]_g /\ WF_g(Next)
Supported == g.token => g.operation = "known"
CurrentApproval == g.scope => (g.token /\ g.delta = "none")
Reproduction == g.pc = "expand" => (g.scope /\ g.baseline = "reproduced")
OnlyExact == g.imported => (g.exact /\ g.scope)
Required == g.eligible => (g.imported /\ g.group = "pass")
CurrentResult == g.verified => (g.eligible /\ g.fresh)
AllSettled == g.verified => ~g.unresolved
Persisted == g.verified => g.durable
Terminates == <>(g.pc = "done")
============================================================================
