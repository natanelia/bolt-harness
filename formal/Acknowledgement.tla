--------------------- MODULE Acknowledgement -----------------------------
EXTENDS Naturals
\* One durable model intent. The event reader can propose an envelope,
\* but cannot expose a tool action until the stream and exit agree.
VARIABLE a
Init ==
    a = [pc |-> "sent", pending |-> TRUE, items |-> "none", ack |-> "none",
         eof |-> FALSE, code |-> "none", accounted |-> FALSE,
         action |-> FALSE, valid |-> FALSE, allowed |-> FALSE]

Items ==
    /\ a.pc = "sent"
    /\ \E shape \in {"direct","update","failed","duplicate","orphan","unfinished","wrongType"} :
       a' = [a EXCEPT !.items = shape, !.pc = "terminal"]

Terminal ==
    /\ a.pc = "terminal"
    /\ \E kind \in {"complete","failed","missing","badUsage","second"} :
        a' = [a EXCEPT !.ack = kind, !.pc = "tail"]

Tail ==
    /\ a.pc = "tail"
    /\ \E clean \in BOOLEAN :
        a' = [a EXCEPT !.eof = clean, !.pc = "exit"]

Exit ==
    /\ a.pc = "exit"
    /\ \E status \in {"zero","nonzero","signal","timeout"} :
        a' = [a EXCEPT !.code = status, !.pc = "settle"]

Complete == a.items \in {"direct","update"} /\ a.ack = "complete"
Failure == a.items = "failed" /\ a.ack = "failed"
Settle ==
    /\ a.pc = "settle"
    /\ LET confirmed == Complete /\ a.code = "zero"
           rejected == Failure /\ a.code = "nonzero"
           known == a.eof /\ (confirmed \/ rejected)
       IN a' = [a EXCEPT !.pending = ~known,
                          !.accounted = known /\ confirmed,
                          !.pc = IF known /\ confirmed THEN "parse" ELSE "done"]

Parse ==
    /\ a.pc = "parse"
    /\ \E valid, allowed \in BOOLEAN :
        a' = [a EXCEPT !.valid = valid, !.allowed = allowed,
                        !.action = valid /\ allowed, !.pc = "done"]

Next == Items \/ Terminal \/ Tail \/ Exit \/ Settle \/ Parse
        \/ (a.pc = "done" /\ UNCHANGED a)
Spec == Init /\ [][Next]_a /\ WF_a(Next)
TailRequired == ~a.pending => a.eof
ItemOrder == a.accounted => a.items \in {"direct","update"}
ExitAgreement == ~a.pending => ((a.ack = "complete" /\ a.code = "zero")
                   \/ (a.ack = "failed" /\ a.code = "nonzero" /\ a.items = "failed"))
Usage == a.accounted = (~a.pending /\ a.ack = "complete")
Held == a.pending => ~a.action
Dispatch == a.action => a.valid /\ a.allowed /\ a.accounted
Terminates == <>(a.pc = "done")
============================================================================
