-------------------------- MODULE ReceiptUpgrade --------------------------
EXTENDS Naturals, Sequences
\* Grey, Gray and Red are revision identities in a fixed selection.
\* Rows count occurrences of Grey, Gray and the neighboring comment.
\* A grade carries its checker-bound contract, revision and ordered rows.
VARIABLE u
Turns == <<"failed8","verified8">>
Old == <<"repair8",8,"c8","Grey","Gray","diff",
          <<"c8","Grey",<<1,0,1>> >>,<<"c8","Gray",<<0,1,1>> >>,"verified">>
Rows(rev) == IF rev = "Grey" THEN <<1,0,1>> ELSE <<0,1,1>>
Samples == {"full","missing","failure","otherRevision","oldContract"}
Grade(rev,sample) ==
    LET cid == IF sample = "oldContract" THEN "c8" ELSE "c9"
        seen == IF sample = "otherRevision" THEN "Red" ELSE rev
        values == CASE sample = "missing" -> <<0,1>>
                    [] sample = "failure" -> <<0,0,1>>
                    [] OTHER -> Rows(rev)
    IN <<cid,seen,values>>
Pass(e,rev) == e[1] = "c9" /\ e[2] = rev /\ e[3] = Rows(rev)

Init ==
    u = [pc |-> "recover", old |-> Old, turns |-> Turns, recorded |-> "none",
         copied |-> FALSE, effects |-> FALSE, context |-> FALSE, live |-> FALSE,
         checker |-> 0, review |-> "none", claims |-> 0, path |-> "none",
         permit |-> FALSE, revision |-> "none", started |-> FALSE,
         before |-> <<>>, after |-> <<>>, gate |-> "none", receipt |-> <<>>,
         result |-> "none", read |-> "none", damage |-> "none",
         visited |-> <<>>, audit |-> "none"]

\* Recovery preserves the historical verdict but transfers no authority.
Recover ==
    /\ u.pc = "recover"
    /\ u' = [u EXCEPT !.pc = "review", !.recorded = u.old[9],
                      !.copied = FALSE, !.effects = FALSE, !.context = FALSE, !.live = FALSE]

\* Unchanged inputs, policy and age. Only the active checker varies.
Review ==
    /\ u.pc = "review"
    /\ \E now \in {8,9} :
       LET same == now = u.old[2]
       IN u' = [u EXCEPT !.checker = now, !.review = IF same THEN u.recorded ELSE "stale",
                         !.claims = IF same THEN 6 ELSE 0,
                         !.pc = IF now = 8 THEN "done" ELSE "choose"]

\* --from addresses the first failed task and needs the original contract.
\* The other historical paths require a current receipt from the repair.
Historical ==
    /\ u.pc = "choose"
    /\ \E op \in {"from","export","candidate"} :
       LET launch == IF op = "from" THEN u.checker = 8 ELSE u.review = "verified"
           refusal == IF op = "from" THEN "blocked" ELSE "stale"
       IN u' = [u EXCEPT !.pc = "done", !.path = op, !.started = launch,
                         !.result = IF launch THEN "dispatched" ELSE refusal]

\* Separate task using the explicitly supplied external diff and full
\* --expected-revision Gray. No lookup of the old receipt by this task.
ImportPatch ==
    /\ u.pc = "choose"
    /\ \E allow \in BOOLEAN, post \in {"Gray","Red"} :
       LET start == allow /\ post = "Gray"
       IN u' = [u EXCEPT !.path = "external", !.permit = allow, !.revision = post,
                         !.started = start, !.pc = IF start THEN "base" ELSE "done",
                         !.result = IF start THEN "none" ELSE IF allow THEN "stale" ELSE "blocked"]

Baseline ==
    /\ u.pc = "base"
    /\ \E sample \in Samples :
       LET e == Grade("Grey",sample)
       IN u' = [u EXCEPT !.before = e, !.pc = IF Pass(e,"Grey") THEN "patch" ELSE "done"]

Candidate ==
    /\ u.pc = "patch"
    /\ \E sample \in Samples :
       LET e == Grade(u.revision,sample)
       IN u' = [u EXCEPT !.after = e, !.pc = IF Pass(e,u.revision) THEN "seal" ELSE "done"]

