--------------------------- MODULE GroupRejection ---------------------------
EXTENDS Naturals
\* A complete three-file baseline, then one fresh candidate group. A file
\* observation covers the entire expected inventory in that member. "lost"
\* includes invalid output, reordering and skips. "short" represents a
\* retained first-member rejection with an exact repeated observation.
\* "full" requires every former member. The final gate includes matching the
\* original digest, fresh authorization, cleanup and durable recording.
VARIABLE g

Init ==
    g = [pc |-> "base", original |-> "none", request |-> "none",
         parent |-> "none", count |-> 0, bad |-> 0, valid |-> TRUE,
         stopped |-> FALSE, omitted |-> 0, gate |-> "none", result |-> "none"]

Baseline ==
    /\ g.pc = "base"
    /\ \E before \in {"reproduced","missing","ambiguous","exhausted"} :
        LET start == before = "reproduced"
        IN g' = [g EXCEPT !.original = before, !.pc = IF start THEN "admit" ELSE "done"]

Admit ==
    /\ g.pc = "admit"
    /\ \E mode \in {"fast","full","underfunded"}, prior \in {"new","short","full"} :
        LET reserved == mode # "underfunded"
        IN g' = [g EXCEPT !.request = mode, !.parent = prior,
                 !.pc = IF reserved THEN "guest" ELSE "done"]

Observe ==
    /\ g.pc = "guest"
    /\ \E row \in {"pass","assertion","lost"} :
        LET n == g.count + 1
            valid == g.valid /\ row # "lost"
            first == IF row = "assertion" /\ g.bad = 0 THEN n ELSE g.bad
            consistent == g.parent = "new" \/ (g.parent = "short" /\ n = 1)
            stop == g.request = "fast" /\ n < 3 /\ valid /\ first = n /\ consistent
        IN g' = [g EXCEPT !.count = n, !.bad = first, !.valid = valid, !.stopped = stop,
                 !.omitted = IF stop THEN 3 - n ELSE 0,
                 !.pc = IF stop \/ n = 3 THEN "close" ELSE "guest"]

Close ==
    /\ g.pc = "close"
    /\ \E outcome \in {"ok","revoked","torn","changed"} :
        LET current == outcome = "ok" /\ g.valid
            agrees == g.parent # "short" \/ g.bad = 1
            value == IF ~current \/ ~agrees THEN "blocked"
                     ELSE IF g.bad # 0 THEN "failed" ELSE "verified"
        IN g' = [g EXCEPT !.gate = outcome, !.result = value, !.pc = "done"]

Next == Baseline \/ Admit \/ Observe \/ Close \/ (g.pc = "done" /\ UNCHANGED g)
Spec == Init /\ [][Next]_g /\ WF_g(Next)

BaseReady == g.count > 0 => g.original = "reproduced"
Reserved == g.count > 0 => g.request # "underfunded"
Authorized == g.stopped => g.request = "fast"
CompleteFile == g.stopped => g.valid /\ g.bad = g.count /\ g.count < 3
Original == g.stopped => g.parent = "new" \/ (g.parent = "short" /\ g.count = 1)
Accounted == g.pc = "close" => g.count + g.omitted = 3
Sound == g.result = "verified" => g.valid /\ g.bad = 0 /\ g.count = 3 /\ g.omitted = 0
Current == g.result \in {"verified","failed"} => g.gate = "ok" /\ g.valid
Repeat == (g.result \in {"verified","failed"} /\ g.parent = "short") => g.bad = 1
Disproved == g.result = "failed" => g.bad > 0
Terminates == <>(g.pc = "done")
============================================================================
