-------------------------- MODULE SandboxDraft --------------------------
EXTENDS Naturals, Sequences
\* Start with one finished two-file proposal, then allow one further edit
\* and one more request against its complete result. Only receipts of
\* finished proposals appear in history. No history item confers authority.
VARIABLE p
Disk == <<10,20>>
First == <<11,21>>
Second == <<11,22>>
Ref(n) == <<n,100+n>>
Delta(base,body) == << <<base[1],body[1]>>, <<base[2],body[2]>> >>
Receipt(n,patch) == [id |-> Ref(n), patch |-> patch]
Original == Receipt(1,Delta(Disk,First))
Child == Receipt(2,Delta(Disk,Second))
Latest == p.history[Len(p.history)]
Expected == IF Len(p.history) = 1 THEN First ELSE Second
Empty == <<0,0>>

\* An active reference is just (task,digest) in a specific terminal.
\* The live grant is external. This request starts without a decision,
\* inspected bytes, old handles, a guest input set or execution results.
Start(history,active) ==
    [pc |-> "choose", history |-> history, active |-> active, disk |-> Disk, turn |-> Len(history),
     cache |-> 1, grant |-> 1, authorized |-> FALSE, reviewed |-> <<>>,
     key |-> "none", problem |-> "none", restored |-> Empty, sent |-> FALSE,
     inspected |-> {}, handles |-> {}, action |-> "none", guest |-> Empty,
     result |-> "none", install |-> FALSE, advanced |-> FALSE]
Init == p = Start(<<Original>>,Ref(1))
Terminal == p.pc = "end"
Stop == {"base","r","y","s","f","restart","forget"}
Choose ==
    /\ p.pc = "choose"
    /\ \E key \in Stop \cup {"request","review"} :
       LET leave == key \in {"base","r","y","s","f","restart","forget"}
       IN p' = [p EXCEPT !.key = key, !.pc = IF key = "request" THEN "check" ELSE "end",
                !.active = IF leave THEN <<>> ELSE p.active,
                !.grant = IF key \in {"r","y","s","f","restart"} THEN 0 ELSE p.grant,
                !.cache = IF key \in {"restart","forget"} THEN 0 ELSE p.cache,
                !.reviewed = IF key = "review" THEN p.active ELSE <<>>,
                !.install = FALSE]

\* Re-resolve this terminal's ticket before consulting a stored reference.
\* A same-letter renewal is a distinct grant even with identical rights.
Lost == {"peer","revoke","renew","root","account","policy"}
Check ==
    /\ p.pc = "check"
    /\ \E e \in Lost \cup {"ok"} :
       LET current == e \notin {"peer","revoke","renew","root","account","policy"}
       IN p' = [p EXCEPT !.problem = e, !.pc = IF current THEN "receipt" ELSE "end",
                !.active = IF current THEN p.active ELSE <<>>, !.authorized = current]

BadRecord == {"missing","otherTask","digest","expired","unfinished","outstanding"}
Reopen ==
    /\ p.pc = "receipt"
    /\ \E e \in BadRecord \cup {"ok"} :
       LET task == IF e = "otherTask" THEN 0 ELSE Latest.id[1]
           digest == IF e = "digest" THEN 0 ELSE Latest.id[2]
           exact == task = p.active[1] /\ digest = p.active[2]
           eligible == e \notin {"missing","expired","unfinished","outstanding"}
       IN p' = [p EXCEPT !.problem = e,
                !.pc = IF p.authorized /\ exact /\ eligible THEN "restore" ELSE "end"]

\* Recompute every changed preimage, including files the next request may
\* never inspect. Reapply on disk bytes and reproduce the complete diff.
BadSource == {"staleA","staleB","seal","alias","budget","patch","postimage"}
Restore ==
    /\ p.pc = "restore"
    /\ \E e \in BadSource \cup {"ok"} :
       LET patch == Latest.patch
           a == IF e = "staleA" THEN 9 ELSE p.disk[1]
           b == IF e = "staleB" THEN 9 ELSE p.disk[2]
           view == <<patch[1][2],IF e = "postimage" THEN 99 ELSE patch[2][2]>>
           exact == a = patch[1][1] /\ b = patch[2][1] /\ view = Expected
           rebuilt == IF e = "patch" THEN <<patch[2]>> ELSE Delta(p.disk,view)
           ok == exact /\ rebuilt = patch /\ e \notin {"seal","alias","budget"}
       IN p' = [p EXCEPT !.problem = e, !.pc = IF ok THEN "issue" ELSE "end",
                !.restored = IF ok THEN view ELSE Empty]

Issue ==
    /\ p.pc = "issue"
    /\ \E e \in {"ok","lateGrant","lateInput"} :
       LET send == p.authorized /\ e \notin {"lateGrant","lateInput"}
       IN p' = [p EXCEPT !.problem = e, !.sent = send,
                !.active = IF e = "lateGrant" THEN <<>> ELSE p.active,
                !.pc = IF send THEN "inspect" ELSE "end"]

\* A catalog entry is not an inspection. The empty set includes a failed
\* lookup. A span belongs to this request, even if its wire name repeats.
Inspect ==
    /\ p.pc = "inspect"
    /\ \E files \in SUBSET {1,2} :
       p' = [p EXCEPT !.pc = "act", !.inspected = files,
             !.handles = {<<Len(p.history)+1,i>> : i \in files}]
