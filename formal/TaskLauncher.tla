------------------------ MODULE TaskLauncher --------------------------------
EXTENDS Naturals
\* Two checks with an intervening model decision. The model assumes a
\* pinned, read-only launcher, a trusted daemon, separate guest processes
\* and an exact stopped-state observation. A lease and a model reservation
\* can both remain outstanding. Neither is resurrected as permission.
VARIABLE t

Init ==
    t = [pc |-> "open", held |-> FALSE, live |-> FALSE, started |-> 0,
         evidence |-> 0, recorded |-> 0, current |-> TRUE, clean |-> FALSE,
         paid |-> FALSE, unknown |-> FALSE, lost |-> FALSE, closed |-> FALSE,
         accepted |-> FALSE, issued |-> FALSE]

Open ==
    /\ t.pc = "open"
    /\ t' = [t EXCEPT !.held = TRUE, !.pc = "record"]

Record ==
    /\ t.pc = "record"
    /\ t' = [t EXCEPT !.recorded = @ + 1, !.pc = "guard"]

Guard ==
    /\ t.pc = "guard"
    /\ \E valid \in BOOLEAN :
        LET ok == valid /\ (t.started = 0 \/ t.clean)
        IN t' = [t EXCEPT !.current = valid,
                 !.pc = IF ok THEN "start" ELSE "remove"]

Start ==
    /\ t.pc = "start"
    /\ t' = [t EXCEPT !.started = @ + 1, !.live = TRUE,
                      !.clean = FALSE, !.pc = "check"]

Check ==
    /\ t.pc = "check"
    /\ \E result \in {"fresh","old","failed","running","short"} :
       LET stopped == result \in {"fresh","failed","short"}
           success == result = "fresh"
       IN t' = [t EXCEPT !.clean = stopped, !.live = result = "running",
                !.evidence = IF success THEN @ + 1 ELSE @,
                !.pc = IF success /\ t.started = 1 THEN "reserve" ELSE "remove"]

Reserve ==
    /\ t.pc = "reserve"
    /\ t' = [t EXCEPT !.paid = TRUE, !.pc = "dispatch"]

Dispatch ==
    /\ t.pc = "dispatch"
    /\ t' = [t EXCEPT !.issued = TRUE, !.pc = "reply"]

Reply ==
    /\ t.pc = "reply"
    /\ \E reply \in {"edit","lost","cancel","revoked","drift"} :
       LET unknown == reply = "lost"
           safe == reply \in {"edit","drift"}
       IN t' = [t EXCEPT !.paid = unknown, !.unknown = unknown,
                !.clean = reply # "drift",
                !.pc = IF safe THEN "record" ELSE "remove"]

Remove ==
    /\ t.pc = "remove"
    /\ \E absent \in BOOLEAN :
       t' = [t EXCEPT !.closed = absent, !.held = ~absent,
                      !.live = IF absent THEN FALSE ELSE @, !.pc = "finish"]

Crash ==
    /\ t.pc \in {"record","guard","start","check","reserve","dispatch","reply","remove"}
    /\ t' = [t EXCEPT !.lost = TRUE, !.pc = "done"]

Finish ==
    /\ t.pc = "finish"
    /\ t' = [t EXCEPT !.accepted = t.closed /\ t.evidence = 2 /\ ~t.paid, !.pc = "done"]

Next == Open \/ Record \/ Guard \/ Start \/ Check \/ Reserve \/ Dispatch
        \/ Reply \/ Remove \/ Crash \/ Finish \/ (t.pc = "done" /\ UNCHANGED t)
Spec == Init /\ [][Next]_t /\ WF_t(Next)
Recorded == /\ (t.pc \in {"record","guard","start"} => t.held)
            /\ (t.pc = "start" => t.recorded = t.started + 1)
Current == t.pc = "start" => t.current
Cold == (t.pc = "start" /\ t.started > 0) => (t.clean /\ ~t.live /\ t.issued /\ ~t.paid)
Quiescent == t.pc \in {"reserve","dispatch","reply"} => (t.clean /\ ~t.live /\ t.evidence = 1)
Meter == t.pc \in {"dispatch","reply"} => t.paid
Outstanding == t.unknown => (t.paid /\ ~t.accepted /\ t.started = 1)
Recovered == t.lost => (t.held /\ ~t.accepted)
Held == (t.pc = "done" /\ ~t.closed) => t.held
Closed == t.accepted => (t.closed /\ ~t.held /\ ~t.live)
Complete == t.accepted => (t.evidence = 2 /\ t.started = 2 /\ t.issued /\ ~t.paid)
Terminates == <>(t.pc = "done")
=============================================================================
