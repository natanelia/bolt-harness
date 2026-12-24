----------------------------- MODULE Inverse -------------------------------
EXTENDS Naturals
\* One paired or post-install proposal. "same" includes covered inventory,
\* identity, mode, permissions and contents. No model of actual OS atomicity.
VARIABLE u
Expected(m) == IF m = "pair" THEN "base" ELSE "candidate"
Init ==
    \E mode \in {"pair","undo"} :
        u = [pc |-> "open", mode |-> mode, basis |-> "none", source |-> "none",
             forward |-> FALSE, reverse |-> FALSE, check |-> "none",
             parts |-> 0, barrier |-> "none", sealed |-> FALSE,
             writes |-> 0, verified |-> FALSE]

Open ==
    /\ u.pc = "open"
    /\ \E basis \in {"verified","expired","unresolved","partial","changedContract","denied"} :
        u' = [u EXCEPT !.basis = basis, !.pc = IF basis = "verified" THEN "read" ELSE "done"]

Read ==
    /\ u.pc = "read"
    /\ \E src \in {"base","candidate","neighbor","mode","parent","unexpectedCreation"} :
        u' = [u EXCEPT !.source = src, !.pc = IF src = Expected(u.mode) THEN "reconstruct" ELSE "done"]

Reconstruct ==
    /\ u.pc = "reconstruct"
    /\ \E forward, reverse \in BOOLEAN :
        u' = [u EXCEPT !.forward = forward, !.reverse = reverse,
                       !.pc = IF forward /\ reverse THEN "prepare" ELSE "done"]

Prepare ==
    /\ u.pc = "prepare"
    /\ \E check \in {"same","moved","inside","policy","stale","busy","cancelled"} :
        u' = [u EXCEPT !.check = check, !.pc = IF check = "same" THEN "stage" ELSE "done"]

Size(m) == IF m = "pair" THEN 6 ELSE 3
Stage ==
    /\ u.pc = "stage"
    /\ \E ok \in BOOLEAN :
        LET count == IF ok THEN u.parts + 1 ELSE u.parts
        IN u' = [u EXCEPT !.parts = count,
            !.pc = IF ~ok THEN "done" ELSE IF count = Size(u.mode) THEN "seal" ELSE "stage"]

Seal ==
    /\ u.pc = "seal"
    /\ \E barrier \in {"same","corrupt","destination","mode","stale","policy","cancelled","disk"} :
        u' = [u EXCEPT !.barrier = barrier, !.sealed = barrier = "same", !.pc = "done"]

Next == Open \/ Read \/ Reconstruct \/ Prepare \/ Stage \/ Seal
        \/ (u.pc = "done" /\ UNCHANGED u)
Spec == Init /\ [][Next]_u /\ WF_u(Next)
Current == u.parts > 0 => u.basis = "verified"
Bound == u.parts > 0 => u.source = (IF u.mode = "pair" THEN "base" ELSE "candidate")
RoundTrip == u.parts > 0 => (u.forward /\ u.reverse)
Outside == u.parts > 0 => u.check = "same"
Complete == u.sealed => u.parts = (IF u.mode = "pair" THEN 6 ELSE 3)
Confirmed == u.sealed => u.barrier = "same"
Inert == u.writes = 0 /\ ~u.verified
Terminates == <>(u.pc = "done")
============================================================================
