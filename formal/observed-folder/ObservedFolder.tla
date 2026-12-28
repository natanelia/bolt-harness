-------------------------- MODULE ObservedFolder --------------------------
EXTENDS Naturals, Sequences
VARIABLE s

\* Start at a new comparison, given an earlier completed walk of Old.
\* The two numbers stand for complete eligible source contents in order.
Old == <<41,7>>
Prior == <<1,1,Old>>
Live == s.op \in {"project","folder"}
Proof == s.op = "guard"
Ticket == IF s.op \in {"folder","guard"} THEN s.binding ELSE 1
Current == s.saved = Ticket

\* Exercise both an unchanged tree and the same moving hit under different
\* watcher outcomes. "flat" and "write" are reported changes in a flat
\* directory and a nested tree respectively. "silent" queues no event.
Noisy == {"flat","write","overflow","lost","error","offline","unsupported",
          "partial","device","limit"}
Plans(op) ==
    {<<e,w>> : e \in {"stable","move"}, w \in Noisy}
    \cup {<<e,"empty">> : e \in {"stable","hit","side","afterPoll"}}
    \cup {<<"move","silent">>, <<"hidden","silent">>, <<"between","write">>,
          <<"side","write">>}
    \cup (IF op = "tree" THEN {} ELSE
         {<<e,"empty">> : e \in {"binding","external","inRead","late"}}
         \cup {<<e,"write">> : e \in {"beforeRetry","inRetry"}})
    \cup (IF op \in {"project","folder"} THEN {<<"fresh","empty">>,<<"path","empty">>} ELSE {})

Initial(e) ==
    CASE e = "move" -> <<41,43>>
      [] e = "hit" -> <<41,43>>
      [] e = "side" -> <<41,8>>
      [] OTHER -> Old

Init ==
    \E op \in {"project","folder","guard","tree"} :
    \E p \in Plans(op) :
       s = [pc |-> "start", op |-> op, event |-> p[1], watch |-> p[2],
            path |-> IF p[1] = "path" THEN 2 ELSE 1,
            binding |-> IF p[1] = "binding" THEN 2 ELSE 1,
            saved |-> IF p[1] = "external" \/ (p[1] = "binding" /\ op \in {"folder","guard"})
                      THEN 2 ELSE 1,
            disk |-> Initial(p[1]), head |-> 0, seen |-> <<>>, walks |-> 0,
            active |-> FALSE, count |-> 0, notice |-> "empty", quiet |-> FALSE,
            ok |-> FALSE, hits |-> {}, returned |-> <<>>]

\* Project Recent can compare a different path. Sandboxed find only
\* starts a watch for a known path. Both verification helpers request one.
Start ==
    /\ s.pc = "start"
    /\ LET enter == Current
           monitor == s.event # "fresh" /\ (s.op # "folder" \/ s.path = 1)
       IN s' = [s EXCEPT !.pc = IF enter THEN "register" ELSE "end",
                !.walks = IF enter THEN 1 ELSE 0,
                !.active = enter /\ monitor /\ s.watch # "offline"]

\* Register before reading. The limit case compresses the first 256
\* registrations. A failed child registration invalidates the entire watch.
Register ==
    /\ s.pc = "register"
    /\ LET root == s.active /\ s.watch # "unsupported"
           n == IF ~root THEN 0 ELSE IF s.watch = "limit" THEN 256 ELSE 1
           flat == s.watch = "flat"
           child == n < 256 /\ s.watch # "device" /\ s.watch # "partial"
       IN s' = [s EXCEPT !.pc = "head", !.active = root /\ (flat \/ child),
                !.count = IF root /\ ~flat /\ child THEN n+1 ELSE n]

\* Moving hit, in order: (41,43), (43,43), (43,7). The hidden case
\* instead has a single unreported change after reading the first file.
ReadHead ==
    /\ s.pc = "head"
    /\ s' = [s EXCEPT !.pc = "tail", !.head = s.disk[1],
             !.disk[1] = IF s.event \in {"move","hidden"} THEN 43 ELSE @,
             !.notice = CASE s.watch \in {"flat","write"} -> "bytes"
                         [] s.watch \in {"overflow","lost","error"} -> s.watch
                         [] OTHER -> "empty"]

