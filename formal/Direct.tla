------------------------------ MODULE Direct -------------------------------
EXTENDS Naturals
\* A public client, one selected account, and two sequential holders of its
\* exclusive lock. Identity checks and atomic writes are abstract outcomes.
VARIABLE d

Init ==
    \E prior \in BOOLEAN :
        d = [pc |-> "start", prior |-> prior, callback |-> "none",
             exchanged |-> FALSE, result |-> "none", installed |-> FALSE,
             plan |-> FALSE, current |-> "none", rotations |-> 0,
             pending |-> FALSE, renewal |-> "none", sends |-> 0,
             uses |-> 0, token |-> "none", retry |-> FALSE]

\* "issued" is an exact client ID on a matching, fresh callback.
\* "retained" means a returning callback omitted the unchanged client.
Bound(c) == c = "issued" \/ (d.prior /\ c = "retained")
Callback ==
    /\ d.pc = "start"
    /\ \E c \in {"issued","retained","wrongClient","staleState","denied"} :
       d' = [d EXCEPT !.callback = c,
             !.exchanged = Bound(c),
             !.pc = IF Bound(c) THEN "identity" ELSE "done"]

Valid(r) == r \in {"idOnly","granted"}
Identity ==
    /\ d.pc = "identity"
    /\ \E r \in {"badSignature","badAudience","badNonce","expired","differentUser",
                  "idOnly","granted"} :
        d' = [d EXCEPT !.result = r, !.installed = Valid(r), !.plan = r = "granted",
              !.pc = IF r = "granted" THEN "select" ELSE "done"]

\* Check the chosen registration under the lock. NextHolder checks it again.
Select ==
    /\ d.pc = "select"
    /\ \E cur \in {"ready","nearExpiry","replaced","signedOut"} :
       d' = [d EXCEPT !.current = cur, !.token = IF cur = "ready" THEN "current" ELSE "none",
             !.pc = IF cur = "nearExpiry" THEN "intent"
                    ELSE IF cur = "ready" THEN "use" ELSE "done"]

Intent ==
    /\ d.pc = "intent"
    /\ d' = [d EXCEPT !.pending = TRUE, !.pc = "renew"]

Renew ==
    /\ d.pc = "renew"
    /\ \E r \in {"rotated","scopeLoss","revoked","unknown","temporary"} :
       d' = [d EXCEPT !.renewal = r, !.rotations = @ + 1,
             !.token = IF r = "rotated" THEN "new" ELSE "none",
             !.pending = r = "unknown",
             !.pc = IF r = "rotated" THEN "use" ELSE "next"]

Use ==
    /\ d.pc = "use"
    /\ d' = [d EXCEPT !.sends = @ + 1, !.uses = @ + 1,
              !.pc = IF d.uses = 0 THEN "next" ELSE "done"]

\* A second process arrives after the first releases the lock. A pending
\* rotation cannot be replayed. A lost grant cannot be used. We stop
\* after a temporary failure rather than modeling a later manual retry.
NextHolder ==
    /\ d.pc = "next"
    /\ \E change \in {"same","replaced","logout"} :
       LET ok == d.uses = 1 /\ change = "same" /\ ~d.pending
       IN d' = [d EXCEPT !.retry = (change = "same"),
           !.pc = IF ok THEN "use" ELSE "done"]

Next == Callback \/ Identity \/ Select \/ Intent \/ Renew \/ Use \/ NextHolder
        \/ (d.pc = "done" /\ UNCHANGED d)
Spec == Init /\ [][Next]_d /\ WF_d(Next)

Registration == d.exchanged => (d.callback = "issued" \/ (d.prior /\ d.callback = "retained"))
VerifiedIdentity == d.installed => (d.exchanged /\ d.result \in {"granted","idOnly"})
PlanConsent == d.plan => (d.installed /\ d.result = "granted")
Selection == d.sends > 0 => (d.plan /\ d.current \in {"ready","nearExpiry"})
Reservation == d.pc = "renew" => d.pending
NoReplay == d.rotations <= 1 /\ (d.renewal = "unknown" => (d.pending /\ d.sends = 0))
NoSuperseded == (d.sends > 0 /\ d.current = "nearExpiry") =>
                (d.renewal = "rotated" /\ d.token = "new")
SecondHolder == d.sends <= 2 /\ (d.sends = 2 => d.retry)
Progress == (d.pc = "done" /\ d.retry /\ (d.current = "ready" \/ d.renewal = "rotated"))
            => d.sends = 2
Terminates == <>(d.pc = "done")
============================================================================
