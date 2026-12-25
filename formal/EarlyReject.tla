----------------------------- MODULE EarlyReject -----------------------------
EXTENDS Naturals
\* A single revision under a frozen function contract. Calls and structural
\* rows have separate origins. Only the controller can issue a rejection.
VARIABLE a
Init ==
    a = [pc |-> "read", stage |-> "none", host |-> "none", prior |-> "none",
         short |-> FALSE, launched |-> FALSE, calls |-> "none",
         current |-> FALSE, match |-> FALSE, replayed |-> FALSE,
         recorded |-> FALSE, accepted |-> FALSE, failed |-> FALSE]

Read ==
    /\ a.pc = "read"
    /\ \E phase \in {"base","change"} :
       \E structure \in {"pass","fail","missing","stale"} :
       \E prefix \in {"new","full","rejected","changed"} :
        LET allowed == structure \in {"fail","pass"}
            shortcut == structure = "fail" /\ prefix \in {"new","rejected"}
        IN a' = [a EXCEPT !.stage = phase, !.host = structure, !.prior = prefix,
                 !.short = shortcut,
                 !.pc = IF ~allowed THEN "done" ELSE IF shortcut THEN "replay" ELSE "guest"]

Guest ==
    /\ a.pc = "guest"
    /\ \E result \in {"pass","fail","startup","truncated","missing","injected"} :
       LET complete == result \in {"pass","fail"}
       IN a' = [a EXCEPT !.launched = TRUE, !.calls = result,
               !.pc = IF complete THEN "replay" ELSE "done"]

Replay ==
    /\ a.pc = "replay"
    /\ \E same \in BOOLEAN :
       \E agrees \in BOOLEAN :
        LET consistent == a.prior = "new" \/ (agrees /\ (a.prior = "full" \/ (a.prior = "rejected" /\ a.short)))
            known == same /\ consistent
            pass == a.host = "pass" /\ a.calls = "pass"
            negative == a.host = "fail" \/ a.calls = "fail"
        IN a' = [a EXCEPT !.current = same, !.match = consistent, !.replayed = agrees,
                !.recorded = known,
                !.accepted = known /\ pass /\ a.stage = "change",
                !.failed = known /\ negative /\ a.stage = "change",
                !.pc = "done"]

Next == Read \/ Guest \/ Replay \/ (a.pc = "done" /\ UNCHANGED a)
Spec == Init /\ [][Next]_a /\ WF_a(Next)

Inputs == (a.launched \/ a.short) => a.host \in {"fail","pass"}
Sufficient == a.short => a.host = "fail"
NoPriorLoss == a.short => a.prior \in {"new","rejected"}
Avoided == (a.host = "fail" /\ a.prior \in {"new","rejected"}) => ~a.launched
Inventory == a.recorded => ((a.short /\ a.calls = "none") \/ (a.launched /\ a.calls \in {"fail","pass"}))
ReplayBound == a.recorded => (a.current /\ (a.prior = "new" \/ (a.prior # "changed" /\ a.replayed)))
Complete == a.accepted => (a.recorded /\ a.stage = "change" /\ a.prior \in {"new","full"} /\ a.host = "pass" /\ a.launched /\ a.calls = "pass")
Failure == a.failed => (a.recorded /\ a.stage = "change" /\ (a.host = "fail" \/ a.calls = "fail"))
CannotExport == (a.recorded /\ a.stage = "change" /\ a.host = "fail") => a.failed
Terminates == <>(a.pc = "done")
=============================================================================
