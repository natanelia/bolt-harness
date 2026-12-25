---------------------------- MODULE RetryOrder ----------------------------
EXTENDS Naturals, Sequences
\* One edit after a complete frozen baseline. Distinct integers stand
\* for the approved files. 0 means no regression to promote. No evidence
\* or guest permission crosses the preceding edit boundary.
VARIABLE t
Full == <<1,2,3>>
Front(n) == CASE n = 3 -> <<3,1,2>>
              [] n = 2 -> <<2,1,3>>
              [] OTHER -> Full
Init ==
    t = [pc |-> "edit", source |-> "none", left |-> 0, order |-> <<>>,
         reserved |-> 0, seen |-> <<>>, last |-> "none", reported |-> <<>>,
         hint |-> 0, approved |-> FALSE, result |-> "none"]

Edit ==
    /\ t.pc = "edit"
    /\ \E prior \in {"none","primary","otherTask","disabled","two","three"} :
       \E available \in {2,3} :
       LET choice == CASE prior = "two" -> 2
                       [] prior = "three" -> 3
                       [] OTHER -> 0
           enough == available >= Len(Full)
       IN t' = [t EXCEPT !.source = prior, !.left = available,
                !.order = Front(choice), !.reserved = IF enough THEN Len(Full) ELSE 0,
                !.pc = IF enough THEN "observe" ELSE "done"]

Observe ==
    /\ t.pc = "observe"
    /\ \E event \in {"pass","failure","missing","wrongFile","revoked"} :
       LET member == t.order[Len(t.seen)+1]
           valid == event \in {"pass","failure"}
           next == IF valid THEN Append(t.seen,member) ELSE t.seen
           failed == event = "failure"
           full == Len(next) = Len(Full)
           final == ~valid \/ failed \/ full
           result == IF ~valid THEN "unknown" ELSE
                     IF failed THEN "rejected" ELSE
                     IF full THEN "accepted" ELSE "none"
       IN t' = [t EXCEPT !.last = event, !.seen = next,
                !.approved = valid /\ ~failed /\ full, !.result = result,
                !.reported = IF full THEN Full ELSE next,
                !.hint = IF failed /\ member > 1 THEN member ELSE 0,
                !.pc = IF final THEN "done" ELSE "observe"]

Next == Edit \/ Observe \/ (t.pc = "done" /\ UNCHANGED t)
Spec == Init /\ [][Next]_t /\ WF_t(Next)

Ordered == t.pc # "edit" =>
    t.order = (CASE t.source = "two" -> <<2,1,3>>
                 [] t.source = "three" -> <<3,1,2>>
                 [] OTHER -> <<1,2,3>>)
Capacity == t.reserved <= t.left /\ (t.pc = "observe" \/ t.seen # <<>> => t.reserved = 3)
Prefix == t.seen = SubSeq(t.order,1,Len(t.seen))
Accepted == t.approved <=> t.result = "accepted"
Complete == t.approved => Len(t.seen) = 3 /\ t.last = "pass"
Stop == t.result = "rejected" <=> t.last = "failure" /\ t.pc = "done"
Uncertain == t.last \in {"missing","wrongFile","revoked"} =>
    t.pc = "done" /\ t.result = "unknown" /\ ~t.approved /\ t.hint = 0
Canonical == t.reported = (IF Len(t.seen) = 3 THEN <<1,2,3>> ELSE t.seen)
NewHint == t.hint = (IF t.last = "failure" THEN
                         IF t.seen[Len(t.seen)] = 1 THEN 0 ELSE t.seen[Len(t.seen)]
                      ELSE 0)
Terminates == <>(t.pc = "done")
=============================================================================
