------------------------------ MODULE Recheck ------------------------------
EXTENDS Naturals, FiniteSets
\* Begin at the end of a complete, screened first walk. The ordinary
\* two-walk fallback is a separate code path. A match here stands for
\* a fresh open, full read, closing name binding and group comparison.
VARIABLE s
Groups == 0..5
Issued == {g \in Groups : g < s.next}
Pending == Issued \ s.done
Exposed == s.stage \in {"preview","checked"}
Stopped == s.stage \in {"preview","checked","blocked","fallback"}

Init ==
    \E k \in {"live","pinned"} :
    \E good \in BOOLEAN :
        s = [kind |-> k, same |-> good, next |-> 0, done |-> {}, passed |-> {},
             stage |-> "ready", valid |-> TRUE]

Begin ==
    /\ s.stage = "ready"
    /\ s' = [s EXCEPT !.stage = IF s.kind = "live" THEN "publish"
         ELSE IF s.same THEN "check" ELSE "fallback"]

Claim ==
    /\ s.stage = "check" /\ s.valid /\ s.next \in Groups
    /\ Cardinality(Pending) < 4
    /\ s' = [s EXCEPT !.next = @ + 1]

Finish ==
    /\ s.stage = "check"
    /\ \E i \in Pending :
       \E ok \in BOOLEAN :
        s' = [s EXCEPT !.done = @ \cup {i},
                       !.passed = IF ok THEN @ \cup {i} ELSE @,
                       !.valid = s.valid /\ ok]

Join ==
    /\ s.stage = "check" /\ Pending = {}
    /\ (~s.valid \/ s.done = Groups)
    /\ s' = [s EXCEPT !.stage = IF s.valid THEN "publish" ELSE "blocked"]

Revoke ==
    /\ ~Stopped /\ s.valid
    /\ s' = [s EXCEPT !.valid = FALSE,
         !.stage = IF s.stage = "check" THEN "check" ELSE "blocked"]

Publish ==
    /\ s.stage = "publish" /\ s.valid
    /\ s' = [s EXCEPT !.stage = IF s.kind = "live" THEN "preview" ELSE "checked"]

Next == Begin \/ Claim \/ Finish \/ Join \/ Revoke \/ Publish \/ (Stopped /\ UNCHANGED s)
Spec == Init /\ [][Next]_s /\ WF_s(Next)

Bounded == Cardinality(Pending) <= 4 /\ s.passed \subseteq s.done /\ s.done \subseteq Issued
Joined == Stopped => Pending = {}
Current == Exposed => s.valid
Full == (s.stage = "checked") => s.same /\ s.kind = "pinned" /\ s.passed = Groups
Preview == (s.stage = "preview") => s.kind = "live" /\ Issued = {}
Terminates == <>Stopped
=============================================================================
