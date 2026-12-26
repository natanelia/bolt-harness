---------------------------- MODULE SearchGroup ----------------------------
EXTENDS Naturals, Sequences
\* One explicit search group in an agent program on a sealed selection.
\* A top-level named invocation and direct code have no wrapper cost.
\* tools.extension inside a program spends one of the same eight calls.
VARIABLE g
Shapes == {"pair","three","four","empty","solo","five","mixed","wrong","dup","bad"}
Terms(s) ==
    CASE s = "empty" -> <<>>
      [] s = "solo"  -> <<"one">>
      [] s = "five"  -> <<"one","aba","missing","ba","extra">>
      [] s = "dup"   -> <<"one","aba","one">>
      [] s = "bad"   -> <<"one","invalid">>
      [] s = "three" -> <<"aba","missing","ba">>
      [] s = "four"  -> <<"one","ba","missing","aba">>
      [] OTHER       -> <<"missing","one">>
Q == Terms(g.shape)
N == Len(Q)

\* "wrong" stands for a decoding failure, "mixed" for another selector
\* supplied alongside queries. "invalid" is an inadmissible literal.
Valid ==
    /\ g.shape # "mixed" /\ g.shape # "wrong"
    /\ N \in {2,3,4}
    /\ \A i \in 1..N : Q[i] # "invalid"
    /\ \A i,j \in 1..N : i = j \/ Q[i] # Q[j]

\* The selected file contains 25 lines of "ababa" and "one" once.
\* A second, unselected file contains "missing" once.
Count(key) ==
    CASE key = "aba" -> 25
      [] key = "ba"  -> 50
      [] key = "one" -> 1
      [] OTHER       -> 0
Result(key,n) == <<key,n,IF n > 24 THEN 24 ELSE n,n > 24>>

Init ==
    \E shape \in Shapes, start \in 0..8, wrap \in {0,1} :
      g = [pc |-> "entry", shape |-> shape, wrap |-> wrap,
           start |-> start, left |-> start, paid |-> FALSE, granted |-> FALSE,
           rows |-> <<>>, evidence |-> <<>>, check |-> "pending", sent |-> <<>>]

Enter ==
    /\ g.pc = "entry"
    /\ g' = IF g.left < g.wrap THEN [g EXCEPT !.pc = "done"]
            ELSE [g EXCEPT !.pc = "plan", !.left = g.left - g.wrap]

\* Validate all literals and reserve their entire cost before the callback.
Plan ==
    /\ g.pc = "plan"
    /\ g' = IF Valid /\ g.left >= N
            THEN [g EXCEPT !.pc = "before", !.paid = TRUE, !.left = g.left - N]
            ELSE [g EXCEPT !.pc = "done"]

Authorize ==
    /\ g.pc = "before"
    /\ \E allow \in {TRUE,FALSE} :
       g' = [g EXCEPT !.granted = allow, !.pc = IF allow THEN "read" ELSE "done"]

\* A deadline can stop the operation at each literal. An observed prefix
\* can have private evidence but cannot become a result for the client.
Interrupt ==
    /\ g.pc = "read"
    /\ g' = [g EXCEPT !.pc = "done"]
Read ==
    /\ g.pc = "read"
    /\ LET i == Len(g.rows) + 1
           key == Q[i]
           n == Count(key)
       IN g' = [g EXCEPT !.rows = Append(g.rows,Result(key,n)),
                        !.evidence = Append(g.evidence,<<key,n,"sealed">>),
                        !.pc = IF i = N THEN "complete" ELSE "read"]

\* Sample relevant changes after the last private lookup. Invalidity
\* at any point in the read is represented by the final guard outcome.
Check ==
    /\ g.pc = "complete"
    /\ \E event \in {"same","source","pack","revoked"} :
       g' = [g EXCEPT !.pc = "release", !.check = event]
Release ==
    /\ g.pc = "release"
    /\ g' = [g EXCEPT !.pc = "done", !.sent = IF g.check = "same" THEN g.rows ELSE <<>>]
Next == Enter \/ Plan \/ Authorize \/ Read \/ Interrupt \/ Check \/ Release
        \/ (g.pc = "done" /\ UNCHANGED g)
Spec == Init /\ [][Next]_g /\ WF_g(Next)

\* Independent, finite oracles for the original requests and expected
\* selected-only match counts, hit lengths and truncation flags.
Admissible == g.shape \in {"pair","three","four"} /\ g.start >= g.wrap + N
Atomic == (g.pc \notin {"entry","plan"}) => (g.paid = Admissible)
Budget ==
    LET outer == IF g.pc = "entry" \/ g.start = 0 THEN 0 ELSE g.wrap
        group == IF g.paid THEN N ELSE 0
    IN g.left + outer + group = g.start
Authorized == (g.pc = "read" \/ g.rows # <<>>) => (g.paid /\ g.granted)
Expected(key) ==
    CASE key = "missing" -> <<"missing",0,0,FALSE>>
      [] key = "one"     -> <<"one",1,1,FALSE>>
      [] key = "aba"     -> <<"aba",25,24,TRUE>>
      [] OTHER            -> <<"ba",50,24,TRUE>>
Results ==
    /\ Len(g.rows) <= N
    /\ \A i \in 1..Len(g.rows) : g.rows[i] = Expected(Q[i])
Evidence ==
    /\ Len(g.rows) = Len(g.evidence)
    /\ \A i \in 1..Len(g.rows) : g.evidence[i] = <<Q[i],Expected(Q[i])[2],"sealed">>
Guarded == g.sent # <<>> =>
    (g.pc = "done" /\ g.granted /\ g.check = "same" /\ Len(g.sent) = N /\ g.sent = g.rows)
Complete == (g.pc = "done" /\ g.check = "same") => Len(g.sent) = N
Terminates == <>(g.pc = "done")
============================================================================
