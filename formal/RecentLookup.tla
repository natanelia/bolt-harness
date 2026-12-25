----------------------------- MODULE RecentLookup -----------------------------
EXTENDS Naturals
\* One earlier terminal observation, one new lookup. "same" means that a
\* complete independent traversal under the current grant matched every
\* dependency, including membership and object identities. A names-only
\* continuation includes its offset and cannot establish any source bytes.
\* A new query can use a changed view only after a second independent walk.
VARIABLE v

Init ==
    v = [pc |-> "select", old |-> "none", kind |-> "none", match |-> FALSE,
         observation |-> "none", walks |-> 0, reused |-> FALSE,
         repeat |-> "none", gate |-> "none", shown |-> FALSE, content |-> FALSE]

Select ==
    /\ v.pc = "select"
    /\ \E source \in {"file","tree","names","cli","private","none"},
          request \in {"file","tree","names"}, context \in BOOLEAN :
       LET eligible == context /\ source = request
           more == request = "names"
       IN v' = [v EXCEPT !.old = source, !.kind = request, !.match = context,
                !.pc = IF more /\ ~eligible THEN "done" ELSE "observe"]

Observe ==
    /\ v.pc = "observe"
    /\ \E status \in {"same","changed","lost","unsafe"} :
       LET usable == status \in {"same","changed"}
           equal == status = "same" /\ v.match /\ v.old = v.kind
           step == IF ~usable THEN "done" ELSE IF equal THEN "release"
                   ELSE IF v.kind = "names" THEN "done" ELSE "again"
       IN v' = [v EXCEPT !.pc = step, !.observation = status,
                !.walks = 1, !.reused = equal]

Again ==
    /\ v.pc = "again"
    /\ \E second \in {"ok","stale","lost"} :
       LET ready == second = "ok"
       IN v' = [v EXCEPT !.pc = IF ready THEN "release" ELSE "done",
                !.repeat = second, !.walks = v.walks + 1]

Release ==
    /\ v.pc = "release"
    /\ \E policy \in {"current","revoked","cancelled","failed"} :
       LET display == policy = "current"
       IN v' = [v EXCEPT !.pc = "done", !.shown = display, !.gate = policy,
                !.content = display /\ v.kind # "names"]

Next == Select \/ Observe \/ Again \/ Release \/ (v.pc = "done" /\ UNCHANGED v)
Spec == Init /\ [][Next]_v /\ WF_v(Next)

Domain == v.reused => v.match /\ v.kind = v.old
Fresh == v.reused => v.walks = 1 /\ v.observation = "same"
Screened == v.pc = "release" => v.observation \in {"same","changed"}
Independent == (v.pc = "release" /\ ~v.reused) => v.walks = 2 /\ v.repeat = "ok"
Slot == (v.kind = "names" /\ v.walks > 0) => v.match /\ v.old = "names"
Pinned == (v.kind = "names" /\ v.shown) => v.reused
NamesOnly == v.content => v.shown /\ v.kind # "names"
Current == v.shown => v.gate = "current"
Terminates == <>(v.pc = "done")
============================================================================