\* A failed final barrier withholds a positive receipt.
Seal ==
    /\ u.pc = "seal"
    /\ \E guard \in {"ready","changed","revoked","unsynced"} :
       LET ok == guard = "ready"
           fresh == <<"check9",u.checker,"c9","Grey",u.revision,"diff",u.before,u.after,"verified">>
       IN u' = [u EXCEPT !.gate = guard, !.receipt = IF ok THEN fresh ELSE <<>>,
                         !.result = IF ok THEN "verified" ELSE "withheld",
                         !.pc = IF ok THEN "turn" ELSE "done"]

\* A separate bounded read, with a new explicit file selection.
NewTurn ==
    /\ u.pc = "turn"
    /\ \E selected \in BOOLEAN :
       LET append == selected
       IN u' = [u EXCEPT !.read = IF selected THEN "granted" ELSE "denied",
                         !.turns = IF append THEN Append(u.turns,"answered9") ELSE u.turns,
                         !.pc = IF append THEN "copy" ELSE "done"]

\* Audit a disposable copy. A good latest task cannot excuse a torn or
\* unsettled earlier journal. Ordinary latest-only navigation is separate.
Copy ==
    /\ u.pc = "copy"
    /\ \E damage \in {"clean","tornFirst","pendingMiddle","tornLast"} :
       u' = [u EXCEPT !.damage = damage, !.pc = "audit"]
Visit ==
    /\ u.pc = "audit"
    /\ LET i == Len(u.visited) + 1
           bad == (i = 1 /\ u.damage = "tornFirst")
               \/ (i = 2 /\ u.damage = "pendingMiddle")
               \/ (i = 3 /\ u.damage = "tornLast")
           stop == bad \/ i = Len(u.turns)
       IN u' = [u EXCEPT !.visited = Append(u.visited,u.turns[i]),
                         !.pc = IF stop THEN "done" ELSE "audit",
                         !.audit = IF bad THEN "unresolved" ELSE IF stop THEN "answered" ELSE "none"]

Next == Recover \/ Review \/ Historical \/ ImportPatch \/ Baseline \/ Candidate
        \/ Seal \/ NewTurn \/ Copy \/ Visit \/ (u.pc = "done" /\ UNCHANGED u)
Spec == Init /\ [][Next]_u /\ WF_u(Next)

\* Oracles keep the original receipt distinct from a present claim.
HistoricalOnly ==
    /\ ~u.copied /\ ~u.effects /\ ~u.context /\ ~u.live
    /\ u.old = Old
    /\ (u.pc # "recover" => u.recorded = "verified")
Freshness ==
    /\ (u.checker = 8 => (u.review = "verified" /\ u.claims = 6))
    /\ (u.checker = 9 => (u.review = "stale" /\ u.claims = 0))
NoReuse ==
    u.path \in {"candidate","export","from"} =>
      (~u.started /\ u.result = (IF u.path = "from" THEN "blocked" ELSE "stale"))
Pinned ==
    u.path = "external" =>
      /\ u.started = (u.permit /\ u.revision = "Gray")
      /\ (~u.started => (u.before = <<>> /\ u.after = <<>> /\ u.receipt = <<>>))
FreshBase ==
    (u.pc = "patch" \/ u.after # <<>>) =>
       (u.started /\ u.before = <<"c9","Grey",<<1,0,1>> >>)
FreshPatch ==
    (u.pc = "seal" \/ u.gate # "none") =>
       u.after = <<"c9","Gray",<<0,1,1>> >>
Issued ==
    /\ (u.result = "verified") = (u.receipt # <<>>)
    /\ (u.gate = "ready") = (u.result = "verified")
    /\ (u.receipt # <<>> =>
            u.receipt = <<"check9",9,"c9","Grey","Gray","diff",
                           <<"c9","Grey",<<1,0,1>> >>,<<"c9","Gray",<<0,1,1>> >>,"verified">>)
Mixed ==
    /\ u.turns = (IF u.read = "granted" THEN <<"failed8","verified8","answered9">> ELSE Turns)
    /\ (u.read # "none" => u.result = "verified")
    /\ (u.damage # "none" => u.read = "granted")
CompleteAudit ==
    (u.damage # "none" /\ u.pc = "done") =>
       CASE u.damage = "clean" -> (u.audit = "answered" /\ u.visited = u.turns)
         [] u.damage = "tornFirst" -> (u.audit = "unresolved" /\ u.visited = <<"failed8">>)
         [] u.damage = "pendingMiddle" -> (u.audit = "unresolved" /\ u.visited = Turns)
         [] OTHER -> (u.audit = "unresolved" /\ u.visited = u.turns)
Terminates == <>(u.pc = "done")
============================================================================
