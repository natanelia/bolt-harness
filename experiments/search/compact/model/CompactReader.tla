-------------------------- MODULE CompactReader --------------------------
EXTENDS Naturals, FiniteSets

\* One pass, sorted zero-based groups. The calling thread is the last
\* reader in each full wave. An incomplete wave has helpers only.
VARIABLE s

Lengths(w) == IF w = 2 THEN {0,1,3,4,5} ELSE {0,1,5,6,7,8}
Init ==
    \E w \in {2,3}, d \in {1,2} :
      \E n \in Lengths(w) :
        s = [width |-> w, pages |-> d, count |-> n,
             gate |-> IF n = 0 THEN "spent" ELSE "token",
             passed |-> 0, issued |-> 0, ok |-> {}, failed |-> {},
             written |-> 0, result |-> "reading", sealed |-> <<0,0>>,
             joined |-> FALSE]

Open == s.result = "reading"
Prefix(n) == {i \in 0..s.count : i < n}
Tail(i) == (i \div s.width + 1) * s.width - 1
Own(i) == i = Tail(i)
Done == s.ok \cup s.failed
Busy == Prefix(s.issued) \ Done
Blocked == s.gate \in {"unfit", "fault", "lost"}

\* One outstanding permit, addressed to group s.issued. Metadata can be
\* inspected concurrently. Only the result at permit receipt is visible.
\* The caller cannot take another permit while collecting a previous wave.
LaneFree == s.issued < s.width \/ (s.issued - s.width) \in s.ok
CanTake ==
    /\ Open /\ s.gate = "token" /\ s.issued < s.count
    /\ (~Own(s.issued) \/ s.issued = Tail(s.written))
    /\ LaneFree

Take ==
    /\ CanTake
    /\ \E decision \in {"pass", "reject", "invalid", "lost"} :
          s' = [s EXCEPT !.gate = decision,
                !.passed = IF decision = "pass" THEN s.passed + 1 ELSE s.passed]

\* A worker that failed after sending a permit closes its own receiver.
\* The ring may still have made progress before encountering the loss.
Disconnected ==
    /\ Open /\ s.gate = "token" /\ s.issued >= s.width
    /\ (s.issued - s.width) \in s.failed
Drop == Disconnected /\ s' = [s EXCEPT !.gate = "lost"]

\* With a FIFO per helper, a frame only becomes free on ordered commit.
\* Issuance includes passing the next permit, before the body completes.
\* Use IF for overlapping guards here and in Ready. A disjunction at
\* action level generates the same successor twice when both arms hold.
Room == IF Own(s.issued) THEN TRUE ELSE s.issued < s.written + s.pages * s.width
\* A sender drop does not retract a queued permit or frame. A read error
\* does not set the cancellation flag. While joining, existing permission
\* may still reach later helpers, never another turn of the writer.
Draining == s.result = "error" /\ ~s.joined /\ ~Own(s.issued)
DrainTake ==
    /\ Draining /\ s.gate = "token" /\ LaneFree /\ Room
    /\ s' = [s EXCEPT !.gate = "pass", !.passed = s.passed + 1]
CanIssue == (Open \/ Draining) /\ s.gate = "pass" /\ Room
Issue ==
    /\ CanIssue
    /\ s' = [s EXCEPT !.issued = s.issued + 1,
             !.gate = IF s.issued + 1 = s.count THEN "spent" ELSE "token"]

\* A preflight rejection needs reply space but no body frame. A blocked
\* send can hold the downstream gate open until an older reply is taken.
CanReject == Open /\ s.gate \in {"reject", "invalid"} /\ Room
Reject ==
    /\ CanReject
    /\ s' = [s EXCEPT !.gate = IF s.gate = "reject" THEN "unfit" ELSE "fault"]

\* A read already in progress can finish even while the scope is closing.
\* Its frame reserves room in the reply FIFO, so publication cannot block.
Read ==
    \E i \in Busy :
       \/ s' = [s EXCEPT !.ok = s.ok \cup {i}]
       \/ s' = [s EXCEPT !.failed = s.failed \cup {i}]

