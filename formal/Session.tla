------------------------------ MODULE Session ------------------------------
EXTENDS Naturals
\* A single turn in an opt-in terminal session. Every persistent task is
\* independently recoverable. A reference to an unfinished task is a hold.
VARIABLE s
Init ==
    s = [pc |-> "open", valid |-> FALSE, prior |-> "unknown",
         rights |-> FALSE, lease |-> FALSE, attached |-> FALSE,
         start |-> FALSE, effect |-> FALSE, receipt |-> "none",
         copied |-> FALSE, replayed |-> FALSE, released |-> FALSE,
         intact |-> FALSE, current |-> FALSE, restored |-> FALSE]

Open ==
    /\ s.pc = "open"
    /\ \E ok, permit, single \in BOOLEAN :
       \E tail \in {"empty","delivered","open","withdrawn","missing"} :
        LET can == ok /\ permit /\ single /\ tail \in {"empty","delivered"}
        IN s' = [s EXCEPT !.valid = ok, !.rights = permit, !.lease = single,
                        !.prior = tail, !.pc = IF can THEN "start" ELSE "done"]

Start ==
    /\ s.pc = "start"
    /\ \E durable \in BOOLEAN :
        s' = [s EXCEPT !.start = durable, !.pc = IF durable THEN "attach" ELSE "done"]

Attach ==
    /\ s.pc = "attach"
    /\ \E barrier \in {"ok","torn","syncError","displaced"} :
       LET good == barrier = "ok"
       IN s' = [s EXCEPT !.attached = good, !.intact = good,
                          !.pc = IF good THEN "dispatch" ELSE "recover"]

Dispatch ==
    /\ s.pc = "dispatch"
    /\ \E fresh \in BOOLEAN :
        s' = [s EXCEPT !.current = fresh, !.effect = fresh,
                        !.pc = IF fresh THEN "finish" ELSE "recover"]

Finish ==
    /\ s.pc = "finish"
    /\ \E result \in {"delivered","unresolved","missing","torn"} :
        s' = [s EXCEPT !.receipt = result, !.pc = "recover"]

Recover ==
    /\ s.pc = "recover"
    /\ \E view \in {"valid","partial","replaced","revoked"} :
        LET ready == s.attached /\ view = "valid"
        IN s' = [s EXCEPT !.intact = s.attached /\ view = "valid",
                      !.restored = ready,
                      !.released = ready /\ s.receipt = "delivered",
                      !.pc = "done"]

Next == Open \/ Start \/ Attach \/ Dispatch \/ Finish \/ Recover
        \/ (s.pc = "done" /\ UNCHANGED s)
Spec == Init /\ [][Next]_s /\ WF_s(Next)
Identity == s.start => s.valid /\ s.rights /\ s.lease
Parent == s.start => s.prior \in {"empty","delivered"}
Barrier == s.effect => s.start /\ s.attached
Revocation == s.effect => s.current
FreshRead == s.restored => s.intact /\ s.attached
Settled == s.released => s.restored /\ s.receipt = "delivered"
Inert == ~s.copied /\ ~s.replayed
Terminates == <>(s.pc = "done")
============================================================================
