-------------------------- MODULE ReaderLanes --------------------------
EXTENDS Naturals, FiniteSets

\* One observe OR recheck pass over sorted groups. The initial state has all
\* threads open and two frames per background reader. Preflight metadata can
\* run early. It has no effect until the group's permit arrives. Model the
\* metadata decision that consumes this permit, not the speculative stat calls.
VARIABLE s
Count == 9
Width == IF s.plan = "three" THEN 3 ELSE 4
Own(i) == s.plan = "shared" /\ i % Width = 0
Prefix(n) == {i \in 0..Count : i < n}

Init ==
    \E p \in {"three", "four", "shared"} :
        s = [plan |-> p, issued |-> 0, success |-> {}, faults |-> {},
             gap |-> Count, committed |-> 0, result |-> "reading"]

\* The release or the four-thread variant has a separate writer. In the
\* shared variant, the writer reads its own group and does not run ahead.
Active == s.result = "reading"
Completed == s.success \cup s.faults
Busy == Prefix(s.issued) \ Completed

\* A group can only be read after its predecessor on this lane finishes
\* successfully. An error drops that lane. An unfit group closes the ring.
MayIssue ==
    /\ Active /\ s.gap = Count /\ s.issued < Count
    /\ (s.issued < Width \/ (s.issued - Width) \in s.success)
    /\ (~Own(s.issued) \/ s.committed = s.issued)

Issue ==
    /\ MayIssue
    /\ s.issued < s.committed + 2 * Width
    /\ s' = [s EXCEPT !.issued = s.issued + 1]

Defer ==
    /\ MayIssue
    /\ s' = [s EXCEPT !.gap = s.issued]

\* Previously started reads may settle out of order even after the writer
\* has stopped. A thread may produce a successful frame or an error.
Read ==
    \E i \in Busy :
       \/ s' = [s EXCEPT !.success = s.success \cup {i}]
       \/ s' = [s EXCEPT !.faults = s.faults \cup {i}]

Commit ==
    /\ Active
    /\ s.committed \in s.success
    /\ s' = [s EXCEPT !.committed = s.committed + 1]

Finish ==
    /\ Active
    /\ (s.committed \in s.faults \/ s.committed = s.gap)
    /\ LET why == IF s.committed = Count THEN "complete"
                  ELSE IF s.committed \in s.faults THEN "error"
                  ELSE "fallback"
       IN s' = [s EXCEPT !.result = why]

\* Scope exit closes channels and joins readers. No new dispatch can occur
\* after this transition. The caller discards any partial observations.
Cancel ==
    /\ Active /\ s.committed < Count
    /\ s' = [s EXCEPT !.result = "cancelled"]

Stopped == ~Active /\ Busy = {}
Next == Issue \/ Defer \/ Read \/ Commit \/ Finish \/ Cancel
        \/ (Stopped /\ UNCHANGED s)
Spec == Init /\ [][Next]_s /\ WF_s(Next)

Sorted == Prefix(s.committed) \subseteq s.success
Exclusive == \A a,b \in Busy : a % Width = b % Width => a = b
Buffered == s.issued <= s.committed + 2 * Width
Authority == s.issued <= s.gap /\ s.gap <= Count
Lane ==
    \A i \in Prefix(s.issued) :
       i < Width \/ (i - Width) \in s.success
Writer == \A i \in Prefix(s.issued) : Own(i) => i <= s.committed
Outcome ==
    /\ (s.result = "complete" => s.committed = Count /\ Completed = Prefix(Count))
    /\ (s.result = "fallback" => s.faults = {} /\ s.committed = s.gap /\ s.gap < Count)
    /\ (s.result = "error" => s.committed \in s.faults)
\* Cancellation cannot be the only way to wake the protocol. Include a
\* direct check of progress independent of the cancel transition.
CanPublish == Active =>
    (Busy # {} \/ s.committed \in Completed \/ s.committed = s.gap
        \/ (MayIssue /\ s.issued < s.committed + 2 * Width))
Terminates == <>Stopped
=========================================================================