\* The writer first runs its own group, or learns why it cannot do so.
\* Defer that result until all earlier replies in the wave are consumed.
Ready(i) ==
    IF Tail(i) >= s.count THEN TRUE
    ELSE Tail(i) \in Done \/ (Blocked /\ s.issued <= Tail(i))
CanCommit == Open /\ Ready(s.written) /\ s.written \in s.ok
Commit == CanCommit /\ s' = [s EXCEPT !.written = s.written + 1]

CanFinish ==
    /\ Open /\ Ready(s.written)
    /\ (s.written \in s.failed \/ (s.written = s.issued /\ (Blocked \/ s.gate = "spent")))
Close(why) == s' = [s EXCEPT !.result = why, !.sealed = <<s.issued, s.written>>]
Finish ==
    /\ CanFinish
    /\ LET why == IF s.written \in s.failed THEN "error"
                  ELSE IF s.gate = "spent" THEN "complete"
                  ELSE IF s.gate = "unfit" THEN "fallback"
                  ELSE IF s.gate = "lost" THEN "interrupted"
                  ELSE "error"
       IN Close(why)

Cancel == Open /\ s.written < s.count /\ Close("cancelled")
Join == ~Open /\ ~s.joined /\ Busy = {} /\ s' = [s EXCEPT !.joined = TRUE]
Next == Take \/ DrainTake \/ Drop \/ Issue \/ Reject \/ Read \/ Commit \/ Finish \/ Cancel \/ Join
        \/ (s.joined /\ UNCHANGED s)
Spec == Init /\ [][Next]_s /\ WF_s(Next)

Admitted ==
    /\ s.issued <= s.count
    /\ s.passed = s.issued + (IF s.gate = "pass" THEN 1 ELSE 0)
    /\ (s.gate = "spent") = (s.issued = s.count)
Ordered ==
    /\ Prefix(s.written) \subseteq s.ok
    /\ s.ok \cap s.failed = {}
    /\ Done \subseteq Prefix(s.issued)
OneRead == \A a,b \in Busy : a % s.width = b % s.width => a = b
Lane == \A i \in Prefix(s.issued) : i < s.width \/ (i - s.width) \in s.ok
Caller == \A i \in Prefix(s.passed) : Own(i) => i < s.written + s.width
Collected == \A i \in Prefix(s.written) : Ready(i)

\* Outstanding body frames include both busy and completed groups. A
\* queued rejection also uses a reply slot. The writer has one local slot.
Held == (Prefix(s.issued) \ Prefix(s.written))
        \cup (IF s.gate \in {"unfit", "fault"} THEN {s.issued} ELSE {})
Bounded ==
    \A lane \in 0..(s.width - 1) :
        Cardinality({i \in Held : i % s.width = lane})
            <= (IF lane + 1 = s.width THEN 1 ELSE s.pages)

Outcome ==
    /\ (s.result = "complete" => s.written = s.count)
    /\ (s.result = "fallback" => s.written = s.issued /\ s.gate = "unfit")
    /\ (s.result = "interrupted" => s.written = s.issued /\ s.gate = "lost")
    /\ (s.result = "error" =>
          s.written \in s.failed \/ (s.written = s.issued /\ s.gate = "fault"))
Frozen ==
    ~Open => /\ s.written = s.sealed[2]
             /\ s.issued >= s.sealed[1] /\ s.issued <= Tail(s.sealed[1])
             /\ (s.issued > s.sealed[1] => s.result = "error" /\ s.written \in s.failed)
Drained == s.joined => ~Open /\ Busy = {}
\* Neither cancellation nor a new failure can be required for progress.
Progress == Open => (CanTake \/ Disconnected \/ CanIssue \/ CanReject
                      \/ Busy # {} \/ CanCommit \/ CanFinish)
Terminates == <>s.joined
=========================================================================
