----------------------------- MODULE LivePage -----------------------------
EXTENDS Naturals
\* A fresh read always compares two complete observations. At most two
\* continuations compare a new screened observation with the trusted one.
\* Equality denotes full bytes, identities, name and mode in the same root.
\* No hash, parser, permission system or filesystem is implemented here.
VARIABLE s

Init ==
    s = [pc |-> "start", source |-> "none", cursor |-> FALSE, seen |-> 0,
         action |-> "none", accepted |-> FALSE, fresh |-> "none",
         equal |-> FALSE, final |-> "none", shown |-> FALSE, count |-> 0]

Start ==
    /\ s.pc = "start"
    /\ \E kind \in {"live","cliPin","private","listing","failed","incomplete"} :
       LET issue == kind = "live"
       IN s' = [s EXCEPT !.source = kind, !.cursor = issue,
                !.seen = IF kind \in {"live","cliPin"} THEN 2 ELSE 0,
                !.pc = "claim"]

Claim ==
    /\ s.pc = "claim"
    /\ \E op \in {"same","newGrant","revoked","policy","path","offset",
                    "filter","task","branch","forget","cancel"} :
       LET ready == s.cursor /\ op = "same"
       IN s' = [s EXCEPT !.action = op, !.accepted = ready, !.cursor = FALSE,
                !.fresh = "none", !.equal = FALSE, !.shown = FALSE, !.final = "none",
                !.pc = IF ready THEN "read" ELSE "done"]

Read ==
    /\ s.pc = "read"
    /\ \E observation \in {"same","tail","prefix","identity","mode","root","lost",
                             "unsafe","badText","changedDuringRead","timeout","cancel"} :
       LET matched == observation = "same"
       IN s' = [s EXCEPT !.fresh = observation, !.equal = matched,
                 !.seen = s.seen + 1, !.pc = IF matched THEN "release" ELSE "done"]

Release ==
    /\ s.pc = "release"
    /\ \E gate \in {"allowed","revoked","cancel","deadline","writeFailure"} :
        LET display == gate = "allowed"
            another == display /\ s.count = 0
        IN s' = [s EXCEPT !.final = gate, !.shown = display, !.cursor = another,
                 !.count = IF display THEN s.count + 1 ELSE s.count,
                 !.pc = IF another THEN "claim" ELSE "done"]

Next == Start \/ Claim \/ Read \/ Release \/ (s.pc = "done" /\ UNCHANGED s)
Spec == Init /\ [][Next]_s /\ WF_s(Next)

Issued == s.cursor => s.source = "live"
Consumed == s.pc \in {"read","release"} => ~s.cursor
Bound == s.accepted => s.source = "live" /\ s.action = "same"
Complete == s.equal => s.fresh = "same"
Current == s.shown => s.accepted /\ s.equal /\ s.final = "allowed"
Charged == s.shown => s.seen = 2 + s.count
NoRetry == s.pc = "done" => ~s.cursor
Terminates == <>(s.pc = "done")
============================================================================
