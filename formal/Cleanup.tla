---------------------------- MODULE Cleanup ---------------------------------
EXTENDS Naturals
\* One post-crash observation and at most one explicitly approved removal.
\* A previous durable intent can outlive a lost reply. The observed engine
\* and container identifiers are stable throughout an individual daemon call.
VARIABLE c
Init ==
    \E previous \in BOOLEAN :
        c = [pc |-> "inspect", intent |-> previous, target |-> "none",
             approval |-> "none", change |-> "none", sent |-> FALSE,
             reply |-> "none", proof |-> "none", saved |-> FALSE,
             resolved |-> FALSE, verified |-> FALSE]

Safe(t) == t \in {"unused","stopped"}
Inspect ==
    /\ c.pc = "inspect"
    /\ \E target \in {"unused","stopped","active","other","absent","duplicate","newEngine"} :
        LET resume == c.intent /\ target = "absent"
        IN c' = [c EXCEPT !.target = target,
                  !.pc = IF resume THEN "confirm" ELSE IF Safe(target) THEN "bind" ELSE "done"]

Bind ==
    /\ c.pc = "bind"
    /\ \E approval \in {"exact","preview","oldInvocation","otherId"} :
        LET ok == approval = "exact"
        IN c' = [c EXCEPT !.approval = approval, !.pc = IF ok THEN "reserve" ELSE "done"]

Reserve ==
    /\ c.pc = "reserve"
    /\ \E durable \in BOOLEAN :
        c' = [c EXCEPT !.intent = @ \/ durable,
                  !.pc = IF c.intent \/ durable THEN "check" ELSE "done"]

Check ==
    /\ c.pc = "check"
    /\ \E change \in {"none","restart","newEngine","newReceipt","revoked","cancelled","priorProof"} :
        LET ok == change = "none"
        IN c' = [c EXCEPT !.change = change, !.pc = IF ok THEN "remove" ELSE "done"]

Remove ==
    /\ c.pc = "remove"
    /\ \E reply \in {"matching","lost","wrongId","busy"} :
        c' = [c EXCEPT !.sent = TRUE, !.reply = reply,
                   !.pc = IF reply = "matching" THEN "confirm" ELSE "done"]

Confirm ==
    /\ c.pc = "confirm"
    /\ \E proof \in {"absent","newEngine","idPresent","labelPresent","unknown"} :
        c' = [c EXCEPT !.proof = proof, !.pc = IF proof = "absent" THEN "persist" ELSE "done"]

Persist ==
    /\ c.pc = "persist"
    /\ \E saved \in BOOLEAN :
        c' = [c EXCEPT !.saved = saved, !.resolved = saved, !.pc = "done"]

Next == Inspect \/ Bind \/ Reserve \/ Check \/ Remove \/ Confirm \/ Persist
        \/ (c.pc = "done" /\ UNCHANGED c)
Spec == Init /\ [][Next]_c /\ WF_c(Next)
Identity == c.sent => c.target \in {"unused","stopped"}
Explicit == c.sent => c.approval = "exact"
Durable == (c.sent \/ c.pc = "confirm") => c.intent
Fresh == c.sent => c.change = "none"
NoReplay == c.target = "absent" => ~c.sent
Acknowledged == (c.sent /\ c.pc = "confirm") => c.reply = "matching"
Absent == c.resolved => c.proof = "absent"
Persisted == c.resolved => c.saved
NoUpgrade == ~c.verified
Terminates == <>(c.pc = "done")
============================================================================
