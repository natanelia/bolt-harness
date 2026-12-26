---------------------------- MODULE FrameBudget -----------------------------
EXTENDS Naturals, Sequences
\* One sync-required intent in an existing journal. A unit represents
\* encoded bytes. The header costs two units and the checksum costs one.
VARIABLE f
Cases == <<
    [chunks |-> <<1>>,     total |-> 1],
    [chunks |-> <<2,2>>,   total |-> 4],
    [chunks |-> <<1,3>>,   total |-> 4],
    [chunks |-> <<1,4,1>>, total |-> 6],
    [chunks |-> <<5>>,     total |-> 5]
>>
Init ==
    \E k \in 1..Len(Cases), room \in {2,3,4,6,7,8,9}, slot \in BOOLEAN :
        f = [k |-> k, room |-> room, slot |-> slot, pc |-> "admit",
             body |-> 0, count |-> 0, disk |-> 0, fault |-> "none",
             advanced |-> FALSE, sent |-> FALSE]

Item == Cases[f.k]
Fits == f.slot /\ Item.total <= 4 /\ 3 + Item.total <= f.room
Admit ==
    /\ f.pc = "admit"
    /\ LET allowed == f.slot /\ f.room > 3
       IN f' = [f EXCEPT !.pc = IF allowed THEN "fill" ELSE "done"]
Fill ==
    /\ f.pc = "fill"
    /\ LET i == f.count + 1
           n == f.body + Item.chunks[i]
           ok == n <= 4 /\ 2 + n + 1 <= f.room
           more == i < Len(Item.chunks)
       IN f' = IF ok
               THEN [f EXCEPT !.count = i, !.body = n,
                              !.pc = IF more THEN "fill" ELSE "write"]
               ELSE [f EXCEPT !.pc = "done"]
\* A failed physical write may leave a prefix. A failed sync can leave
\* every byte readable. Neither outcome allows dispatch.
Write ==
    /\ f.pc = "write"
    /\ \E outcome \in {"short","unsynced","ok"} :
        LET durable == outcome = "ok"
            size == 2 + f.body + 1
        IN f' = [f EXCEPT !.fault = outcome, !.pc = "done",
                  !.disk = IF outcome = "short" THEN size - 1 ELSE size,
                  !.advanced = durable, !.sent = durable]
Next == Admit \/ Fill \/ Write \/ (f.pc = "done" /\ UNCHANGED f)
Spec == Init /\ [][Next]_f /\ WF_f(Next)

Admission == f.pc = "fill" => f.slot /\ f.room >= 4
Capacity == f.body <= 4 /\ (f.body > 0 => 3 + f.body <= f.room)
ExactBody == f.pc = "write" => f.body = Item.total /\ f.count = Len(Item.chunks)
RejectClean == ~Fits => f.disk = 0 /\ ~f.advanced /\ ~f.sent
Durable == f.sent => f.fault = "ok" /\ f.advanced /\ f.disk = 3 + Item.total
NoAdvance == f.advanced => f.fault = "ok" /\ f.disk = 3 + Item.total
Progress == (f.pc = "done" /\ Fits) => f.fault # "none" /\ (f.fault = "ok" => f.sent)
Terminates == <>(f.pc = "done")
============================================================================
