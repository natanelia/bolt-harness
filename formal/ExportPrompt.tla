----------------------------- MODULE ExportPrompt -----------------------------
EXTENDS Naturals

\* One terminal export. A stale input cannot authorize the reviewed bundle.
\* The terminal is trusted to distinguish a key from a marked/bulk paste.
\* A program that imitates keypresses lies outside this abstraction.
\* The retained directory descriptor and exclusive create are one transition.
\* After exclusive creation, interruption may leave a partial directory.
VARIABLE e

Init ==
    e = [pc |-> "open", eligible |-> "pending", display |-> "none",
         answer |-> "none", fresh |-> "none", create |-> "none",
         grant |-> FALSE, uses |-> 0, files |-> 0, readback |-> "none",
         marker |-> FALSE, shown |-> FALSE]

Open ==
    /\ e.pc = "open"
    /\ \E basis \in {"verified","foreign","denied","failed","occupied","stale"} :
       LET admit == basis = "verified"
       IN e' = [e EXCEPT !.eligible = basis, !.pc = IF admit THEN "display" ELSE "done"]

Display ==
    /\ e.pc = "display"
    /\ \E proof \in {"delivered","disconnected","unflushed","expired"} :
       LET prompt == proof = "delivered"
       IN e' = [e EXCEPT !.display = proof, !.pc = IF prompt THEN "answer" ELSE "done"]

Answer ==
    /\ e.pc = "answer"
    /\ \E input \in {"fresh","pasted","previous","wrong","cancelled","timeout","multiple"} :
       LET accept == input = "fresh"
       IN e' = [e EXCEPT !.answer = input, !.grant = accept,
                !.pc = IF accept THEN "refresh" ELSE "done"]

Refresh ==
    /\ e.pc = "refresh"
    /\ \E state \in {"same","review","receipt","source","policy","deadline","parent"} :
       LET current == state = "same"
       IN e' = [e EXCEPT !.fresh = state, !.grant = e.grant /\ current,
                !.pc = IF current THEN "create" ELSE "done"]

Create ==
    /\ e.pc = "create"
    /\ \E dest \in {"absent","raced","error"} :
       LET start == e.grant /\ dest = "absent"
       IN e' = [e EXCEPT !.create = dest, !.uses = e.uses + 1,
                !.grant = FALSE, !.pc = IF start THEN "write" ELSE "done"]

Write ==
    /\ e.pc = "write"
    /\ \E ok \in BOOLEAN :
       LET total == IF ok THEN e.files + 1 ELSE e.files
           next == IF ~ok THEN "done" ELSE IF total = 2 THEN "check" ELSE "write"
       IN e' = [e EXCEPT !.files = total, !.pc = next]

Check ==
    /\ e.pc = "check"
    /\ \E result \in {"same","incomplete","mixed","revoked","moved","source","sync_error"} :
       LET valid == result = "same"
       IN e' = [e EXCEPT !.readback = result, !.marker = valid,
                !.pc = IF valid THEN "report" ELSE "done"]

Report ==
    /\ e.pc = "report"
    /\ \E attached \in BOOLEAN :
       e' = [e EXCEPT !.shown = attached, !.pc = "done"]

Next == Open \/ Display \/ Answer \/ Refresh \/ Create \/ Write \/ Check \/ Report
        \/ (e.pc = "done" /\ UNCHANGED e)
Spec == Init /\ [][Next]_e /\ WF_e(Next)

Eligible == (e.pc = "display") => e.eligible = "verified"
Displayed == (e.pc = "answer") => e.display = "delivered"
FreshKey == e.grant => e.answer = "fresh"
Rebound == (e.pc = "create") => e.fresh = "same"
Exclusive == (e.pc = "write") => e.create = "absent"
Single == e.uses <= 1 /\ (e.uses > 0 => ~e.grant)
Consumed == (e.pc = "write" \/ e.files > 0) => e.uses = 1
NoGrant == e.pc = "done" => ~e.grant
Complete == (e.pc = "check" \/ e.marker) => e.files = 2
Exact == e.marker => e.readback = "same"
Sealed == e.shown => e.marker
Terminates == <>(e.pc = "done")
============================================================================
