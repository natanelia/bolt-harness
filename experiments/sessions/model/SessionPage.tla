----------------------------- MODULE SessionPage -----------------------------
EXTENDS Naturals, Sequences
\* A and B are different directory identities at the same path. The caller
\* holds A from Open until Release. Candidate IDs 1 and 2 are already ranked.
\* Only the second row can overlap a replacement of A. ID 3 is out of window.
VARIABLE s

Rows == {"complete","empty","foreign","oldPolicy","corrupt","missing",
         "badAnchor","denied","pending","unresolved"}
RootOf(row) == IF row = "foreign" THEN "B" ELSE "A"
\* A damaged, foreign or old-policy record may have a perfectly good tail.
\* Conversely a missing latest journal does not make a checkpoint empty.
Confirmed(row) == row \in {"complete","foreign","oldPolicy","corrupt"}
Supported(row, held) ==
    /\ RootOf(row) = held
    /\ row # "oldPolicy"
    /\ row # "corrupt"
    /\ row = "empty" \/ Confirmed(row)

Init ==
    s = [pc |-> "open", held |-> "none", limit |-> 0,
         first |-> "none", second |-> "none", during |-> "none",
         draft |-> <<>>, skipped |-> FALSE, last |-> "none", control |-> "none",
         page |-> <<>>, incomplete |-> FALSE, label |-> "none",
         current |-> FALSE, restored |-> FALSE, grants |-> 0, effects |-> 0]

Open ==
    /\ s.pc = "open"
    /\ \E allowed \in BOOLEAN, n \in {1,2} :
       s' = [s EXCEPT !.held = IF allowed THEN "A" ELSE "none", !.limit = n,
                      !.pc = IF allowed THEN "first" ELSE "done"]

First ==
    /\ s.pc = "first"
    /\ \E row \in {"complete","foreign"} :
       LET keep == Supported(row, s.held)
           full == keep /\ s.limit = 1
       IN s' = [s EXCEPT !.first = row, !.draft = IF keep THEN <<1>> ELSE <<>>,
                         !.skipped = ~keep, !.pc = IF full THEN "release" ELSE "second"]

Second ==
    /\ s.pc = "second"
    /\ \E row \in Rows, live \in {"A","B"} :
       \* A second pathname lookup could see B. It must never pick the binding.
       LET bound == s.held
           keep == Supported(row, bound)
           next == IF keep THEN Append(s.draft, 2) ELSE s.draft
       IN s' = [s EXCEPT !.second = row, !.during = live,
                         !.draft = next, !.skipped = s.skipped \/ ~keep, !.pc = "release"]

Release ==
    /\ s.pc = "release"
    /\ \E root \in {"A","B"}, gate \in {"ok","policyChange","revoked","cancelled"} :
       LET show == root = s.held /\ gate = "ok"
       IN s' = [s EXCEPT !.pc = "done", !.last = root, !.control = gate,
                         !.page = IF show THEN s.draft ELSE <<>>,
                         !.incomplete = show /\ s.skipped,
                         !.label = IF show THEN "historical" ELSE "none",
                         !.current = FALSE, !.restored = FALSE, !.grants = 0, !.effects = 0]

Next == Open \/ First \/ Second \/ Release \/ (s.pc = "done" /\ UNCHANGED s)
Spec == Init /\ [][Next]_s /\ WF_s(Next)

\* Independent, positive oracle for the exact ordered sequence of public IDs.
Expected ==
    IF s.first = "complete" THEN
        IF s.limit = 2 /\ s.second \in {"complete","empty"} THEN <<1,2>> ELSE <<1>>
    ELSE IF s.second \in {"complete","empty"} THEN <<2>> ELSE <<>>

Published == s.label # "none"
Held == s.pc \in {"first","second","release"} => s.held = "A"
Window == s.first # "none" /\ s.pc \in {"release","done"} =>
    (s.second = "none") = (s.limit = 1 /\ s.first = "complete")
Guarded == Published = (s.pc = "done" /\ s.held = "A" /\ s.last = "A" /\ s.control = "ok")
Sealed == ~Published => s.page = <<>> /\ ~s.incomplete
Selection == Published => s.page = Expected
Inspected == IF s.second = "none" THEN 1 ELSE 2
Disclosure == Published => s.incomplete = (Len(s.page) < Inspected)
Historical == ~s.current /\ s.label \in {"none","historical"}
Inert == ~s.restored /\ s.grants = 0 /\ s.effects = 0
Terminates == <>(s.pc = "done")
=============================================================================
