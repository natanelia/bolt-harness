----------------------------- MODULE ScanBinding -----------------------------
EXTENDS Naturals
\* One live investigation followed by an explicit scan requirement.
\* Exact digests are abstract identities, never permissions. A "peer"
\* change covers an added caller anywhere under the selected directory.
\* A changed filter can select the same current files but a different
\* future caller. Treat filter identity as a separate input to the scan.
VARIABLE s
Init ==
    s = [pc |-> "read", tree |-> FALSE, input |-> "none", shown |-> FALSE,
         choice |-> "none", pinned |-> 0, next |-> FALSE,
         change |-> "none", grant |-> FALSE, bound |-> FALSE,
         late |-> "none", started |-> FALSE, sent |-> FALSE]

Read ==
    /\ s.pc = "read"
    /\ \E directory \in BOOLEAN :
       \E view \in {"ok","sensitiveTail","lostBytes","split","revoked","changing","filteredOut"} :
        LET visible == view = "ok"
        IN s' = [s EXCEPT !.tree = directory, !.input = view,
                !.shown = visible, !.pc = IF visible THEN "keep" ELSE "done"]

Keep ==
    /\ s.pc = "keep"
    /\ \E op \in {"live","private","prefix","replacement","more","stalePage","newFilter"} :
        LET accepted == op \in {"live","replacement"} \/ (op = "more" /\ ~s.tree)
            continued == op = "more" /\ ~s.tree
        IN s' = [s EXCEPT !.choice = op, !.next = continued,
                !.pinned = IF accepted THEN 1 ELSE 0,
                !.pc = IF accepted THEN "seal" ELSE "done"]

Seal ==
    /\ s.pc = "seal"
    /\ \E selected \in BOOLEAN :
       \E drift \in {"same","bytes","unseenTail","peer","identity","mode",
                      "root","omitted","fileAsTree","uncertain","filterSet"} :
        LET unchanged == drift = "same" \/ (~s.tree /\ drift \in {"peer","omitted"})
            ready == selected /\ unchanged /\ s.pinned = 1
        IN s' = [s EXCEPT !.change = drift, !.grant = selected, !.bound = ready,
                !.started = ready, !.pc = IF ready THEN "dispatch" ELSE "done"]

Dispatch ==
    /\ s.pc = "dispatch"
    /\ \E check \in {"ok","cancel","changed","revoked","budget"} :
        s' = [s EXCEPT !.late = check, !.sent = check = "ok", !.pc = "done"]

Next == Read \/ Keep \/ Seal \/ Dispatch \/ (s.pc = "done" /\ UNCHANGED s)
Spec == Init /\ [][Next]_s /\ WF_s(Next)
Disclosure == s.shown => s.input = "ok"
Page == s.next => ~s.tree /\ s.choice = "more" /\ s.shown
Requirement == s.pinned # 0 => s.shown /\ s.pinned = 1 /\ s.choice \in {"live","replacement","more"}
Authority == s.started => s.grant /\ s.bound /\ s.pinned = 1
File == s.bound => s.change \in {"same","peer","omitted"}
Absence == (s.bound /\ s.tree) => s.change = "same"
Fresh == s.sent => s.started /\ s.late = "ok"
Terminates == <>(s.pc = "done")
============================================================================
