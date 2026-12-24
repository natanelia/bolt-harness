--------------------------- MODULE Launcher ---------------------------------
EXTENDS Naturals
\* One revision and two required same-runtime members. A single outstanding
\* group intent covers creation through final verified teardown. The model
\* assumes an honest daemon and immutable read-only launch profile.
VARIABLE l
Init ==
    l = [pc |-> "begin", pending |-> FALSE, attempts |-> 0, recorded |-> 0,
         passed |-> 0, stopped |-> FALSE, change |-> "same",
         confirmed |-> FALSE, accepted |-> FALSE, uncertain |-> FALSE]

Begin ==
    /\ l.pc = "begin"
    /\ l' = [l EXCEPT !.pending = TRUE, !.pc = "record"]

Record ==
    /\ l.pc = "record"
    /\ l' = [l EXCEPT !.recorded = @ + 1, !.pc = "admit"]

Current(c) == c = "same"
Admit ==
    /\ l.pc = "admit"
    /\ \E change \in {"same","revoked","source","cancelled","identity","budget"} :
        LET ok == Current(change) /\ (l.attempts = 0 \/ l.stopped)
        IN l' = [l EXCEPT !.change = change, !.pc = IF ok THEN "start" ELSE "remove"]

Start ==
    /\ l.pc = "start"
    /\ l' = [l EXCEPT !.attempts = @ + 1, !.stopped = FALSE, !.pc = "observe"]

Observe ==
    /\ l.pc = "observe"
    /\ \E result \in {"complete","failed","short","notStopped","staleProcess"} :
       LET clean == result \in {"complete","failed","short"}
           usable == result = "complete"
           evidence == result \in {"complete","failed"}
       IN l' = [l EXCEPT !.stopped = clean, !.passed = IF usable THEN @ + 1 ELSE @,
                        !.pc = IF evidence /\ l.attempts = 1 THEN "record" ELSE "remove"]

Remove ==
    /\ l.pc = "remove"
    /\ \E absent \in BOOLEAN :
       l' = [l EXCEPT !.confirmed = absent, !.pending = ~absent,
                      !.uncertain = ~absent, !.pc = "finish"]

Lose ==
    /\ l.pc \in {"admit","record","observe","start","remove"}
    /\ l' = [l EXCEPT !.uncertain = TRUE, !.pc = "done"]

Finish ==
    /\ l.pc = "finish"
    /\ l' = [l EXCEPT !.accepted = l.passed = 2 /\ l.confirmed, !.pc = "done"]

Next == Begin \/ Record \/ Admit \/ Start \/ Observe \/ Remove \/ Lose \/ Finish
        \/ (l.pc = "done" /\ UNCHANGED l)
Spec == Init /\ [][Next]_l /\ WF_l(Next)
Recorded == l.pc = "start" => (l.pending /\ l.recorded = l.attempts + 1)
Authority == l.pc = "start" => l.change = "same"
Restart == (l.pc \in {"record","start"} /\ l.attempts > 0) => (l.stopped /\ l.attempts = 1)
Held == l.uncertain => (l.pending /\ ~l.accepted)
Complete == l.accepted => (l.attempts = 2 /\ l.passed = 2 /\ l.stopped)
Cleaned == l.accepted => (l.confirmed /\ ~l.pending)
Terminates == <>(l.pc = "done")
============================================================================
