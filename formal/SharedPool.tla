----------------------------- MODULE SharedPool -----------------------------
EXTENDS Naturals
\* Three simultaneous controllers, one private store. Capacity units
\* are abstract. Worker one reserves a controller plus a resident peer.
\* The operating system releases a lease after controller death. Reaping
\* that file cannot settle any effect a worker may have left outstanding.
VARIABLE s
Workers == {1,2,3}
Charge(i) == IF i = 1 THEN 1+2 ELSE 2
Budget(i) == IF i = 1 THEN 7 ELSE IF i = 2 THEN 5 ELSE 6
Total(A) == (IF 1 \in A THEN Charge(1) ELSE 0) +
            (IF 2 \in A THEN Charge(2) ELSE 0) +
            (IF 3 \in A THEN Charge(3) ELSE 0)
Smallest(A) == IF 2 \in A THEN 5 ELSE IF 3 \in A THEN 6 ELSE 7
Margin == 1

Init ==
    s = [waiting |-> Workers, considered |-> {}, gate |-> 0, snapshot |-> {}, files |-> {},
         live |-> {}, last |-> 0, check |-> "none", admitted |-> FALSE,
         reclaimed |-> FALSE, uncertain |-> FALSE, settled |-> FALSE]

Acquire ==
    /\ s.gate = 0
    /\ \E i \in s.waiting :
        s' = [s EXCEPT !.waiting = s.waiting \ {i}, !.gate = i,
                !.snapshot = s.live, !.files = s.live,
                !.reclaimed = s.files # s.live]

Admit ==
    /\ s.gate # 0
    /\ \E sample \in {"ok","low","unknown","badTask","cancel","lockFailure"} :
        LET i == s.gate
            estimate == Charge(i)
            fits == Total(s.snapshot) + estimate + Margin <= Smallest(s.snapshot \cup {i})
            good == fits /\ sample = "ok"
        IN s' = [s EXCEPT !.gate = 0, !.considered = s.considered \cup {i}, !.last = i, !.admitted = good, !.check = sample,
                !.snapshot = {},
                !.live = IF good THEN s.live \cup {i} ELSE s.live,
                !.files = IF good THEN s.files \cup {i} ELSE s.files]

Release ==
    /\ \E i \in s.live :
       \E crash \in BOOLEAN :
        s' = [s EXCEPT !.live = s.live \ {i}, !.uncertain = s.uncertain \/ crash]

Done == s.waiting = {} /\ s.gate = 0 /\ s.live = {}
Next == Acquire \/ Admit \/ Release \/ (Done /\ UNCHANGED s)
Spec == Init /\ [][Next]_s /\ WF_s(Next)
Capacity == \A i \in s.live :
    (IF 1 \in s.live THEN 3 ELSE 0) + (IF 2 \in s.live THEN 2 ELSE 0)
       + (IF 3 \in s.live THEN 2 ELSE 0) + 1 <= Budget(i)
Sample == s.admitted => s.check = "ok"
Held == s.live \subseteq s.files
Exclusive == s.gate # 0 => s.live \subseteq s.snapshot
Roster == Workers \subseteq (s.waiting \cup {s.gate} \cup s.considered)
NoSettlement == ~s.settled
Terminates == <>Done
============================================================================
