----------------------------- MODULE EnginePin -------------------------------
EXTENDS Naturals
\* One physical launch, or one restarted controller inspecting a previously
\* identified container. Exact authorization and the immutable image are
\* separate assumptions. A probe describes one honest local daemon call.
VARIABLE p
Init ==
    \E mode \in {"new","recovered","legacy","logical"} :
        p = [pc |-> IF mode = "new" THEN "reserve" ELSE "cleanup",
             mode |-> mode, pin |-> mode = "recovered", pending |-> mode # "new",
             pre |-> "none", create |-> "none", dispatch |-> "none", sent |-> FALSE,
             owner |-> "none", match |-> "none", removed |-> FALSE,
             proof |-> "none", closed |-> FALSE, eligible |-> FALSE]

Reserve ==
    /\ p.pc = "reserve"
    /\ \E synced \in BOOLEAN :
        p' = [p EXCEPT !.pin = synced, !.pending = synced,
                 !.pc = IF synced THEN "check" ELSE "done"]

Checks == {"same","other","unavailable"}
Check ==
    /\ p.pc = "check"
    /\ \E observed \in Checks :
        LET ok == p.pin /\ observed = "same"
        IN p' = [p EXCEPT !.pre = observed, !.pending = ok,
                 !.pc = IF ok THEN "create" ELSE "done"]

Create ==
    /\ p.pc = "create"
    /\ \E reply \in {"exact","lost"} :
        p' = [p EXCEPT !.create = reply,
                 !.pc = IF reply = "exact" THEN "start" ELSE "done"]

Start ==
    /\ p.pc = "start"
    /\ \E now \in Checks :
        LET allowed == now = "same"
        IN p' = [p EXCEPT !.dispatch = now, !.sent = allowed, !.pc = "cleanup"]

Cleanup ==
    /\ p.pc = "cleanup"
    /\ \E owner \in Checks, match \in {"id","absent","conflict"} :
        LET bound == p.pin /\ owner = "same"
            target == bound /\ match = "id"
            gone == bound /\ match = "absent" /\ p.mode = "new"
        IN p' = [p EXCEPT !.owner = owner, !.match = match, !.removed = target,
                 !.pc = IF target \/ gone THEN "confirm" ELSE "done"]

Confirm ==
    /\ p.pc = "confirm"
    /\ \E result \in {"absent","foreign","idPresent","labelPresent","unknown"} :
        LET confirmed == result = "absent"
        IN p' = [p EXCEPT !.proof = result, !.closed = confirmed,
                 !.pending = ~confirmed, !.eligible = confirmed /\ p.sent, !.pc = "done"]

Next == Reserve \/ Check \/ Create \/ Start \/ Cleanup \/ Confirm
        \/ (p.pc = "done" /\ UNCHANGED p)
Spec == Init /\ [][Next]_p /\ WF_p(Next)
Durable == p.pc = "check" => p.pin /\ p.pending
SameBefore == p.pc = "create" => p.pre = "same"
Known == p.pc = "start" => p.create = "exact"
Fresh == p.sent => p.dispatch = "same"
Physical == p.removed => p.mode \in {"new","recovered"}
Owner == p.removed => p.owner = "same"
Target == p.removed => p.match = "id"
NoInference == (p.pc = "confirm" /\ ~p.removed) =>
                  (p.mode = "new" /\ p.owner = "same" /\ p.match = "absent")
Evidence == p.closed => p.proof = "absent" /\ ~p.pending
Held == (p.create # "none" \/ p.mode # "new") /\ ~p.closed => p.pending
Eligible == p.eligible => p.closed /\ p.sent /\ p.mode = "new"
CleanPath == (p.proof = "absent" /\ p.sent) => p.eligible
Terminates == <>(p.pc = "done")
============================================================================
