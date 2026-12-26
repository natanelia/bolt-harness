--------------------------- MODULE FrozenSelection ---------------------------
EXTENDS Naturals
\* One explicit capture, first disclosure and one follow-up. "match" represents
\* the full approved tree, including nonmatches. No snapshot or digest is a grant.
VARIABLE r

Differences == {"match","bytes","membership","identity","omissions","incomplete"}
Controls == {"ok","scope","policy","revoked","cancel","restart"}
ReleaseEvents == Controls \cup {"badSeal","lateWrite"}

Init ==
    r = [pc |-> "capture", input |-> "none", confirmation |-> "none", walks |-> 0,
         initialGate |-> "none", first |-> FALSE, held |-> FALSE,
         mode |-> "none", begin |-> "none", used |-> FALSE,
         change |-> "none", finalGate |-> "none", label |-> "none"]

Capture ==
    /\ r.pc = "capture"
    /\ \E input \in {"ok","implicit","denied","unsafe","incomplete","quota"} :
       LET ok == input = "ok"
       IN r' = [r EXCEPT !.input = input, !.walks = IF ok THEN 1 ELSE 0,
                         !.pc = IF ok THEN "confirm" ELSE "done"]

Confirm ==
    /\ r.pc = "confirm"
    /\ \E delta \in Differences :
       LET ready == delta = "match"
       IN r' = [r EXCEPT !.confirmation = delta, !.walks = r.walks + 1,
                         !.held = ready, !.pc = IF ready THEN "first" ELSE "done"]

\* The first result names the captured revision. A subsequent project write
\* cannot change it. All releases check the seal and the current authority.
First ==
    /\ r.pc = "first"
    /\ \E gate \in ReleaseEvents :
       LET show == gate \in {"ok","lateWrite"}
       IN r' = [r EXCEPT !.initialGate = gate, !.first = show, !.held = show,
                         !.pc = IF show THEN "choose" ELSE "done"]

Choose ==
    /\ r.pc = "choose"
    /\ \E mode \in {"history","currency","edit","narrow","provider","test"},
          gate \in Controls \cup {"differentRevision"} :
       LET kind == mode \in {"history","currency"}
           allow == kind /\ gate = "ok" /\ r.held
       IN r' = [r EXCEPT !.mode = mode, !.begin = gate, !.used = allow,
                         !.held = allow, !.pc = IF allow THEN "read" ELSE "done"]

\* History does not look at the changing project. Only a new complete
\* recheck can support a distinct currency claim. Neither grants other rights.
Read ==
    /\ r.pc = "read"
    /\ \E delta \in Differences :
       LET verify == r.mode = "currency"
           ready == ~verify \/ delta = "match"
       IN r' = [r EXCEPT !.change = delta, !.held = ready,
                         !.walks = IF verify THEN r.walks + 1 ELSE r.walks,
                         !.pc = IF ready THEN "release" ELSE "done"]

Release ==
    /\ r.pc = "release"
    /\ \E gate \in ReleaseEvents :
       LET old == r.mode = "history"
           show == gate = "ok" \/ (old /\ gate = "lateWrite")
           answer == IF old THEN "historical" ELSE "rechecked"
       IN r' = [r EXCEPT !.finalGate = gate, !.held = FALSE, !.pc = "done",
                         !.label = IF show THEN answer ELSE "none"]

Next == Capture \/ Confirm \/ First \/ Choose \/ Read \/ Release
        \/ (r.pc = "done" /\ UNCHANGED r)
Spec == Init /\ [][Next]_r /\ WF_r(Next)

TwoWalks == (r.held \/ r.first) =>
    r.input = "ok" /\ r.confirmation = "match" /\ r.walks >= 2
InitialRight == r.first => r.initialGate \in {"ok","lateWrite"}
NoGrant == r.used => r.mode \in {"history","currency"}
NewRequest == r.used => r.first /\ r.begin = "ok"
CurrentRight == r.label # "none" =>
    r.used /\ r.finalGate \in {"ok","lateWrite"}
Historical == (r.label # "none" /\ r.mode = "history") =>
    r.label = "historical" /\ r.walks = 2
Currency == r.label = "rechecked" =>
    r.mode = "currency" /\ r.walks = 3 /\ r.change = "match" /\ r.finalGate = "ok"
Disposed == r.pc = "done" => ~r.held
Terminates == <>(r.pc = "done")
=============================================================================
