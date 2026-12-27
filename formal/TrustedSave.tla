-------------------------- MODULE TrustedSave --------------------------
EXTENDS Naturals
\* A delivered private task, two changed existing files, one unchanged
\* neighbor. Each exchange can be interrupted. The number of confirmed
\* swaps is a prefix, never a claim about the whole checkout.
VARIABLE s

Eligible == {"verified","partial"}
Late == {"cancelled","deadline"}
Reviewable == Eligible \cup Late
FaultsAtRest == {"missing","unsafe","digest","empty","order","unknown","protected",
                 "oversize","fileA","fileB","sideIntent","sideDone"}
Originals(f) ==
    /\ f \notin {"missing","unsafe","sideIntent","sideDone"}
    /\ f \notin {"digest","empty","order"}
    /\ f \notin {"unknown","protected","oversize"}
    /\ f \notin {"fileA","fileB"}
Active == {"arm","exchange","finish"}
GrantsLost == {"revoke","renew","deny","cancel"}
Installed == {"legacy","v2"}
Ops == {"impact","note","preview","export","explicit","pair","undo","verify"}
Instant == {"impact","preview"}
Forward == {"export","explicit","pair"}
Writes == Forward \cup {"undo"}

Blank ==
    [pc |-> "start", local |-> FALSE, grade |-> "none", locked |-> FALSE,
     frames |-> FALSE, fault |-> "ok", timing |-> "ok",
     backup |-> FALSE, armed |-> FALSE, intent |-> "none", done |-> "none",
     edge |-> "none", at |-> 0, tried |-> 0, confirmed |-> 0,
     host |-> "unknown", hold |-> FALSE, ready |-> FALSE,
     op |-> "none", target |-> "none", initial |-> "none", final |-> "none",
     result |-> "none", ack |-> FALSE, label |-> "none"]
Init == s = Blank

\* "partial" is the narrower live case of a clean, explicitly finished
\* unchecked task. Other partial statuses can arrive on replay.
Preflight ==
    /\ s.pc = "start"
    /\ \E g \in Eligible \cup {"unfinished","wrongGrant","badGrade","changedBase","badSecond","space","indexLimit"} :
       LET ok == g \in Eligible
       IN s' = [s EXCEPT !.pc = IF ok THEN "arm" ELSE "stop",
                !.local = TRUE, !.frames = TRUE, !.grade = g, !.locked = ok]

\* A competing reader cannot treat the already committed journal as a
\* private-only result during installation. This branch ends at that read.
Concurrent ==
    /\ s.pc \in Active
    /\ s' = [s EXCEPT !.pc = "stop", !.op = "reader", !.ack = ~s.locked]

Arm ==
    /\ s.pc = "arm"
    /\ \E e \in {"ok","backup","base","revoked","create","short","sync","changedList"} :
       LET saved == e # "backup"
           present == saved /\ e \notin {"base","revoked","create"}
           fault == IF e = "changedList" THEN "digest" ELSE "ok"
           barrier == present /\ e \notin {"short","sync"} /\ Originals(fault)
           mark == IF ~present THEN "none" ELSE IF e = "short" THEN "torn" ELSE "exact"
       IN s' = [s EXCEPT !.pc = IF barrier THEN "exchange" ELSE "replay",
                !.backup = saved /\ e # "create", !.fault = fault,
                !.armed = barrier, !.intent = mark, !.edge = e]

\* Revalidate the *same* grant at each exchange, including file B.
\* A displaced-file race or lost acknowledgement has an uncertain effect.
Exchange ==
    /\ s.pc = "exchange"
    /\ \E e \in GrantsLost \cup {"ok","preimage","race","crash"} :
       LET live == e \notin GrantsLost
           attempt == live /\ e # "preimage"
           certain == attempt /\ e \notin {"race","crash"}
           next == IF s.tried = 0 THEN "exchange" ELSE "finish"
       IN s' = [s EXCEPT !.pc = IF certain THEN next ELSE "replay",
                !.edge = e, !.at = s.tried,
                !.tried = IF attempt THEN s.tried + 1 ELSE s.tried,
                !.confirmed = IF certain THEN s.confirmed + 1 ELSE s.confirmed]

