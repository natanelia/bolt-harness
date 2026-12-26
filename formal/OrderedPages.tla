-------------------------- MODULE OrderedPages -----------------------------
EXTENDS Naturals
\* Three windows contain 123, 345 and 567. The shared byte lets the
\* foreground decide split matches. The worker sees only fresh bytes.
\* The decimal trace is a byte sequence, not a digest implementation.
VARIABLE p
Prefix == <<0, 123, 12345, 1234567>>

Init ==
    p = [pc |-> "read", screened |-> 0, sent |-> 0, consumed |-> 0,
         carry |-> 0, stream |-> 0, failed |-> FALSE, joined |-> FALSE,
         recheck |-> "none", released |-> FALSE]

Screen ==
    /\ p.pc = "read"
    /\ p.screened = p.sent
    /\ p.screened < 3
    /\ p' = [p EXCEPT !.screened = p.screened + 1]

Submit ==
    /\ p.pc = "read"
    /\ p.screened > p.sent
    /\ p.sent = p.consumed
    /\ p' = [p EXCEPT !.sent = p.screened,
             !.carry = IF p.screened = 3 THEN 0 ELSE 2 * p.screened + 1,
             !.pc = IF p.screened = 3 THEN "drain" ELSE "read"]

Consume ==
    /\ p.sent > p.consumed
    /\ LET next == IF p.consumed = 0 THEN 123
                   ELSE p.stream * 100 + (IF p.consumed = 1 THEN 45 ELSE 67)
       IN p' = [p EXCEPT !.consumed = p.consumed + 1, !.stream = next]

\* Reading, screening or transferring the next window may fail. Drain
\* outstanding work with the submission channel closed before returning.
Fail ==
    /\ p.pc = "read"
    /\ p' = [p EXCEPT !.pc = "drain", !.failed = TRUE]

Join ==
    /\ p.pc = "drain"
    /\ p.sent = p.consumed
    /\ p' = [p EXCEPT !.joined = TRUE,
             !.pc = IF p.failed THEN "done" ELSE "check"]

Check ==
    /\ p.pc = "check"
    /\ \E status \in {"same", "changed", "unavailable"} :
        p' = [p EXCEPT !.recheck = status, !.released = status = "same", !.pc = "done"]

Next == Screen \/ Submit \/ Consume \/ Fail \/ Join \/ Check
        \/ (p.pc = "done" /\ UNCHANGED p)
Spec == Init /\ [][Next]_p /\ WF_p(Next)
Bounds == p.consumed <= p.sent /\ p.sent <= p.screened /\ p.screened <= 3
Capacity == p.sent - p.consumed <= 1 /\ p.screened - p.sent <= 1
Carry == p.carry = (CASE p.sent = 1 -> 3 [] p.sent = 2 -> 5 [] OTHER -> 0)
Order == p.stream = Prefix[p.consumed + 1]
Drained == p.joined => p.consumed = p.sent
Joined == p.pc \in {"check", "done"} => p.joined
Complete == p.pc = "check" => ~p.failed /\ p.consumed = 3
Stopped == p.failed => p.pc \in {"drain", "done"}
Fresh == p.released => p.recheck = "same" /\ ~p.failed /\ p.joined
Delivered == p.recheck = "same" => p.released
Terminates == <>(p.pc = "done")
============================================================================
