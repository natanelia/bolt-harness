---------------------------- MODULE Quota ---------------------------------
EXTENDS Naturals
\* Two ordered holders of one planning ledger. Costs are conservative
\* estimates. A lost task receipt and a lost ledger acknowledgement differ.
VARIABLE q
Limit == 3
Peak == 2

Init ==
    \E prior \in 0..2 :
       q = [pc |-> "open", holder |-> 1, charged |-> prior, spent |-> prior,
            reserved |-> 0, pending |-> FALSE, sends |-> 0,
            authorized |-> TRUE, lost |-> FALSE, lostAt |-> 0,
            stranded |-> FALSE, delivered |-> FALSE, settled |-> 0]

Fits(a) == a.spent + Peak <= Limit
Admissible(a) == ~a.pending /\ Fits(a)
Open ==
    /\ q.pc = "open"
    /\ q' = [q EXCEPT !.pc = IF Admissible(q) THEN "reserve" ELSE "done"]

\* Each reservation is durable before an intent. An interruption can leave
\* only this record, even without a network transmission.
Reserve ==
    /\ q.pc = "reserve"
    /\ q' = [q EXCEPT !.reserved = Peak, !.pending = TRUE, !.pc = "intent"]

Intent ==
    /\ q.pc = "intent"
    /\ \E ok \in BOOLEAN :
        q' = [q EXCEPT !.authorized = ok, !.pc = IF ok THEN "send" ELSE "lost"]

Send ==
    /\ q.pc = "send"
    /\ q' = [q EXCEPT !.sends = @ + 1, !.pc = "ack"]

Acknowledge ==
    /\ q.pc = "ack"
    /\ \E units \in 0..2 :
        IF units = 0 THEN q' = [q EXCEPT !.pc = "lost"]
        ELSE q' = [q EXCEPT !.charged = @ + units, !.pc = "settle"]

Settle ==
    /\ q.pc = "settle"
    /\ q' = [q EXCEPT !.spent = q.charged, !.reserved = 0, !.pending = FALSE,
             !.settled = @ + 1, !.pc = "record"]

Record ==
    /\ q.pc = "record"
    /\ \E crash \in BOOLEAN :
       q' = [q EXCEPT !.stranded = crash, !.delivered = ~crash, !.pc = "release"]

Lose ==
    /\ q.pc = "lost"
    /\ q' = [q EXCEPT !.lost = TRUE, !.lostAt = q.sends,
             !.pc = "release"]

Release ==
    /\ q.pc = "release"
    /\ q' = [q EXCEPT !.pc = IF q.holder = 1 THEN "open" ELSE "done",
             !.holder = 2, !.delivered = FALSE, !.stranded = FALSE]

Next == Open \/ Reserve \/ Intent \/ Send \/ Acknowledge \/ Settle \/ Record
        \/ Lose \/ Release \/ (q.pc = "done" /\ UNCHANGED q)
Spec == Init /\ [][Next]_q /\ WF_q(Next)
Within == q.spent + q.reserved <= Limit
Durable == (q.pc \in {"send","ack","settle"}) => (q.pending /\ q.reserved = Peak)
Fresh == q.pc = "send" => q.authorized
LostHeld == q.lost => (q.reserved = Peak /\ q.pending)
NoRepeat == q.lost => (q.sends = q.lostAt /\ q.pc # "reserve")
SettledOnce == q.settled <= q.sends /\ q.sends <= q.holder /\
               (q.pc # "settle" => q.spent = q.charged)
Deliverable == q.delivered => (~q.stranded /\ ~q.pending /\ q.settled = q.sends)
Terminates == <>(q.pc = "done")
============================================================================
