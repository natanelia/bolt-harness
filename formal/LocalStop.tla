--------------------------- MODULE LocalStop -----------------------------
EXTENDS Naturals
\* One authenticated local connection. Two prompt batches and a token.
\* A native evaluation can outlive the controller. Its next checkpoint
\* must drop the request. The next connection has a new callback.
VARIABLE p

Init ==
    p = [pc |-> "plan", grant |-> "pending", sent |-> FALSE,
         started |-> 0, completed |-> 0, closed |-> "none", at |-> 0,
         callback |-> "none", message |-> "none", proposed |-> FALSE,
         dispatch |-> FALSE, finished |-> FALSE]

Bind ==
    /\ p.pc = "plan"
    /\ \E grant \in {"ready","noMemory","mismatch","denied"} :
       LET ok == grant = "ready"
       IN p' = [p EXCEPT !.grant = grant, !.sent = ok,
               !.callback = IF ok THEN "first" ELSE "none",
               !.pc = IF ok THEN "before" ELSE "reset"]

Before ==
    /\ p.pc = "before"
    /\ \E event \in {"open","closed","extra"} :
       LET ok == event = "open"
       IN p' = [p EXCEPT !.closed = IF ok THEN "none" ELSE event,
                !.at = IF ok THEN 0 ELSE p.started,
                !.started = IF ok THEN @ + 1 ELSE @,
                !.pc = IF ok THEN "native" ELSE "reset"]

Return ==
    /\ p.pc = "native"
    /\ \E event \in {"open","interrupt","error"} :
       LET ok == event = "open"
           next == IF p.started = 3 THEN "parse" ELSE "before"
       IN p' = [p EXCEPT !.closed = IF ok THEN "none" ELSE event,
                !.at = IF ok THEN 0 ELSE p.started, !.completed = @ + 1,
                !.pc = IF ok THEN next ELSE "reset"]

Decode ==
    /\ p.pc = "parse"
    /\ \E shape \in {"one","truncated","duplicate","oversize","cancelled","badAction","revoked"} :
       LET complete == shape \in {"one","badAction","revoked"}
       IN p' = [p EXCEPT !.message = shape, !.proposed = complete,
                !.pc = IF complete THEN "controller" ELSE "reset"]

Controller ==
    /\ p.pc = "controller"
    /\ \E event \in {"accepted","cancelled","lost"} :
       LET valid == p.message = "one" /\ event = "accepted"
       IN p' = [p EXCEPT !.finished = event = "accepted", !.dispatch = valid,
                !.pc = "reset"]

Reset ==
    /\ p.pc = "reset"
    /\ p' = [p EXCEPT !.callback = "none", !.pc = "reconnect"]

Reconnect ==
    /\ p.pc = "reconnect"
    /\ p' = [p EXCEPT !.callback = "fresh", !.pc = "done"]

Next == Bind \/ Before \/ Return \/ Decode \/ Controller \/ Reset \/ Reconnect \/
        (p.pc = "done" /\ UNCHANGED p)
Spec == Init /\ [][Next]_p /\ WF_p(Next)

Permitted == p.sent => p.grant = "ready"
Bound == p.pc \in {"before","native","parse","controller"} => p.sent /\ p.callback = "first"
Single == p.started = p.completed + (IF p.pc = "native" THEN 1 ELSE 0) /\ p.started <= 3
Stopped == p.closed # "none" =>
    p.started = p.at /\ p.pc \in {"reset","reconnect","done"} /\ ~p.proposed /\ ~p.dispatch
Complete == p.proposed => p.completed = 3 /\ p.message \in {"one","badAction","revoked"}
Authorized == p.dispatch => p.finished /\ p.proposed /\ p.message = "one"
Cleared == p.pc = "reconnect" => p.callback = "none"
Fresh == p.pc = "done" => p.callback = "fresh"
Terminates == <>(p.pc = "done")
=============================================================================
