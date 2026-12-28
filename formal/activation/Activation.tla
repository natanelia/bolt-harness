--------------------------- MODULE Activation ---------------------------
EXTENDS Naturals
\* Two independently authenticated requests to a lazy CPU worker. One
\* digest spans two blocks. Model paths and content identities are opaque.
VARIABLE p

Init ==
    p = [pc |-> "frame", turn |-> 1, granted |-> 0, asked |-> TRUE,
         hashed |-> 0, fresh |-> 0, equal |-> TRUE, stable |-> TRUE,
         stop |-> FALSE, failed |-> FALSE, verified |-> FALSE,
         handle |-> "none", closed |-> TRUE, outcome |-> "none"]

Frame ==
    /\ p.pc = "frame"
    /\ \E auth \in BOOLEAN :
       LET start == p.asked /\ auth
       IN p' = [p EXCEPT !.granted = IF auth THEN p.turn ELSE 0,
                !.pc = IF start THEN "read" ELSE "done",
                !.outcome = IF start THEN "none" ELSE "withheld"]

Read ==
    /\ p.pc = "read"
    /\ \E event \in {"data", "eof", "cancel", "changed", "wrong"} :
       LET bad == event \in {"eof", "changed"}
           cancel == event = "cancel"
           advance == ~bad /\ ~cancel
       IN p' = [p EXCEPT
          !.hashed = IF advance THEN @ + 1 ELSE @,
          !.fresh = IF advance THEN @ + 1 ELSE @,
          !.equal = @ /\ event # "wrong", !.stable = @ /\ event # "changed",
          !.failed = bad, !.stop = cancel,
          !.pc = CASE bad -> "poison" [] cancel -> "aborted"
                   [] p.hashed = 1 -> "digest" [] OTHER -> "read"]

Digest ==
    /\ p.pc = "digest"
    /\ \E event \in {"ok", "cancel", "moved"} :
       LET intact == p.stable /\ event # "moved"
           abandon == event = "cancel"
           valid == intact /\ p.equal /\ p.hashed = 2
       IN p' = [p EXCEPT !.stable = intact, !.stop = abandon,
                 !.failed = ~abandon /\ ~valid, !.verified = ~abandon /\ valid,
                 !.pc = CASE abandon -> "aborted" [] valid -> "native" [] OTHER -> "poison"]

Construct ==
    /\ p.pc = "native"
    /\ \E result \in {"loaded", "libraryEOF", "error"} :
       LET success == result = "loaded"
       IN p' = [p EXCEPT !.failed = ~success,
                 !.handle = IF success THEN "loading" ELSE "none",
                 !.closed = ~success,
                 !.pc = IF success THEN "inspect" ELSE "poison"]

Inspect ==
    /\ p.pc = "inspect"
    /\ \E event \in {"ok", "cancel", "changed"} :
       LET keep == event = "ok"
       IN p' = [p EXCEPT !.stop = event = "cancel",
                 !.stable = @ /\ event # "changed",
                 !.failed = event = "changed",
                 !.handle = IF keep THEN "installed" ELSE "loading",
                 !.outcome = IF keep THEN "ready" ELSE "none",
                 !.pc = IF keep THEN "done" ELSE "close"]

Close ==
    /\ p.pc = "close"
    /\ \E clean \in BOOLEAN :
       LET safe == clean /\ p.stop
       IN p' = [p EXCEPT !.closed = clean,
                 !.failed = @ \/ ~clean,
                 !.handle = IF clean THEN "none" ELSE "uncertain",
                 !.pc = IF safe THEN "aborted" ELSE "poison"]

Settle ==
    /\ p.pc \in {"aborted", "poison"}
    /\ LET resume == (p.pc = "aborted") /\ p.turn = 1
       IN p' = [p EXCEPT !.pc = IF resume THEN "idle" ELSE "done",
                !.outcome = IF p.failed THEN "blocked" ELSE "cancelled"]

Follow ==
    /\ p.pc = "idle"
    /\ \E requested \in BOOLEAN, same \in BOOLEAN :
       p' = [p EXCEPT !.asked = requested, !.turn = 2,
              !.pc = IF requested THEN "frame" ELSE "done",
              !.granted = 0, !.hashed = 0, !.fresh = 0,
              !.equal = same, !.stable = TRUE, !.stop = FALSE, !.verified = FALSE]

Next == Frame \/ Read \/ Digest \/ Construct \/ Inspect \/ Close \/ Settle \/ Follow
        \/ (p.pc = "done" /\ UNCHANGED p)
Spec == Init /\ [][Next]_p /\ WF_p(Next)

Authority == p.pc \in {"read", "digest", "native", "inspect", "close"}
             => p.granted = p.turn /\ p.asked
Restart == p.pc \in {"frame", "read", "digest", "native"} => p.hashed = p.fresh
Verified == p.pc \in {"native", "inspect"} \/ p.handle = "installed"
            => p.verified /\ p.hashed = 2 /\ p.fresh = 2 /\ p.equal /\ p.stable
Protected == p.handle = "installed"
             => p.pc = "done" /\ p.outcome = "ready" /\ ~p.stop /\ ~p.failed
Isolated == p.pc \in {"idle", "aborted", "frame", "read", "digest", "native"}
            => p.handle = "none" /\ p.closed
NoRetry == p.failed => p.pc \in {"close", "poison", "done"}
Recoverable == p.turn = 1 /\ p.stop /\ ~p.failed /\ p.closed => p.pc # "done"
NoDispatch == ~p.asked => p.pc = "done" /\ p.outcome = "cancelled"
Settled == p.pc = "done" /\ p.failed => p.outcome = "blocked"
Terminates == <>(p.pc = "done")
=============================================================================
