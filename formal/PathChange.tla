------------------------------- MODULE PathChange -------------------------------
EXTENDS Naturals
\* One sealed source and one adjacent protected behavior. Empty is a real
\* regular file. Missing keys are damaged input, never evidence of absence.
VARIABLE p
Init ==
    p = [pc |-> "grant", origin |-> "none", right |-> "none",
         requested |-> "none", observed |-> "none", batch |-> "none",
         before |-> "missing", candidate |-> "missing",
         installed |-> FALSE, after |-> "missing", neighbor |-> FALSE,
         accepted |-> FALSE, post |-> "none", export |-> FALSE, restored |-> "missing", host |-> FALSE]

Grant ==
    /\ p.pc = "grant"
    /\ \E kind \in {"create","edit","empty","delete","scope","read","protected",
                    "revoked","alias","missing","mode","parent","policy","overlap"} :
        LET permitted == kind \in {"create","edit","empty","delete","scope"}
            prior == IF kind = "create" THEN "absent" ELSE IF kind = "empty" THEN "empty" ELSE "bytes"
            right == IF kind \in {"scope","empty"} THEN "edit" ELSE kind
        IN p' = [p EXCEPT !.origin = kind, !.right = right, !.before = prior,
                          !.pc = IF permitted THEN "batch" ELSE "done"]

Batch ==
    /\ p.pc = "batch"
    /\ \E request \in {"create","delete","empty","edit"} :
       \E status \in {"ok","part","stale","otherDenied","mix","badHeader","duplicate","alias"} :
       LET allowed == (p.right = request \/ (p.right = "edit" /\ request = "empty"))
           next == IF request = "delete" THEN "absent" ELSE IF request = "empty" THEN "empty" ELSE "new"
           ready == allowed /\ status = "ok" /\ next # p.before
       IN p' = [p EXCEPT !.requested = request, !.batch = status, !.installed = ready,
               !.candidate = IF ready THEN next ELSE p.before,
               !.pc = IF ready THEN "observe" ELSE "done"]

Observe ==
    /\ p.pc = "observe"
    /\ \E evidence \in {"fresh","missing","wrongRevision","failed","stale"} :
       \E adjacent \in BOOLEAN :
        LET actual == IF evidence = "fresh" THEN p.candidate ELSE "missing"
            target == IF p.requested = "delete" THEN "absent" ELSE "present"
            known == actual # "missing"
            present == actual # "absent"
            correct == (target = "present") = present
            pass == known /\ correct /\ adjacent
        IN p' = [p EXCEPT !.observed = evidence, !.after = actual,
                !.neighbor = adjacent, !.accepted = pass,
                !.pc = IF pass THEN "propose" ELSE "done"]

Propose ==
    /\ p.pc = "propose"
    /\ \E post \in {"same","recreated","differentParent","alias","changedMode","otherChange","revoked"} :
        LET matches == post = "same"
        IN p' = [p EXCEPT !.export = matches, !.restored = IF matches THEN p.before ELSE "missing",
                !.post = post, !.pc = "done"]

Next == Grant \/ Batch \/ Observe \/ Propose \/ (p.pc = "done" /\ UNCHANGED p)
Spec == Init /\ [][Next]_p /\ WF_p(Next)

Authorized == p.requested # "none" => p.origin \in {"create","edit","empty","delete","scope"}
Removal == (p.installed /\ p.candidate = "absent") => (p.origin = "delete" /\ p.requested = "delete")
Separate == (p.installed /\ p.origin = "delete") => p.candidate = "absent"
Creation == (p.installed /\ p.before = "absent") => (p.origin = "create" /\ p.requested = "create")
Whole == p.installed => p.batch = "ok"
Unchanged == ~p.installed => p.candidate \in {"missing",p.before}
EmptyPresent == (p.installed /\ p.requested = "empty") => p.candidate = "empty"
Evidence == p.accepted => (p.installed /\ p.observed = "fresh" /\ p.neighbor /\ p.after = p.candidate)
Required == (p.observed = "fresh" /\ p.neighbor) => p.accepted
Current == p.export => (p.accepted /\ p.post = "same")
Inverse == p.export => p.restored = p.before
Inert == ~p.host
Terminates == <>(p.pc = "done")
================================================================================