\* Poll once and consume the monitor. Only a would-block read counts
\* as empty. A poll supplies no content, membership or authority.
ReadTail ==
    /\ s.pc = "tail"
    /\ LET now == [s.disk EXCEPT ![2] = IF s.event = "move" THEN 7 ELSE @]
           quiet == s.active /\ s.count > 0 /\ s.notice = "empty"
       IN s' = [s EXCEPT !.pc = "decide", !.disk = now, !.seen = <<s.head,now[2]>>,
                !.quiet = quiet, !.active = FALSE,
                !.saved = IF s.event = "inRead" THEN 0 ELSE @]

\* For project searches the binding is the policy. For Sandboxed proofs
\* it is the grant token. Proof::compare rejects a mismatching pin at
\* once. verify_tree returns a digest to its caller, with no pin argument.
Decide ==
    /\ s.pc = "decide"
    /\ LET same == s.event # "fresh" /\ <<s.path,s.binding,s.seen>> = Prior
           refuse == (s.op \in {"folder","guard"} /\ ~Current) \/ (Proof /\ ~same)
           again == ~s.quiet \/ (Live /\ ~same)
       IN s' = [s EXCEPT !.pc = IF refuse THEN "end" ELSE IF again THEN "retry" ELSE "offer",
                !.disk[1] = IF s.event \in {"between","afterPoll"} THEN 43 ELSE @,
                !.saved = IF s.event \in {"beforeRetry","late"} THEN 0 ELSE @]

\* At most one additional unmonitored walk. Here the two files have
\* settled before it starts. This walk never accumulates more hits.
Retry ==
    /\ s.pc = "retry"
    /\ LET enter == Current
           finish == s.event # "inRetry"
           agree == s.disk = s.seen
       IN s' = [s EXCEPT !.pc = IF enter /\ finish /\ agree THEN "offer" ELSE "end",
                !.walks = IF enter THEN @+1 ELSE @, !.saved = IF finish THEN @ ELSE 0]

Offer ==
    /\ s.pc = "offer"
    /\ LET allow == Current
       IN s' = [s EXCEPT !.pc = "end", !.ok = allow,
                !.returned = IF allow /\ s.op = "tree" THEN s.seen ELSE <<>>,
                !.hits = IF allow /\ Live THEN {i \in 1..2 : s.seen[i] = 43} ELSE {}]

End == s.pc = "end"
Next == Start \/ Register \/ ReadHead \/ ReadTail \/ Decide \/ Retry \/ Offer \/ (End /\ UNCHANGED s)
Spec == Init /\ [][Next]_s /\ WF_s(Next)
Terminates == <>End

\* Expectations by scenario. The "silent" outcome is intentionally
\* indistinguishable from quiet activity to the implementation.
Denied == s.event \in {"external","inRead","late","beforeRetry","inRetry"}
StalePin == Proof /\ s.event \in {"binding","side","hit"}
ReportedMove == s.event = "move" /\ s.watch # "silent"
Expected == IF s.event = "move" THEN Old ELSE Initial(s.event)
Visits ==
    CASE s.event = "external" -> 0
      [] s.event = "beforeRetry" \/ StalePin -> 1
      [] s.watch \in Noisy -> 2
      [] Live /\ s.event \in {"fresh","path","binding","side","hit"} -> 2
      [] OTHER -> 1
Release == End => ~s.active
Coverage == s.pc = "decide" => s.quiet =
    (s.watch \in {"empty","silent"} /\ s.event # "fresh" /\ ~(s.op = "folder" /\ s.event = "path"))
Walks == End => s.walks = Visits
Access == Denied => ~s.ok /\ (s.event = "external" => s.walks = 0)
Moving == ReportedMove => ~s.ok
Comparison == (StalePin \/ s.event = "between") => ~s.ok
Available == End /\ ~Denied /\ ~ReportedMove /\ ~StalePin /\ s.event # "between" => s.ok
Contents == End =>
    /\ (s.ok => s.seen = Expected)
    /\ s.hits = (IF s.ok /\ Live /\ s.event = "hit" THEN {2} ELSE {})
    /\ s.returned = (IF s.ok /\ s.op = "tree" THEN Expected ELSE <<>>)
==============================================================================
