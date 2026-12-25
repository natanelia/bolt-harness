---------------------------- MODULE ReviewNote ------------------------------
EXTENDS Naturals
\* One chat decision. Model a reader at every state. File identity,
\* exclusive create, key provenance and each successful sync are abstract.
\* The failed-save path assumes a successful withdrawal. Losing the
\* writer after the closing delimiter may leave the intended note visible.
VARIABLE v

Init ==
    \E initial \in {"verified","failed"} :
       v = [pc |-> "open", original |-> initial, verdict |-> initial, grant |-> FALSE,
            choice |-> "none", basis |-> "none", shown |-> "none", answer |-> "none",
            prepared |-> "none", fresh |-> "none", finish |-> "none",
            locked |-> FALSE, note |-> "none", announced |-> FALSE]

Open ==
    /\ v.pc = "open"
    /\ \E basis \in {"current","foreign","missing","stale","denied","already","effect"} :
       LET ready == basis = "current"
       IN v' = [v EXCEPT !.basis = basis, !.pc = IF ready THEN "display" ELSE "done"]

Display ==
    /\ v.pc = "display"
    /\ \E choice \in {"accept","reject","revise"}, result \in {"all","partial","disconnect"} :
       LET seen == result = "all"
       IN v' = [v EXCEPT !.choice = choice, !.shown = result,
                !.pc = IF seen THEN "challenge" ELSE "done"]

Challenge ==
    /\ v.pc = "challenge"
    /\ \E key \in {"fresh","pasted","queued","old","wrong","expired","cancelled"} :
       LET valid == key = "fresh"
       IN v' = [v EXCEPT !.answer = key, !.pc = IF valid THEN "prepare" ELSE "done"]

Prepare ==
    /\ v.pc = "prepare"
    /\ \E status \in {"synced","competing","full","file","directory","readback","crash"} :
       LET ok == status = "synced"
       IN v' = [v EXCEPT !.prepared = status, !.locked = ok,
                !.note = IF ok \/ status = "crash" THEN "partial" ELSE "none",
                !.pc = IF ok THEN "validate" ELSE "done"]

Validate ==
    /\ v.pc = "validate"
    /\ \E now \in {"same","receipt","source","contract","policy","cancelled","deadline"} :
       LET publish == now = "same"
       IN v' = [v EXCEPT !.fresh = now, !.locked = publish,
                !.note = IF publish THEN v.choice ELSE "none",
                !.pc = IF publish THEN "sync" ELSE "done"]

Sync ==
    /\ v.pc = "sync"
    /\ \E result \in {"synced","write","disk","readback","lostAck"} :
       LET delivered == result = "synced"
           saved == delivered \/ result = "lostAck"
       IN v' = [v EXCEPT !.finish = result, !.locked = FALSE,
                !.note = IF saved THEN v.note ELSE "none", !.announced = delivered,
                !.grant = FALSE, !.verdict = v.verdict, !.pc = "done"]

Next == Open \/ Display \/ Challenge \/ Prepare \/ Validate \/ Sync \/ (v.pc = "done" /\ UNCHANGED v)
Spec == Init /\ [][Next]_v /\ WF_v(Next)
Visible == ~v.locked /\ v.note \in {"accept","revise","reject"}
Current == v.pc = "display" => v.basis = "current"
Complete == v.pc = "challenge" => v.shown = "all"
Explicit == v.pc = "prepare" => v.answer = "fresh"
Prepared == v.pc = "validate" => v.prepared = "synced"
Fresh == v.pc = "sync" => v.fresh = "same"
Withheld == Visible => v.pc = "done" /\ v.finish \in {"synced","lostAck"}
Bound == Visible => v.note = v.choice
Acknowledged == v.announced => Visible /\ v.finish = "synced"
NoPromotion == v.verdict = v.original /\ ~v.grant
Terminates == <>(v.pc = "done")
=============================================================================