Finish ==
    /\ s.pc = "finish"
    /\ \E e \in Late \cup {"ok","replaced","neighbor","revision","interrupted","torn",
                            "lost","syncFailure","changedOriginal","mixedFormat"} :
       LET pinned == e \notin {"replaced","neighbor","revision"}
           proposed == IF ~pinned \/ e = "interrupted" THEN "none"
                       ELSE IF e = "torn" THEN "torn" ELSE "v2"
           fault == CASE e = "changedOriginal" -> "fileA"
                      [] e = "mixedFormat" -> "sideDone"
                      [] OTHER -> "ok"
           validated == e # "syncFailure" /\ Originals(fault)
           done == IF validated THEN proposed ELSE "none"
       IN s' = [s EXCEPT !.pc = "replay", !.done = done, !.edge = e,
                !.fault = fault, !.timing = IF e \in Late THEN e ELSE "ok"]

\* Legacy files remain independently observable, including either missing
\* half and an orphaned originals directory with neither marker.
Restart ==
    /\ s.pc = "start"
    /\ \E i \in {"none","exact","wrong","torn","error"},
          d \in {"none","legacy","v2","wrong","torn","error"},
          g \in Eligible \cup {"empty","otherProject","command","pending","failed"},
          b \in {FALSE,TRUE} :
        s' = [s EXCEPT !.pc = "replay", !.intent = i, !.done = d, !.grade = g, !.backup = b]

\* Only Delivery -> Installing -> Installed is a complete new save.
\* A cut through Installing has no complete intent. A cut through Installed
\* leaves the complete Installing record available for recovery.
Journal ==
    /\ s.pc = "start"
    /\ \E i \in {"none","exact","wrong","torn","badIndex"},
          d \in {"none","v2","torn","badIdentity","duplicate","hash","trailing"},
          g \in Eligible \cup {"ineligible"} :
        /\ i # "none" \/ d # "none"
        /\ s' = [s EXCEPT !.pc = "replay", !.frames = TRUE,
                 !.intent = i, !.done = d, !.grade = g, !.backup = TRUE]

Evidence ==
    /\ s.pc = "start"
    /\ \E f \in FaultsAtRest \cup {"ok"},
          t \in Late \cup {"ok","regression","badTrace","expired","badStop"} :
        s' = [s EXCEPT !.pc = "replay", !.frames = TRUE,
              !.intent = "exact", !.done = "v2", !.grade = "verified",
              !.backup = f # "missing", !.fault = f, !.timing = t]

Observe ==
    /\ s.pc = "replay"
    /\ LET absent == s.intent = "none" /\ s.done = "none"
           suffix == s.frames /\ ~absent
           intent == s.intent = "exact" /\ s.grade \in Eligible
           timed == s.timing = "ok" \/ s.timing \in Late
           final == s.done \in {"none","torn"} \/ (s.done = "v2" /\ timed)
           damaged == suffix /\ ~(intent /\ final)
           recover == (s.backup \/ s.edge = "backup") /\ s.grade \notin {"empty","otherProject"}
           pair == s.intent = "exact" /\ s.done \in Installed /\ s.grade \in Eligible
           confirmed == s.done = "v2" /\ s.backup /\ Originals(s.fault)
           host == IF damaged THEN "unavailable"
                   ELSE IF suffix THEN (IF confirmed THEN "v2" ELSE "pending")
                   ELSE IF absent /\ ~recover THEN "private"
                   ELSE IF pair THEN s.done ELSE "pending"
           grade == IF suffix /\ s.done = "v2" /\ s.timing \in Late THEN s.timing ELSE s.grade
           blocked == damaged \/ host = "pending" \/ s.grade = "pending"
           keep == blocked \/ s.backup \/ s.edge = "backup" \/ host \in Installed
       IN s' = [s EXCEPT !.pc = IF damaged THEN "unavailable" ELSE "observed",
                !.locked = FALSE, !.host = host, !.grade = grade,
                !.hold = keep, !.ready = ~blocked /\ grade \in Reviewable]

\* Explicit forget with no unrelated holds. "ack" means eligible for
\* confirmation. Even a partial backup can contain original source.
Forget ==
    /\ s.pc = "observed"
    /\ s' = [Blank EXCEPT !.pc = "stop", !.op = "forget",
             !.host = s.host, !.hold = s.hold, !.ack = ~s.hold]

