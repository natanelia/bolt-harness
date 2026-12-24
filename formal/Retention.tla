---------------------------- MODULE Retention -------------------------------
EXTENDS Naturals
VARIABLE h
\* Compact an expired task to a small receipt, or purge it entirely.
\* Only a matching fresh preview may be applied. Readers and recovery win.
Init ==
    \E age \in {"live","evidenceExpired","receiptExpired"}, forget \in BOOLEAN :
        h = [pc |-> "preview", age |-> age, forget |-> forget,
             action |-> "keep", change |-> "none", exclusive |-> FALSE,
             approved |-> FALSE, summary |-> FALSE, journal |-> TRUE,
             derived |-> TRUE, revoked |-> FALSE, usable |-> TRUE]

Preview ==
    /\ h.pc = "preview"
    /\ h' = [h EXCEPT !.action =
                IF h.forget \/ h.age = "receiptExpired" THEN "purge"
                ELSE IF h.age = "evidenceExpired" THEN "redact" ELSE "keep",
             !.pc = "confirm"]

Safe(c) == c = "none"
Confirm ==
    /\ h.pc = "confirm"
    /\ \E change \in {"none","newReview","pin","child","unresolved","otherPolicy","changedBytes"},
           lease, consent \in BOOLEAN :
        LET ok == h.action # "keep" /\ lease /\ consent /\ Safe(change)
        IN h' = [h EXCEPT !.change = change, !.exclusive = lease,
                 !.approved = consent, !.pc = IF ok THEN "commit" ELSE "done"]

Install ==
    /\ h.pc = "commit"
    /\ \E sync \in BOOLEAN :
       h' = [h EXCEPT !.summary = h.action = "redact" /\ sync,
             !.pc = IF h.action = "purge" \/ sync THEN "derived" ELSE "done"]

DropDerived ==
    /\ h.pc = "derived"
    /\ \E crash \in BOOLEAN :
        h' = [h EXCEPT !.derived = FALSE, !.usable = FALSE,
              !.pc = IF crash THEN "done" ELSE "journal"]

DropJournal ==
    /\ h.pc = "journal"
    /\ h' = [h EXCEPT !.journal = FALSE, !.pc = "done"]

\* A manual revocation can crash before deleting the suggestion.
Revoke ==
    /\ h.pc = "preview"
    /\ \E crash \in BOOLEAN :
        h' = [h EXCEPT !.revoked = TRUE, !.derived = crash,
              !.usable = FALSE, !.pc = "done"]

Next == Preview \/ Confirm \/ Install \/ DropDerived \/ DropJournal \/ Revoke
        \/ (h.pc = "done" /\ UNCHANGED h)
Spec == Init /\ [][Next]_h /\ WF_h(Next)
Permitted == h.pc = "commit" => (h.approved /\ h.action # "keep")
Quiescent == h.pc = "commit" => h.exclusive
Hold == h.pc = "commit" => h.change = "none"
NoLoss == ~h.journal => (h.forget \/ h.age = "receiptExpired" \/
           (h.age = "evidenceExpired" /\ h.summary))
NoOrphan == ~h.journal => ~h.derived
Revocation == h.revoked => ~h.usable
NoRevival == h.usable => (h.journal /\ h.derived)
Terminates == <>(h.pc = "done")
============================================================================
