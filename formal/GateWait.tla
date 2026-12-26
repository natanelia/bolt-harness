------------------------------- MODULE GateWait -------------------------------
EXTENDS Naturals
\* One caller racing another reservation. The existing SharedPool model
\* covers lease arithmetic for multiple clients. Here one task plus one
\* margin fills the pool. Two retries stand in for the larger Rust bound.
VARIABLE g
Init ==
    \E held \in BOOLEAN :
       g = [pc |-> "try", held |-> held, sleeps |-> 0, live |-> 0,
            stopped |-> FALSE, late |-> FALSE, linked |-> TRUE,
            sample |-> "none", owns |-> FALSE, outcome |-> "open"]

Try ==
    /\ g.pc = "try"
    /\ LET eligible == ~g.stopped /\ ~g.late
           locked == eligible /\ ~g.held
           wait == eligible /\ g.held /\ g.sleeps < 2
       IN g' = [g EXCEPT !.pc = IF locked THEN "read" ELSE IF wait THEN "sleep" ELSE "done",
                      !.owns = locked,
                      !.outcome = IF locked \/ wait THEN "open" ELSE "stop"]

\* A concurrent owner may publish its reservation before letting go.
\* Replacing the coordination file is distinct from releasing its lock.
Pause ==
    /\ g.pc = "sleep"
    /\ \E event \in {"busy","free","reserved","replace","cancel","timeout"} :
       g' = [g EXCEPT !.pc = "try", !.sleeps = g.sleeps + 1,
              !.held = event = "busy", !.live = IF event = "reserved" THEN 1 ELSE 0,
              !.linked = event # "replace", !.stopped = event = "cancel",
              !.late = event = "timeout"]

Read ==
    /\ g.pc = "read"
    /\ \E sample \in {"ok","low","unknown","loss","cancel"} :
       LET fresh == g.linked /\ sample # "loss"
           allowed == fresh /\ sample = "ok"
           used == g.live
           fits == used + 1 + 1 <= 2
           grant == allowed /\ fits
       IN g' = [g EXCEPT !.pc = "done", !.sample = sample,
                      !.outcome = IF grant THEN "reserve" ELSE "stop"]

Next == Try \/ Pause \/ Read \/ (g.pc = "done" /\ UNCHANGED g)
Spec == Init /\ [][Next]_g /\ WF_g(Next)
Bound == g.sleeps <= 2
Exclusive == g.owns => ~g.held
Timely == g.owns => ~g.stopped /\ ~g.late
Identity == g.outcome = "reserve" => g.owns /\ g.linked /\ g.sample # "loss"
Fresh == g.outcome = "reserve" => g.sample = "ok"
Capacity == g.outcome = "reserve" => g.live + 2 <= 2
Waits == (g.pc = "done" /\ g.held /\ ~g.stopped /\ ~g.late) => g.sleeps = 2
Available == (g.pc = "done" /\ ~g.held /\ ~g.stopped /\ ~g.late /\
              g.sample = "ok" /\ g.linked /\ g.live = 0) => g.outcome = "reserve"
Terminates == <>(g.pc = "done")
============================================================================
