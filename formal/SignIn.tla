--------------------------- MODULE SignIn ---------------------------------
\* Ordinary login and the first decision of a new standalone guest repair.
\* "ready" admits the next stage, never proves entitlement or spends quota.
\* BoltAgent checks the later intent and dispatch protocol.
VARIABLE a
Modes == {"browser", "manual", "status", "repair", "attached", "check"}
Places == {"ci", "tty", "redirected"}
Methods == {"signedOut", "chatgpt", "noGrant", "unknown"}

Init ==
    \E m \in Modes, p \in Places :
        a = [pc |-> "entry", mode |-> m, place |-> p,
             first |-> "none", last |-> "none", screen |-> FALSE,
             login |-> "none", guest |-> FALSE, reproduced |-> FALSE,
             signed |-> FALSE, ready |-> FALSE]

Interactive(c) == c.mode \in {"browser", "manual"}
NeedsProfile(c) == c.mode \notin {"attached", "check"}
Eligible(c) == c.place # "ci" /\ (~Interactive(c) \/ c.place = "tty")
CanOpen(c, m) == Interactive(c) /\ m = "signedOut"
IsChat(m) == m = "chatgpt"

Enter ==
    /\ a.pc = "entry"
    /\ a' = [a EXCEPT !.pc = IF NeedsProfile(a) /\ Eligible(a)
                              THEN "probe" ELSE "done"]

Probe ==
    /\ a.pc = "probe"
    /\ \E m \in Methods :
        a' = [a EXCEPT !.first = m,
              !.signed = a.mode # "repair" /\ IsChat(m),
              !.pc = IF CanOpen(a,m) THEN "begin"
                     ELSE IF a.mode = "repair" /\ IsChat(m)
                          THEN "baseline" ELSE "done"]

StartLogin ==
    /\ a.pc = "begin"
    /\ \E result \in {"success", "error", "cancelled", "timeout"} :
        a' = [a EXCEPT !.screen = TRUE, !.login = result,
              !.pc = IF result = "success" THEN "confirm" ELSE "done"]

Baseline ==
    /\ a.pc = "baseline"
    /\ \E ok \in BOOLEAN :
        a' = [a EXCEPT !.guest = TRUE, !.reproduced = ok,
              !.pc = IF ok THEN "confirm" ELSE "done"]

\* The grant can change while login or the baseline is in progress.
Confirm ==
    /\ a.pc = "confirm"
    /\ \E m \in Methods :
        a' = [a EXCEPT !.last = m, !.pc = "done",
              !.signed = a.screen /\ IsChat(m),
              !.ready = a.guest /\ IsChat(m)]

Next == Enter \/ Probe \/ StartLogin \/ Baseline \/ Confirm
        \/ (a.pc = "done" /\ UNCHANGED a)
Spec == Init /\ [][Next]_a /\ WF_a(Next)

NoProfile == a.first # "none" =>
             (a.mode \notin {"attached","check"} /\ a.place # "ci")
OnlyTerminal == a.screen =>
                (a.place = "tty" /\ a.mode \in {"browser", "manual"})
Preserve == a.screen => a.first = "signedOut"
NoAutomaticLogin == a.mode \in {"repair","status"} => ~a.screen
NoFalseSignIn == a.signed =>
                 (a.mode # "repair" /\
                  IF a.screen THEN a.login = "success" /\ a.last = "chatgpt"
                              ELSE a.first = "chatgpt")
NoRetry == a.login \in {"cancelled","error","timeout"} =>
           (a.pc = "done" /\ a.last = "none" /\ ~a.signed)
BeforeGuest == a.guest => (a.mode = "repair" /\ a.first = "chatgpt")
AfterGuest == a.ready =>
              (a.guest /\ a.reproduced /\ a.last = "chatgpt")
CanProceed == (a.pc = "done" /\ a.guest /\ a.reproduced /\ a.last = "chatgpt")
              => a.ready
Terminates == <>(a.pc = "done")
============================================================================
