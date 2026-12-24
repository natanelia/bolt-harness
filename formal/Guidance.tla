------------------------- MODULE Guidance ----------------------------------
EXTENDS Naturals
\* One representative failure class over four possible decisions.
\* Additional context must fit after mandatory obligations and evidence.
VARIABLE h
Init ==
    \E mode \in {"minimal","auto","guided"} :
       h = [pc |-> "ask", mode |-> mode, attempts |-> 0, stalled |-> 0,
            triggered |-> FALSE, offered |-> FALSE, room |-> FALSE,
            used |-> 0, closed |-> FALSE, revoked |-> FALSE, original |-> 0]

Ask ==
    /\ h.pc = "ask"
    /\ h' = [h EXCEPT !.attempts = @ + 1, !.pc = "observe",
                      !.used = IF h.offered THEN @ + 1 ELSE @, !.offered = FALSE]

Observe ==
    /\ h.pc = "observe"
    /\ \E result \in {"progress","repeat","accepted","revoked"} :
        LET repeat == result = "repeat"
            stalled == IF repeat THEN h.stalled + 1 ELSE 0
            closed == result = "accepted"
            revoked == result = "revoked"
            stop == closed \/ revoked \/ stalled = 2 \/ h.attempts = 4
        IN h' = [h EXCEPT !.stalled = stalled, !.closed = closed, !.revoked = revoked,
                         !.pc = IF stop THEN "done" ELSE IF repeat /\ ~h.triggered THEN "offer" ELSE "ask"]

Offer ==
    /\ h.pc = "offer"
    /\ \E spare \in BOOLEAN :
        LET add == spare /\ h.mode = "guided"
        IN h' = [h EXCEPT !.triggered = TRUE, !.room = spare, !.offered = add,
                         !.original = h.attempts, !.pc = "ask"]

Next == Ask \/ Observe \/ Offer \/ (h.pc = "done" /\ UNCHANGED h)
Spec == Init /\ [][Next]_h /\ WF_h(Next)
Optional == h.offered => h.mode = "guided"
Fit == h.offered => h.room
Once == h.used <= 1
NextOnly == h.offered => (h.triggered /\ h.attempts = h.original)
NoMoreCalls == h.pc = "ask" => (h.attempts < 4 /\ ~h.revoked /\ ~h.closed /\ h.stalled < 2)
Terminates == <>(h.pc = "done")
============================================================================