EditOps == {"edit","oldSpan","diskOld"}
Act ==
    /\ p.pc = "act"
    /\ \E action \in {"answer","run","failedRun","error"}
                      \cup (IF Len(p.history) = 1 THEN EditOps ELSE {}) :
       LET handle == <<IF action = "oldSpan" THEN 1 ELSE 2,2>>
           before == IF action = "diskOld" THEN 20 ELSE 21
           edit == action \in EditOps /\ handle \in p.handles /\ before = p.restored[2]
           run == action \in {"run","failedRun"} /\ 1 \in p.inspected
           input == <<p.restored[1],IF 2 \in p.inspected THEN p.restored[2] ELSE 0>>
           result == CASE run -> "unverified"
                       [] action = "answer" /\ p.inspected # {} -> "answered"
                       [] OTHER -> "none"
       IN p' = [p EXCEPT !.action = action, !.pc = IF edit THEN "settle" ELSE "return",
                !.guest = IF run THEN input ELSE Empty, !.result = result,
                !.active = p.active]

\* The user edits B again. A stays in the full diff even when the latest
\* request only inspected B. Losing the finish or commit keeps the parent.
Failed == {"noFinish","lastEditFailed","lost","sync","cancel"}
Settle ==
    /\ p.pc = "settle"
    /\ \E e \in Failed \cup {"ok"} :
       LET complete == e \notin {"noFinish","lastEditFailed","lost","sync","cancel"}
           updated == <<p.restored[1],22>>
           next == Receipt(2,Delta(p.disk,updated))
       IN p' = [p EXCEPT !.problem = e, !.advanced = complete,
                !.history = IF complete THEN Append(p.history,next) ELSE p.history,
                !.active = IF complete THEN next.id ELSE p.active,
                !.result = IF complete THEN "unverified" ELSE "none",
                !.pc = IF complete THEN "saved" ELSE "return"]
Again == p.pc = "saved" /\ p' = [Start(p.history,p.active) EXCEPT !.turn = 2]

\* A later /review selects the last completed proposal. The just-finished
\* inspection or failed edit can have a newer task ID and no patch.
Return ==
    /\ p.pc = "return"
    /\ \E review \in BOOLEAN :
       p' = [p EXCEPT !.pc = "end", !.reviewed = IF review THEN p.active ELSE <<>>]

Next == Choose \/ Check \/ Reopen \/ Restore \/ Issue \/ Inspect \/ Act
        \/ Settle \/ Again \/ Return \/ (Terminal /\ UNCHANGED p)
Spec == Init /\ [][Next]_p /\ WF_p(Next)
Terminates == <>Terminal

Host == p.disk = <<10,20>> /\ ~p.install
Released == p.key \in Stop => Terminal /\ p.active = <<>> /\ ~p.sent
BaseOnly == p.key = "base" => p.cache = 1 /\ p.grant = 1 /\ p.history # <<>>
Review == (p.key = "review" => Terminal /\ p.reviewed = p.active /\ ~p.sent)
          /\ (p.reviewed # <<>> => p.reviewed = Ref(Len(p.history)))
Local == p.problem \in Lost => Terminal /\ ~p.authorized /\ p.active = <<>> /\ ~p.sent
NoCarry == p.pc = "choose" => ~p.authorized /\ p.handles = {} /\ p.inspected = {}
           /\ p.guest = Empty /\ p.restored = Empty /\ p.result = "none"
Required == p.problem \in BadRecord \cup BadSource =>
    Terminal /\ ~p.sent /\ p.restored = Empty
Fresh == p.problem \in {"lateGrant","lateInput"} =>
    Terminal /\ ~p.sent /\ (p.problem = "lateGrant" => p.active = <<>>)
Rebuilt == p.sent => p.authorized /\ p.restored = (IF p.advanced THEN First ELSE Expected)
Unopened == p.action = "none" =>
    p.guest = Empty /\ p.result = "none" /\ (p.pc # "act" => p.handles = {} /\ p.inspected = {})
Guest == p.guest # Empty =>
    /\ p.action \in {"run","failedRun"} /\ 1 \in p.inspected
    /\ p.guest[1] = Expected[1]
    /\ p.guest[2] = IF 2 \in p.inspected THEN Expected[2] ELSE 0
    /\ p.result = "unverified"
Exact == p.pc = "settle" => p.action = "edit" /\ 2 \in p.inspected
Retained == p.key \notin Stop /\ p.problem \notin Lost \cup {"lateGrant"} =>
    p.active = Ref(Len(p.history))
Private == p.advanced => p.problem = "ok" /\ p.result = "unverified" /\ ~p.install
History == Len(p.history) = (IF p.advanced THEN p.turn+1 ELSE p.turn)
           /\ p.history[1] = Original /\ (Len(p.history) = 2 => p.history[2] = Child)
Progress == (p.pc = "saved" \/ (Terminal /\ p.action = "edit" /\ 2 \in p.inspected /\ p.problem = "ok"))
            => p.advanced /\ p.active = Ref(2) /\ Len(p.history) = 2
=============================================================================
