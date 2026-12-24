--------------------------- MODULE ReadBarrier -----------------------------
EXTENDS Naturals
\* Only a local ask can share the file and directory sync for Start,
\* Prepared and Delivery. The other branch ends at the ordinary barrier.
\* Flush and BoltAgent cover effectful dispatch beyond that point.
VARIABLE r
Kinds == {"local", "edit", "provider"}
Signals == {"ok", "bytes", "sibling", "membership", "cancelled", "expired"}

Init ==
    \E k \in Kinds :
        r = [pc |-> "start", kind |-> k, written |-> 0, synced |-> 0,
             named |-> FALSE, observed |-> FALSE, acted |-> FALSE,
             signal |-> "ok", announced |-> FALSE, prefix |-> 0,
             usable |-> FALSE, resumed |-> FALSE, failure |-> "none"]

Local(a) == a.kind = "local"
Current(s) == s = "ok"
Start ==
    /\ r.pc = "start"
    /\ r' = [r EXCEPT !.written = 1,
             !.pc = IF Local(r) THEN "inspect" ELSE "file"]

\* Waiting for an action confers no authority. Recheck even the siblings
\* outside the requested span after each wait.
Inspect ==
    /\ r.pc = "inspect"
    /\ \E s \in Signals :
       r' = [r EXCEPT !.observed = Current(s), !.signal = s,
            !.pc = IF Current(s) THEN "finish" ELSE "halt"]
Finish ==
    /\ r.pc = "finish"
    /\ \E s \in Signals :
       r' = [r EXCEPT !.signal = s, !.pc = IF Current(s) THEN "prepare" ELSE "halt"]
Write ==
    \/ /\ r.pc = "prepare"
       /\ r' = [r EXCEPT !.written = 2, !.pc = "delivery"]
    \/ /\ r.pc = "delivery"
       /\ r' = [r EXCEPT !.written = 3, !.pc = "file"]
Sync ==
    \/ /\ r.pc = "file"
       /\ r' = [r EXCEPT !.synced = r.written, !.pc = "directory"]
    \/ /\ r.pc = "directory"
       /\ r' = [r EXCEPT !.named = TRUE,
                !.pc = IF r.written = 3 THEN "validate" ELSE "ordinary"]
    \* On a known sync or replay error, withdraw the attempted Delivery
    \* under the writer lock. Model successful truncation and sync here.
    \* A crash before that barrier can still leave any prior prefix.
    \/ /\ r.pc \in {"file", "directory", "validate"}
       /\ r' = [r EXCEPT !.pc = "halt", !.failure = r.pc,
                !.written = IF r.written = 3 THEN 2 ELSE r.written,
                !.synced = IF r.written = 3 THEN 2 ELSE r.synced]
Ordinary ==
    /\ r.pc = "ordinary"
    /\ r' = [r EXCEPT !.acted = TRUE, !.pc = "halt"]
Validate ==
    /\ r.pc = "validate"
    /\ \E s \in Signals :
       r' = [r EXCEPT !.signal = s, !.announced = Current(s), !.pc = "halt"]

\* A recovered prefix is the longest contiguous, fully authenticated
\* sequence. Name loss or a hole can remove the tail. Recovery performs
\* its own live validation regardless of the old announcement.
Complete(p) == p = 3
Restart ==
    /\ r.pc # "done"
    /\ \E p \in 0..r.written, fresh \in BOOLEAN :
        /\ (r.named => p >= r.synced)
        /\ r' = [r EXCEPT !.pc = "done", !.prefix = p, !.resumed = fresh,
                 !.usable = Complete(p) /\ fresh]
Next == Start \/ Inspect \/ Finish \/ Write \/ Sync \/ Ordinary \/ Validate
        \/ Restart \/ (r.pc = "done" /\ UNCHANGED r)
Spec == Init /\ [][Next]_r /\ WF_r(Next)

PureOnly == (r.pc \in {"inspect", "finish", "prepare"} \/ r.written > 1)
            => r.kind = "local"
Protected == r.acted => (r.named /\ r.synced = 1 /\ r.kind # "local")
FreshObservation == r.pc = "finish" => (r.observed /\ r.signal = "ok")
Cited == r.written > 1 => r.observed
FreshFinish == r.pc = "prepare" => r.signal = "ok"
Durable == r.announced => (r.named /\ r.synced = 3)
FreshAnswer == r.announced => r.signal = "ok"
Recovery == r.usable => (r.prefix = 3 /\ r.resumed)
Withdrawal == r.failure # "none" => (r.written < 3 /\ ~r.usable /\ ~r.announced)
NoSilentLoss == (r.pc = "done" /\ r.announced /\ r.resumed) => r.usable
Terminates == <>(r.pc = "done")
============================================================================
