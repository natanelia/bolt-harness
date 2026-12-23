------------------------------ MODULE Flush ------------------------------
EXTENDS Naturals
\* One observation followed by the next durability boundary. A frame
\* survives a crash only if it was flushed or happened to reach storage.
\* A later surviving frame cannot fill a hole in the integrity chain.
VARIABLE j
Kinds == {"purePass", "failure", "vm"}
Barriers == {"intent", "revision", "prepared"}
Init ==
    \E k \in Kinds, b \in Barriers :
        j = [pc |-> "observe", kind |-> k, barrier |-> b,
             written |-> 0, durable |-> 0, announced |-> FALSE,
             dispatched |-> FALSE, installed |-> FALSE, complete |-> FALSE, lost |-> FALSE]

MustSync(a) == a.kind # "purePass"
Observe ==
    /\ j.pc = "observe"
    /\ j' = [j EXCEPT !.pc = IF MustSync(j) THEN "syncNow" ELSE "next",
             !.written = 1]
Write ==
    \/ /\ j.pc = "next"
       /\ j' = [j EXCEPT !.written = 2, !.pc = "syncBarrier"]
    \/ /\ j.pc = "deliver"
       /\ j' = [j EXCEPT !.written = 3, !.pc = "syncDelivery"]

Continue(a) ==
    CASE a.pc = "syncNow" -> "next"
      [] a.pc = "syncBarrier" -> "proceed"
      [] OTHER -> "publish"
Sync ==
    /\ j.pc \in {"syncNow", "syncBarrier", "syncDelivery"}
    /\ \/ j' = [j EXCEPT !.durable = j.written, !.pc = Continue(j)]
       \/ j' = [j EXCEPT !.pc = "halt"] \* error or no space
Proceed ==
    /\ j.pc = "proceed"
    /\ j' = [j EXCEPT !.dispatched = j.barrier = "intent",
             !.installed = j.barrier = "revision",
             !.pc = IF j.barrier = "prepared" THEN "deliver" ELSE "halt"]
Publish ==
    /\ j.pc = "publish"
    /\ j' = [j EXCEPT !.announced = TRUE, !.pc = "halt"]

\* Abstract recovery at any instruction boundary, including after halt.
\* The frame chain must be contiguous through the delivery record.
Valid(prefix, last) == prefix = 3 /\ last
Restart ==
    /\ j.pc # "done"
    /\ \E prefix \in j.durable..j.written, last \in BOOLEAN :
        /\ (last => j.written = 3)
        /\ (prefix = 3 => last)
        /\ j' = [j EXCEPT !.pc = "done",
                 !.complete = Valid(prefix,last), !.lost = prefix < j.written,
                 !.written = prefix]

Next == Observe \/ Write \/ Sync \/ Proceed \/ Publish \/ Restart
        \/ (j.pc = "done" /\ UNCHANGED j)
Spec == Init /\ [][Next]_j /\ WF_j(Next)
Protected == (j.pc = "next" /\ j.kind # "purePass") => j.durable = 1
DispatchAfterSync == (j.dispatched \/ j.installed) => j.durable >= 2
DurableReceipt == j.announced => j.durable = 3
Intact == j.complete => (j.written = 3 /\ j.barrier = "prepared")
Terminates == <>(j.pc = "done")
============================================================================
