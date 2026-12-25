----------------------------- MODULE SelectFile -----------------------------
EXTENDS Naturals
\* One terminal pick from a full code tree and the first subsequent task.
\* The member test includes canonical spelling, globs and omitted subtrees.
\* File freshness includes identity, mode and all bytes outside the excerpt.
VARIABLE s

Init ==
    s = [pc |-> "choose", tree |-> "none", file |-> "none",
         capture |-> "none", preview |-> "none", edit |-> FALSE, pinned |-> FALSE,
         scope |-> "original", checks |-> TRUE, current |-> "none", sent |-> FALSE]

Choose ==
    /\ s.pc = "choose"
    /\ \E tree \in {"read","edit","private","mixed"},
          file \in {"code","check","protected","outside","omitted","filtered"} :
       LET single == tree \in {"read","edit"}
           member == file \in {"code","check","protected"}
       IN s' = [s EXCEPT !.tree = tree, !.file = file,
                !.pc = IF single /\ member THEN "capture" ELSE "done"]

Capture ==
    /\ s.pc = "capture"
    /\ \E result \in {"ok","treePin","stale","focus","link","unsafe","large","policy"} :
       LET allowed == result = "ok"
       IN s' = [s EXCEPT !.capture = result,
                !.pc = IF allowed THEN "preview" ELSE "done"]

Preview ==
    /\ s.pc = "preview"
    /\ \E seen \in {"complete","disconnected","cancelled","changed"} :
       LET apply == seen = "complete"
           writable == s.tree = "edit" /\ s.file = "code"
       IN s' = [s EXCEPT !.preview = seen, !.pinned = apply,
                !.scope = IF apply THEN "one" ELSE "original",
                !.edit = apply /\ writable, !.checks = s.checks,
                !.pc = IF apply THEN "task" ELSE "done"]

Task ==
    /\ s.pc = "task"
    /\ \E status \in {"same","differentLine","differentFile","revoked","incomplete","cancelled"} :
       LET open == status = "same"
       IN s' = [s EXCEPT !.current = status, !.sent = open, !.pc = "done"]

Next == Choose \/ Capture \/ Preview \/ Task \/ (s.pc = "done" /\ UNCHANGED s)
Spec == Init /\ [][Next]_s /\ WF_s(Next)

OneTree == (s.pc = "capture") => s.tree \in {"read","edit"}
Member == (s.pc = "capture") => s.file \in {"code","check","protected"}
Input == (s.pc = "preview") => s.capture = "ok"
Visible == s.scope = "one" => s.preview = "complete"
Restricted == s.edit => s.tree = "edit" /\ s.file = "code" /\ s.scope = "one"
Exact == (s.pc = "task") => s.pinned /\ s.scope = "one"
Preserve == s.checks
NoCommit == (s.preview # "complete") => s.scope = "original" /\ ~s.pinned
Dispatch == s.sent => s.current = "same" /\ s.pinned /\ s.scope = "one"
Terminates == <>(s.pc = "done")
============================================================================