\* Retain just the replay decision, grade and binding class across this
\* boundary. "preview" is bh apply --preview. "explicit" is --unverified.
Open ==
    /\ s.pc = "observed"
    /\ \E op \in Ops :
       LET status == s.grade = "verified" \/ op \in {"impact","note","explicit","verify"}
           fresh == op # "preview" \/ s.host = "private"
           usable == s.grade \notin Late \/ op \in {"impact","note"}
           ok == s.ready /\ status /\ fresh /\ usable
       IN s' = [Blank EXCEPT !.pc = IF ok THEN "check" ELSE "stop", !.op = op,
                !.host = s.host, !.grade = s.grade, !.frames = s.frames /\ s.host = "v2"]

\* Only a legacy marker or an externally installed undo lacks the persisted
\* identity of a changed file. The first live observation still binds it.
Check ==
    /\ s.pc = "check"
    /\ \E e \in {"ok","policy","expired","revision","neighbor","mode",
                 "identity","inverse","evidence"} :
       LET post == s.host \in Installed \/ s.op = "undo"
           id == e # "identity" \/ (post /\ s.host # "v2")
           base == ~post \/ e # "inverse"
           valid == id /\ base /\ e \notin {"policy","expired","revision","neighbor","mode","evidence"}
           now == valid /\ s.op \in Instant
       IN s' = [s EXCEPT !.pc = IF valid /\ ~now THEN "barrier" ELSE "stop",
                !.initial = e, !.target = IF post THEN "candidate" ELSE "base",
                !.ack = now, !.result = IF now THEN s.op ELSE "none"]

\* Reopen at the decision boundary. A draft, an incomplete package and
\* an interrupted comparison yield no result. After a durable final byte,
\* loss of the acknowledgement can leave the result readable.
Faults(op) ==
    {"ok","identity","source","policy","marker","interrupt"} \cup
    (IF s.frames THEN {"backup"} ELSE {}) \cup
    (IF op = "note" THEN {"lost","receipt"}
     ELSE {"payload","destination"} \cup
          (IF op = "verify" THEN {"missingSeal","differentSeal"} ELSE {"lost"}))

Barrier ==
    /\ s.pc = "barrier"
    /\ \E e \in Faults(s.op) :
       LET same == e \notin {"identity","source","marker","receipt","policy","backup"}
           whole == e \notin {"interrupt","payload","destination","missingSeal","differentSeal"}
           commit == same /\ whole
           result == IF s.op = "note" THEN "note"
                     ELSE IF s.op = "verify" THEN "match" ELSE "package"
       IN s' = [s EXCEPT !.pc = "stop", !.final = e,
                !.result = IF commit THEN result ELSE "none",
                !.ack = commit /\ e # "lost",
                !.label = IF result = "match" THEN "integrity" ELSE s.grade]

Terminal == s.pc \in {"stop","unavailable"}
Next == Preflight \/ Concurrent \/ Arm \/ Exchange \/ Finish \/ Restart \/ Journal \/ Evidence
        \/ Observe \/ Forget \/ Open \/ Check \/ Barrier \/ (Terminal /\ UNCHANGED s)
Spec == Init /\ [][Next]_s /\ WF_s(Next)
Terminates == <>Terminal

Admitted == s.local /\ s.pc \in Active => s.grade \in Eligible
Exclusive == s.op = "reader" => ~s.ack
PriorIntent == s.tried > 0 \/ s.pc = "exchange" =>
    s.backup /\ s.armed /\ s.intent = "exact" /\ (s.pc = "exchange" => s.fault = "ok")
