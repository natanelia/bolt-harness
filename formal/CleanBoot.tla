---------------------------- MODULE CleanBoot ----------------------------
EXTENDS Naturals

\* One sealed contract, two serial checks. Each fault may appear between
\* stages. A match means byte equality AND matching identity and scope.
VARIABLE c

Images == {"clean", "priorTask", "wrongPin"}
Changes == {"bytesOnly", "identity", "mode", "membership", "created", "revoked"}
Frames == {"complete", "malformed", "noReseed", "wrongRevision"}

Init ==
    \E image \in Images :
       c = [pc |-> "prepare", image |-> image, change |-> "none",
            round |-> 1, instance |-> 0, frame |-> "none",
            uses |-> 0, checked |-> 0, dirty |-> FALSE, stale |-> FALSE,
            incomplete |-> FALSE, reused |-> FALSE, verified |-> FALSE]

Clean(a) == a.image = "clean"
Current(a) == a.change = "none"
InputReady(a) == a.frame = "complete"
FreshId(a) == a.round
Reject == [c EXCEPT !.pc = "done"]

\* The input contract, base and permissions can change even after grading.
Drift ==
    /\ c.pc # "done" /\ c.change = "none"
    /\ \E reason \in Changes : c' = [c EXCEPT !.change = reason]

Prepare ==
    /\ c.pc = "prepare"
    /\ c' = IF Clean(c) THEN [c EXCEPT !.pc = "restore"] ELSE Reject

Restore ==
    /\ c.pc = "restore"
    /\ c' = IF Current(c)
             THEN [c EXCEPT !.pc = "input", !.instance = FreshId(c)]
             ELSE Reject

Receive ==
    /\ c.pc = "input"
    /\ \E f \in Frames :
        c' = [c EXCEPT !.frame = f, !.pc = "run"]

\* Monitor what was true at execution time independently of the guard.
Run ==
    /\ c.pc = "run"
    /\ c' = IF Current(c) /\ InputReady(c)
             THEN [c EXCEPT !.pc = "result", !.uses = @ + 1,
                    !.dirty = @ \/ c.image # "clean",
                    !.stale = @ \/ c.change # "none",
                    !.incomplete = @ \/ c.frame # "complete",
                    !.reused = @ \/ c.instance # c.round]
             ELSE Reject

\* A correct observation denotes the required failure on the base or
\* every expected pass on the candidate, with the frozen inventory.
Result ==
    /\ c.pc = "result"
    /\ \E r \in {"correct", "missing", "different"} :
        c' = IF r # "correct" THEN Reject
             ELSE [c EXCEPT !.checked = @ + IF r = "correct" THEN 1 ELSE 0,
                    !.pc = IF c.round = 1 THEN "restore" ELSE "delivery",
                    !.round = 2, !.frame = "none", !.instance = 0]

Deliver ==
    /\ c.pc = "delivery"
    /\ c' = [c EXCEPT !.pc = "done", !.verified = Current(c)]

Next == Drift \/ Prepare \/ Restore \/ Receive \/ Run \/ Result \/ Deliver
        \/ (c.pc = "done" /\ UNCHANGED c)
Spec == Init /\ [][Next]_c /\ WF_c(Next)

NoContamination == ~c.dirty
FreshGuest == ~c.reused
FullInput == ~c.incomplete
FreshAuthority == ~c.stale
FreshDelivery == c.verified => c.change = "none"
CompleteEvidence == c.verified => (c.uses = 2 /\ c.checked = 2)
Bounded == c.checked <= c.uses /\ c.uses <= 2
Terminates == <>(c.pc = "done")
============================================================================
