--------------------------- MODULE LocalReset ----------------------------
EXTENDS Naturals
\* The optional CPU abort callback can run inside evaluation. A stopped
\* backend may still return text or leave partial state in its KV cache.
\* One active request and the first opportunity to bind the next one.
VARIABLE p

Init ==
    p = [pc |-> "poll", owner |-> "first", event |-> "open",
         latched |-> FALSE, returned |-> "none", delivered |-> FALSE,
         synced |-> FALSE, cleared |-> FALSE, reset |-> FALSE, failed |-> FALSE]

Poll ==
    /\ p.pc = "poll"
    /\ \E signal \in {"open", "disconnect", "extra", "pollError"} :
       p' = [p EXCEPT !.event = signal, !.latched = signal # "open", !.pc = "native"]

Return ==
    /\ p.pc = "native"
    /\ \E result \in {"text", "error"} :
       p' = [p EXCEPT !.returned = result, !.owner = "none",
             !.pc = IF p.latched THEN "sync" ELSE "finish"]

Sync ==
    /\ p.pc = "sync"
    /\ \E ok \in BOOLEAN :
       p' = [p EXCEPT !.synced = ok, !.failed = ~ok,
             !.pc = IF ok THEN "clear" ELSE "stop"]

Clear ==
    /\ p.pc = "clear"
    /\ \E outcome \in {"missingMemory", "clearFailure", "clear"} :
       LET ok == outcome = "clear"
       IN p' = [p EXCEPT !.cleared = ok, !.failed = ~ok,
                !.pc = IF ok THEN "reset" ELSE "stop"]

Reset ==
    /\ p.pc = "reset"
    /\ \E ok \in BOOLEAN :
       p' = [p EXCEPT !.reset = ok, !.failed = ~ok, !.latched = ~ok,
             !.pc = IF ok THEN "abandon" ELSE "stop"]

Complete ==
    /\ p.pc \in {"abandon", "finish"}
    /\ p' = [p EXCEPT !.delivered = p.pc = "finish" /\ p.returned = "text",
             !.pc = "ready"]

Reconnect ==
    /\ p.pc = "ready"
    /\ p' = [p EXCEPT !.owner = "next", !.pc = "next"]

Next == Poll \/ Return \/ Sync \/ Clear \/ Reset \/ Complete \/ Reconnect \/
        (p.pc \in {"stop", "next"} /\ UNCHANGED p)
Spec == Init /\ [][Next]_p /\ WF_p(Next)

Latched == p.event # "open" /\ ~p.reset => p.latched
Single == p.owner = CASE p.pc \in {"poll", "native"} -> "first"
                     [] p.pc = "next" -> "next"
                     [] OTHER -> "none"
Waited == p.pc = "clear" \/ p.cleared => p.synced
Emptied == p.pc = "reset" \/ p.reset => p.cleared
Discarded == p.delivered => p.event = "open" /\ p.returned = "text"
FailedClosed == p.failed => p.pc = "stop"
Reusable == p.pc \in {"ready","next"} =>
    ~p.latched /\ (p.event = "open" \/ (p.synced /\ p.cleared /\ p.reset))
Terminates == <>(p.pc \in {"stop","next"})
=============================================================================