NoEarlyWrite == s.local /\ s.edge \in {"backup","base","revoked","create","short","sync","changedList"} =>
    ~s.armed /\ (s.intent # "none" => s.edge \in {"short","sync","changedList"})
NoStaleSwap == s.edge \in GrantsLost \cup {"preimage"} => s.tried = s.at
Prefix == s.local /\ s.edge \in GrantsLost \cup {"preimage","race","crash"} =>
    s.confirmed = s.at /\ s.done = "none"
Bounded == s.confirmed <= s.tried /\ s.tried <= 2
FinalIdentity == s.local /\ s.done = "v2" =>
    s.confirmed = 2 /\ s.edge \in Late \cup {"ok","lost"}
Private == s.pc = "observed" =>
    (s.host = "private") = (s.intent = "none" /\ s.done = "none" /\
        ((~s.backup /\ s.edge # "backup") \/ s.grade \in {"empty","otherProject"}))
BoundMarker == s.pc = "observed" /\ s.host \notin {"private","pending"} =>
    s.grade \in Reviewable /\ s.intent = "exact" /\ s.done \in Installed /\ s.done = s.host
Recognized == s.pc = "observed" /\ ~s.frames /\ s.intent = "exact" /\
    s.grade \in Eligible /\ s.done \in Installed => s.host = s.done
Held == s.pc = "observed" /\ (s.host = "pending" \/ s.grade = "pending") =>
    s.hold /\ ~s.ready
BackupHold == s.pc = "observed" /\ (s.backup \/ s.edge = "backup" \/ s.host \in Installed) => s.hold
Keep == s.op = "forget" /\ s.hold => ~s.ack
Unsettled == s.local /\ s.pc = "observed" /\ s.armed /\ s.done # "v2" =>
    s.host = "pending" /\ s.hold /\ s.intent = "exact"
Using == s.pc \in {"check","barrier"} \/ s.initial # "none"
Clear == Using => s.host # "pending" /\ s.grade \in Reviewable
ApplyOnce == Using /\ s.op = "preview" => s.host = "private"
Explicit == Using /\ s.grade = "partial" => s.op \notin {"preview","export","pair","undo"}
Current == s.pc = "barrier" \/ s.result # "none"
Location == Current =>
    (s.target = "candidate") = (s.host \in Installed \/ s.op = "undo")
Reconstructed == Current =>
    s.initial \in {"ok","identity","inverse"} /\
    (s.initial = "inverse" => s.target = "base")
Pinned == Current /\ s.initial = "identity" => s.target = "candidate" /\ s.host # "v2"
Reopened == s.final # "none" /\ s.result # "none" => s.final \in {"ok","lost"}
NoPhantom == s.op \in Ops /\ s.ack => s.result # "none" /\ s.final # "lost"
NoUpgrade == s.final # "none" =>
    IF s.op = "verify" THEN s.label = "integrity" ELSE s.label = s.grade
Output == s.final # "none" /\ s.result # "none" =>
    (s.op = "note" /\ s.result = "note") \/
    (s.op = "verify" /\ s.result = "match") \/
    (s.op \in Writes /\ s.result = "package")
Classified == s.pc \in {"unavailable","observed"}
Suffix == s.frames /\ (s.intent # "none" \/ s.done # "none")
ValidFrame ==
    /\ s.intent = "exact" /\ s.grade \in Reviewable
    /\ s.done \in {"none","torn","v2"}
    /\ s.done = "v2" => s.timing \in {"ok","deadline","cancelled"}
Structure == Classified /\ Suffix => (s.pc = "observed") = ValidFrame
Quarantined == s.pc = "unavailable" => s.hold /\ ~s.ready /\ s.host = "unavailable"
Torn == s.pc = "observed" /\ Suffix /\ s.done \in {"none","torn"} =>
    s.host = "pending" /\ s.hold
OriginalsRequired == s.pc = "observed" /\ Suffix /\ s.done = "v2" =>
    (s.host = "v2") = (s.backup /\ s.fault = "ok")
Orphan == s.pc = "observed" /\ s.intent = "none" /\ s.done = "none" /\
    (s.backup \/ s.edge = "backup") /\ s.grade \in Eligible =>
    s.host = "pending" /\ s.hold /\ ~s.ready
Withdrawal == s.local /\ s.edge \in {"syncFailure","changedOriginal","mixedFormat"} =>
    s.intent = "exact" /\ s.done = "none" /\ s.confirmed = 2
Stopped == s.pc = "observed" /\ Suffix /\ s.done = "v2" /\ s.timing \in Late =>
    s.grade = s.timing
Physical == s.local /\ s.edge \in Late /\ s.pc = "observed" =>
    s.host = "v2" /\ s.grade = s.edge
ReviewOnly == Using /\ s.grade \in Late => s.op \in {"impact","note"}
=========================================================================
