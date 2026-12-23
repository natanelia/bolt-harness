------------------------------ MODULE Citation ------------------------------
EXTENDS Naturals
\* Proposed attached-session shortcut. Abstract each selected file by the
\* shape of its literal hits. The second file may invalidate a unique match.
VARIABLE c
Shapes == {"none", "short", "long", "overlap", "several"}
Modes == {"requested", "plain", "edit", "standalone"}
Changes == {"stable", "first", "second", "membership"}
Init ==
    \E x,y \in Shapes, route \in Modes :
        c = [pc |-> "first", one |-> x, two |-> y, mode |-> route,
             count |-> 0, choice |-> 0, disclosed |-> 0,
             change |-> "stable", delivered |-> 0]

\* The existing search counts non-overlapping hits. A saturated count
\* suffices for eligibility. "overlap" has two possible starts but one
\* non-overlapping match. "long" means more than 1,024 source bytes.
Hits(s) == IF s = "none" THEN 0 ELSE IF s = "several" THEN 2 ELSE 1
Fits(s) == s # "long"
Unambiguous(s) == s # "overlap"
Choose(s, path) ==
    IF Hits(s) = 1 /\ Fits(s) /\ Unambiguous(s) THEN path ELSE 0
First ==
    /\ c.pc = "first"
    /\ c' = [c EXCEPT !.pc = "second", !.count = Hits(c.one),
                       !.choice = Choose(c.one, 1)]
Second ==
    /\ c.pc = "second"
    /\ c' = [c EXCEPT !.pc = "respond", !.count = c.count + Hits(c.two),
                       !.choice = IF c.count = 0 THEN Choose(c.two, 2) ELSE c.choice]

Allowed(a) == a.mode = "requested"
Respond ==
    /\ c.pc = "respond"
    /\ c' = [c EXCEPT !.pc = "wait",
                  !.disclosed = IF Allowed(c) /\ c.count = 1 THEN c.choice ELSE 0]
Client ==
    /\ c.pc = "wait"
    /\ \E update \in Changes :
        c' = [c EXCEPT !.pc = "check", !.change = update]
Current(a) == a.change = "stable"
Deliver ==
    /\ c.pc = "check"
    /\ c' = [c EXCEPT !.pc = "done",
                        !.delivered = IF Current(c) THEN c.disclosed ELSE 0]

Next == First \/ Second \/ Respond \/ Client \/ Deliver
        \/ (c.pc = "done" /\ UNCHANGED c)
Spec == Init /\ [][Next]_c /\ WF_c(Next)

\* The reference behavior depends on the actual two files, independently
\* of the search count and its choice of the first match.
Reference(a) ==
    CASE a.one = "short" /\ a.two = "none" -> 1
      [] a.one = "none" /\ a.two = "short" -> 2
      [] OTHER -> 0
Explicit == c.disclosed # 0 => c.mode = "requested"
Exact == c.disclosed # 0 => c.disclosed = Reference(c)
Available == (c.pc = "wait" /\ c.mode = "requested" /\ Reference(c) # 0)
             => c.disclosed # 0
Fresh == c.delivered # 0 =>
    (c.change = "stable" /\ c.delivered = c.disclosed /\ c.pc = "done")
Terminates == <>(c.pc = "done")
============================================================================
