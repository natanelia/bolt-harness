----------------------------- MODULE LeafWindow -----------------------------
EXTENDS Naturals
\* Single stable window. Two earlier leaves and one speculative suffix leaf.
\* Units are scaled. First body fits, second may fail screening, suffix may
\* fail on metadata, on a charged read, or spill to the serial reader.
VARIABLE r
Cap == 12
File == 3
Payload == 1
Size(s) == IF s = "oversize" THEN 4 ELSE IF s = "spill" THEN 3 ELSE 1

\* Reference visits the three leaves in order. Byte limit precedes content.
Serial ==
    LET n == r.prior + r.x + r.y
    IN IF n > Cap THEN "prefixLimit"
       ELSE IF r.bad THEN "prefixBlocked"
       ELSE IF Size(r.s) > File \/ n + Size(r.s) > Cap THEN "suffixLimit"
       ELSE IF r.s = "invalid" THEN "suffixBlocked"
       ELSE "ok"

\* A certified prefix bound covers both outstanding leaves. Without one,
\* each could be as large as the per-file ceiling.
Reserve == IF r.known THEN r.x + r.y ELSE 2 * File
OriginalGate == r.prior + Payload + File <= Cap
Dispatch == OriginalGate /\ r.prior + Payload + Reserve <= Cap

Init ==
    r = [pc |-> "pick", prior |-> 0, x |-> 0, y |-> 0, bad |-> FALSE,
         s |-> "none", known |-> FALSE, fired |-> FALSE, spent |-> 0,
         worker |-> "none", charged |-> 0, prefix |-> "waiting",
         paused |-> FALSE, answer |-> "none"]

Pick ==
    /\ r.pc = "pick"
    /\ \E prior \in {5,8,9}, x \in {1,3}, y \in {1,3}, bad \in BOOLEAN,
          s \in {"data","invalid","oversize","spill"}, known \in BOOLEAN :
       r' = [r EXCEPT !.pc = "launch", !.prior = prior, !.spent = prior,
                      !.x = x, !.y = y, !.bad = bad, !.s = s, !.known = known]

Launch ==
    /\ r.pc = "launch"
    /\ r' = [r EXCEPT !.pc = "first", !.fired = Dispatch,
                      !.worker = IF Dispatch THEN "running" ELSE "defer"]

\* The worker can finish before either prefix read or at the join. It is
\* charged even when screening fails. A spill reads no speculative bytes.
Worker ==
    /\ r.worker = "running"
    /\ r.pc \in {"first","early","join"}
    /\ LET n == Size(r.s)
           amount == IF n <= Payload THEN n ELSE 0
           status == IF n > File THEN "suffixLimit"
                     ELSE IF n > Payload THEN "defer"
                     ELSE IF r.s = "invalid" THEN "suffixBlocked" ELSE "ok"
       IN r' = [r EXCEPT !.worker = status, !.spent = r.spent + amount,
                         !.charged = amount]

\* Reserve the full helper allowance until joined. The original early read
\* may stop *before* finishing the prefix, even after successful dispatch.
First ==
    /\ r.pc = "first"
    /\ LET pause == r.fired /\ r.prior + r.x + Payload + File > Cap
       IN r' = [r EXCEPT !.spent = r.spent + r.x, !.paused = pause,
                         !.pc = IF ~r.fired THEN "tail"
                                ELSE IF pause THEN "join" ELSE "early"]

Second ==
    /\ r.pc \in {"early","tail"}
    /\ LET fit == r.spent + r.y <= Cap
           result == IF ~fit THEN "prefixLimit" ELSE IF r.bad THEN "prefixBlocked" ELSE "ok"
       IN r' = [r EXCEPT !.prefix = result, !.spent = IF fit THEN r.spent + r.y ELSE r.spent,
                         !.pc = IF r.pc = "early" THEN "join" ELSE "settle"]

Join ==
    /\ r.pc = "join" /\ r.worker # "running"
    /\ LET wait == r.prefix = "waiting"
       IN r' = [r EXCEPT !.pc = IF wait THEN "tail" ELSE "settle"]

Settle ==
    /\ r.pc = "settle"
    /\ LET failed == r.prefix \in {"prefixLimit","prefixBlocked"}
           retry == ~failed /\ r.worker = "defer"
           fits == Size(r.s) <= File /\ r.spent + Size(r.s) <= Cap
           tail == IF ~fits THEN "suffixLimit"
                   ELSE IF r.s = "invalid" THEN "suffixBlocked" ELSE "ok"
           outcome == IF failed THEN r.prefix ELSE IF retry THEN tail ELSE r.worker
       IN r' = [r EXCEPT !.answer = outcome, !.pc = "done",
                         !.spent = IF retry /\ fits THEN r.spent + Size(r.s) ELSE r.spent]

Next == Pick \/ Launch \/ First \/ Worker \/ Second \/ Join \/ Settle
        \/ (r.pc = "done" /\ UNCHANGED r)
Spec == Init /\ [][Next]_r /\ WF_r(Next)

WithinCap == r.spent <= Cap /\ r.charged <= Payload
Covered == r.fired => r.prior + r.x + r.y + Payload <= Cap
Settled == r.pc = "done" => r.worker # "running" /\ r.prefix # "waiting"
Ordered == r.pc = "done" => r.answer = Serial
Complete == r.answer = "ok" => r.spent = r.prior + r.x + r.y + Size(r.s)
Charged == r.worker \in {"ok","suffixBlocked"} => r.charged = Size(r.s)
Terminates == <>(r.pc = "done")
=============================================================================
