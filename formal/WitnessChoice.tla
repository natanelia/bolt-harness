---------------------------- MODULE WitnessChoice ----------------------------
EXTENDS Naturals
\* A developer reviews an incomplete contract. "null" is a JSON value.
\* "same" includes all bytes of the original file, even other cases.
\* Later evidence is checked against the completed plan and the delivered
\* private revision. One task may compare more than one revision.
VARIABLE w

Init ==
    w = [pc |-> "preview", draft |-> "none", supplied |-> "none",
         pending |-> FALSE, action |-> "none", input |-> "none",
         used |-> FALSE, frozen |-> "none", check |-> "none",
         verified |-> FALSE]

Preview ==
    /\ w.pc = "preview"
    /\ \E draft \in {"one","complete","many","unsafe","ambiguous","denied"} :
       LET eligible == draft = "one"
       IN w' = [w EXCEPT !.draft = draft,
                !.pc = IF eligible THEN "accept" ELSE "done"]

Accept ==
    /\ w.pc = "accept"
    /\ \E choice \in {"value","null","model","malformed","withheld"} :
       LET allowed == choice \in {"value","null"}
       IN w' = [w EXCEPT !.supplied = choice, !.pending = allowed,
                !.pc = IF allowed THEN "submit" ELSE "done"]

Submit ==
    /\ w.pc = "submit"
    /\ \E task \in {"check","fix","ask","clear","forget","rejected"} :
       LET apply == task \in {"check","fix"} /\ w.pending
       IN w' = [w EXCEPT !.action = task, !.pending = FALSE,
                !.pc = IF apply THEN "resolve" ELSE "done"]

Resolve ==
    /\ w.pc = "resolve"
    /\ \E file \in {"same","changed","unsupported","revoked","lost"} :
       LET valid == file = "same"
       IN w' = [w EXCEPT !.input = file, !.used = valid,
                !.frozen = IF valid THEN w.supplied ELSE "none",
                !.pc = IF valid THEN "grade" ELSE "done"]

Grade ==
    /\ w.pc = "grade"
    /\ \E result \in {"pass","wrong","missing","stale","changedAnswer","revoked"} :
       LET passed == result = "pass"
       IN w' = [w EXCEPT !.check = result, !.verified = passed, !.pc = "done"]

Next == Preview \/ Accept \/ Submit \/ Resolve \/ Grade \/ (w.pc = "done" /\ UNCHANGED w)
Spec == Init /\ [][Next]_w /\ WF_w(Next)

Reviewed == w.pc = "accept" => w.draft = "one"
Developer == w.pending => w.supplied \in {"value","null"}
Once == w.action # "none" => ~w.pending
Task == w.pc = "resolve" => w.action \in {"fix","check"}
Current == w.used => w.input = "same" /\ w.draft = "one"
Bound == w.used => w.frozen = w.supplied
Unchanged == ~w.used => w.frozen = "none"
Supported == w.verified => w.used /\ w.check = "pass"
Terminates == <>(w.pc = "done")
============================================================================
