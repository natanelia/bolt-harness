-------------------------- MODULE GuidedFinish --------------------------
EXTENDS Naturals, Sequences
\* Project chat can accept an exact change and an explicit conclusion in
\* one decision. Only an ordinary independently checked change can verify.
VARIABLE p
Init == p = [pc |-> "start", kind |-> "start"]
Terminal == p.pc = "end"
Flow == p.kind = "task"

\* Wire shape before execution. One bad field at a time, other fields at
\* their inclusive limits. Absence and a present null are different inputs.
Malformed == {"null","number","blank","long","sensitive","empty","more",
              "replace","delete","emptyOld","oldCR","oldLF","newCR","newLF",
              "largeEdit","unsafeEdit","unknown"}
Decode(f) ==
    LET summary == IF f = "long" THEN 513 ELSE 512
        bytes == IF f = "largeEdit" THEN 1025 ELSE 1024
        count == CASE f = "empty" -> 0 [] f = "more" -> 2 [] OTHER -> 1
        shape == f \notin {"null","number","blank","sensitive","unknown"}
        exact == count = 1 /\ f \notin {"replace","delete","emptyOld"}
        line == f \notin {"oldCR","oldLF","newCR","newLF","unsafeEdit"}
    IN CASE f = "omitted" -> "plain"
         [] shape /\ summary <= 512 /\ exact /\ line /\ bytes <= 1024 -> "pair"
         [] OTHER -> "reject"
Wire ==
    /\ p.pc = "start"
    /\ \E f \in Malformed \cup {"ok","omitted"} :
        p' = [kind |-> "wire", pc |-> "end", form |-> f, parsed |-> Decode(f)]

\* Tokens represent whole Unicode scalars. At is the first matching offset.
\* The second search must begin ONE scalar later to catch overlaps.
Rows == {<<1>>,<<2>>,<<1,1>>,<<1,2>>,<<2,1>>,<<2,2>>,
         <<1,1,1>>,<<1,1,2>>,<<1,2,1>>,<<1,2,2>>,
         <<2,1,1>>,<<2,1,2>>,<<2,2,1>>,<<2,2,2>>}
Hits(body,old) ==
    {i \in 1..Len(body) : i+Len(old) <= Len(body)+1 /\ SubSeq(body,i,i+Len(old)-1) = old}
At(body,old) ==
    LET hits == Hits(body,old)
        first == IF hits = {} THEN 0 ELSE CHOOSE i \in hits : \A j \in hits : i <= j
        later == \E j \in hits : j >= first+1
    IN IF first > 0 /\ ~later THEN first ELSE 0
Find ==
    /\ p.pc = "start"
    /\ \E body, old \in Rows :
        LET i == At(body,old)
            result == IF i = 0 THEN body ELSE
                      SubSeq(body,1,i-1) \o <<3>> \o SubSeq(body,i+Len(old),Len(body))
        IN p' = [kind |-> "find", pc |-> "end", body |-> body, old |-> old,
                 index |-> i, result |-> result]

\* Each task starts before the model wait. A single scenario perturbs an
\* otherwise eligible project turn. A generic Chat example can exist with
\* no paired offer. A schema variant is a parser hint, never a grant.
NoOffer == {"read","full","otherRoute","addons","minimal","auto","fix","selection",
            "contract","explain","priorEdit","branch","parent","session","follow",
            "recipe","deletion","problem","noSpan","several","protected","wide",
            "longLine","noRoom","oldCue","otherCue"}
Checked == {"baseFail","checkFail","missingCheck","checked"}
Separate == Checked \cup {"omitted","laterFinish","noProgress"}
WaitFaults == {"revoked","renewed","account","policy","stale","cancel","pending"}
EditFaults == {"badBase","badSpan","oldSpan","spanDigest","badOld","overlap","same",
               "fileLimit","replay","noEdits","changed","sealGuard","sync","afterSeal"}
Scenarios == NoOffer \cup Separate \cup WaitFaults \cup EditFaults \cup Malformed
             \cup {"ok","claim","chatgpt","second","noAccess"}
Required(e) == e = "contract" \/ e \in Checked
Adaptive(e) == e \notin {"full","otherRoute","addons"}
Eligible(e) ==
    /\ Adaptive(e) /\ e \notin {"minimal","auto"}
    /\ e \notin {"read","fix","selection"} /\ ~Required(e) /\ e # "explain"
    /\ e \notin {"priorEdit","branch","parent","session","follow","recipe"}
    /\ e \notin {"deletion","problem"}
OneLine(e) ==
    LET bytes == IF e = "longLine" THEN 1025 ELSE 1024
    IN e \notin {"noSpan","several","protected","wide"} /\ bytes <= 1024

Prompt ==
    /\ p.pc = "start"
    /\ \E e \in Scenarios :
       LET current == IF e \in {"second","oldCue","otherCue"} THEN 2 ELSE 1
           trust == e \notin {"read","full","noAccess"}
           chat == Adaptive(e) /\ e \notin {"read","fix"} /\ (OneLine(e) \/ e \in {"wide","longLine"})
           shown == chat /\ e \notin {"noRoom","minimal","auto","oldCue","otherCue"}
           paired == shown /\ OneLine(e) /\ Eligible(e)
           reply == CASE e \in Separate -> "omitted" [] e \in Malformed -> e [] OTHER -> "ok"
           hint == IF shown THEN current ELSE IF e = "oldCue" THEN 1 ELSE 0
       IN p' = [kind |-> "task", pc |-> "wait", test |-> e, fault |-> "none",
                schema |-> e \notin {"minimal","auto","addons","deletion","session"},
                grant |-> trust, offered |-> paired, cue |-> hint, turn |-> current,
                parsed |-> Decode(reply), required |-> Required(e), admitted |-> FALSE,
                before |-> FALSE, after |-> FALSE, sealed |-> FALSE, summary |-> FALSE,
                finished |-> FALSE, verified |-> FALSE, issue |-> "none", calls |-> 1,
                receipt |-> FALSE, publish |-> FALSE, backup |-> FALSE, intent |-> FALSE,
                swapped |-> FALSE, saved |-> FALSE, unresolved |-> FALSE, lateStop |-> FALSE,
                deliveredVerified |-> FALSE]

\* Observe a response, including expiration of the original grant while
\* waiting. The controller checks the projected cue's actual turn number.
Reply ==
    /\ p.pc = "wait"
    /\ LET e == p.test
           pair == p.grant /\ Eligible(e) /\ OneLine(e) /\ p.cue = p.turn
           valid == e \notin WaitFaults /\ (p.parsed = "plain" \/ (p.parsed = "pair" /\ pair))
           baseline == valid /\ p.required
       IN p' = [p EXCEPT !.pc = IF valid /\ e # "baseFail" THEN "edit" ELSE "end",
                !.admitted = valid, !.before = baseline, !.unresolved = e = "pending"]

\* The span is bound to the current private base. Refuse a changed source
\* and a repeated revision before sealing. No summary is accepted yet.
Edit ==
    /\ p.pc = "edit"
    /\ LET e == p.test
           span == e \notin {"badBase","badSpan","oldSpan","spanDigest"}
           body == IF e = "overlap" THEN <<1,1,1>> ELSE <<1,1,2>>
           old == IF e = "badOld" THEN <<2,1>> ELSE <<1,1>>
           change == span /\ At(body,old) > 0 /\ e \notin {"same","fileLimit","replay"}
           next == change /\ e \notin {"noEdits","changed"}
       IN p' = [p EXCEPT !.pc = IF next THEN "seal" ELSE "end"]
Seal ==
    /\ p.pc = "seal"
    /\ LET ok == p.test \notin {"sealGuard","sync"}
       IN p' = [p EXCEPT !.pc = IF ok THEN "conclude" ELSE "end", !.sealed = ok]

\* The plain fallback needs another decision to finish an unchecked edit.
\* Omission alone leaves a private candidate. The checked control can verify
\* only with a good baseline, complete passing evidence and current inputs.
Conclude ==
    /\ p.pc = "conclude"
    /\ LET e == p.test
           current == e # "afterSeal"
           done == current /\ ~p.required /\ (p.parsed = "pair" \/ e = "laterFinish")
           checked == p.required /\ current
           passed == checked /\ p.before /\ e \notin {"checkFail","missingCheck"}
           issue == CASE done -> "unchecked" [] passed -> "none"
                      [] e = "noProgress" -> "unfinished" [] OTHER -> "blocked"
           calls == CASE e = "laterFinish" -> 2 [] e = "noProgress" -> 3 [] OTHER -> p.calls
       IN p' = [p EXCEPT !.pc = "commit", !.after = checked, !.calls = calls,
                !.finished = done, !.summary = done, !.verified = passed, !.issue = issue]

\* A failed receipt barrier, additional issue or unresolved effect survives
\* independent of the model report. Here receipt means durable delivery.
CommitFaults == {"journal","extra","unfinishedEffect","wrongGrant","drift","limit",
                 "unsupported","wrongTarget","wrongCandidate","deny"}
Commit ==
    /\ p.pc = "commit"
    /\ \E e \in (IF p.finished \/ p.verified THEN CommitFaults \cup {"none"} ELSE {"none"}) :
       LET synced == e # "journal"
           resolved == e # "unfinishedEffect"
           clean == e # "extra"
           partial == p.issue \in {"unchecked","unfinished"} /\ ~p.required
           ready == clean /\ resolved /\ (p.verified \/ (partial /\ p.finished))
           rights == p.grant /\ e \notin {"wrongGrant","deny"}
           target == e \notin {"drift","unsupported","wrongTarget","wrongCandidate","limit"}
           start == synced /\ ready /\ rights /\ target
       IN p' = [p EXCEPT !.pc = IF start THEN "backup" ELSE "end", !.fault = e,
                !.receipt = synced, !.publish = start, !.unresolved = ~resolved]

\* One current file. After starting to write originals, a failed call can
\* leave evidence requiring recovery even when no exchange was attempted.
BackupFaults == {"backupIO","revokeBeforeIntent","staleBase","shortIntent","intentSync"}
Backup ==
    /\ p.pc = "backup"
    /\ \E e \in BackupFaults \cup {"none"} :
       LET copied == e # "backupIO"
           current == e \notin {"revokeBeforeIntent","staleBase"}
           intent == copied /\ current /\ e \notin {"shortIntent","intentSync"}
       IN p' = [p EXCEPT !.pc = IF intent THEN "exchange" ELSE "end", !.fault = e,
                !.backup = copied, !.intent = intent, !.unresolved = TRUE]
ExchangeFaults == {"lateRevoke","lateRenew","latePolicy","preimage","staged","race","crash"}
Exchange ==
    /\ p.pc = "exchange"
    /\ \E e \in ExchangeFaults \cup {"none"} :
       LET permitted == e \notin {"lateRevoke","lateRenew","latePolicy"}
           attempt == permitted /\ e \notin {"preimage","staged"}
           complete == attempt /\ e \notin {"race","crash"}
       IN p' = [p EXCEPT !.pc = IF complete THEN "confirm" ELSE "end",
                !.fault = e, !.swapped = attempt]
ConfirmFaults == {"postimage","torn","lost","syncFailure","corrupt","lateCancel","lateDeadline"}
Late == {"lateCancel","lateDeadline"}
Confirm ==
    /\ p.pc = "confirm"
    /\ \E e \in ConfirmFaults \cup {"none"} :
       LET identity == e # "postimage"
           complete == identity /\ e \notin {"torn","lost","syncFailure","corrupt"}
       IN p' = [p EXCEPT !.pc = "end", !.fault = e, !.saved = complete,
                !.lateStop = e \in Late, !.unresolved = ~complete,
                !.deliveredVerified = complete /\ e \notin Late /\ p.verified]

Next == Wire \/ Find \/ Prompt \/ Reply \/ Edit \/ Seal \/ Conclude
        \/ Commit \/ Backup \/ Exchange \/ Confirm \/ (Terminal /\ UNCHANGED p)
Spec == Init /\ [][Next]_p /\ WF_p(Next)
Terminates == <>Terminal

\* Independent checks. Use named positive cases, rather than calling the
\* admission, parser or installation predicates a second time.
Shape == p.kind = "wire" =>
    p.parsed = CASE p.form = "omitted" -> "plain"
                 [] p.form = "ok" -> "pair" [] OTHER -> "reject"
\* Independently recompose the original from each unchanged prefix,
\* the old bytes and the remaining suffix. Include overlapping positions.
Positions(line,text) ==
    {i \in 1..Len(line) :
        SubSeq(line,1,i-1) \o text \o SubSeq(line,i+Len(text),Len(line)) = line}
Unique == p.kind = "find" =>
    LET hits == Positions(p.body,p.old)
    IN (p.index > 0) = (\E j \in hits : hits = {j})
Preserve == p.kind = "find" =>
    IF p.index = 0 THEN p.result = p.body ELSE
        LET i == p.index
            finish == i + Len(p.old) - 1
        IN /\ i \in Positions(p.body,p.old)
           /\ Len(p.result) + Len(p.old) = Len(p.body) + 1
           /\ p.result[i] = 3
           /\ \A k \in 1..(i-1) : p.body[k] = p.result[k]
           /\ \A k \in (finish+1)..Len(p.body) : p.body[k] = p.result[k-Len(p.old)+1]

Offered == Flow => p.offered = (p.test \notin NoOffer \cup Checked)
Stable == Flow /\ p.test \in {"read","ok","full","contract"} => p.schema
Current == Flow /\ p.admitted /\ p.parsed = "pair" =>
    p.offered /\ p.grant /\ p.cue = p.turn /\ ~p.required
Blocked == Flow /\ p.test \in NoOffer \cup Malformed \cup WaitFaults \cup {"noAccess"} =>
    ~p.admitted /\ ~p.before /\ ~p.sealed /\ ~p.after /\ ~p.finished /\ ~p.publish
NoEffect == Flow /\ p.test = "pending" /\ Terminal => p.unresolved /\ ~p.saved
Ordinary == Flow /\ p.test \in Separate /\ p.pc # "wait" =>
    p.parsed = "plain" /\ p.admitted /\ p.before = (p.test \in Checked)
Exact == Flow /\ p.sealed =>
    p.admitted /\ p.test \notin ((EditFaults \ {"afterSeal"}) \cup {"baseFail"})
PrivateFirst == Flow /\ (p.summary \/ p.finished \/ p.after) => p.sealed
Conclusion == Flow /\ p.finished =>
    p.summary /\ p.test \in {"ok","claim","chatgpt","second","laterFinish"}
    /\ p.issue = "unchecked" /\ ~p.required
NoPromotion == Flow /\ p.verified =>
    p.test = "checked" /\ p.parsed = "plain" /\ p.after /\ p.before /\ ~p.summary
Calls == Flow => p.calls = IF p.summary /\ p.test = "laterFinish" THEN 2
                           ELSE IF p.issue = "unfinished" THEN 3 ELSE 1
Explicit == Flow /\ p.publish =>
    (p.finished /\ p.summary /\ p.issue = "unchecked" /\ ~p.required) \/ p.verified
Accounted == Flow /\ p.publish =>
    p.receipt /\ p.sealed /\ p.grant /\ p.fault \notin CommitFaults
Durable == Flow /\ p.intent => p.publish /\ p.backup /\ p.fault \notin BackupFaults
Fresh == Flow /\ p.swapped =>
    p.intent /\ p.fault \notin (ExchangeFaults \ {"race","crash"})
Lost == Flow /\ p.fault \in {"race","crash"} => Terminal /\ p.swapped /\ p.unresolved
Acknowledged == Flow /\ p.saved =>
    p.swapped /\ ~p.unresolved /\ p.fault \in Late \cup {"none"}
Recovery == Flow /\ Terminal /\ (p.publish \/ p.fault = "unfinishedEffect") =>
    p.unresolved = ~p.saved
Stop == Flow /\ p.fault \in Late => p.saved /\ p.lateStop
\* An accepted installation requires both a sound grade and acknowledged
\* delivery. A verified private candidate alone does not prove the latter.
Verdict == Flow /\ Terminal =>
    p.deliveredVerified = (p.test = "checked" /\ p.fault = "none" /\ p.receipt
                           /\ p.saved /\ ~p.unresolved /\ ~p.lateStop)
Complete == Flow /\ Terminal /\ p.fault = "none"
            /\ p.test \in {"ok","claim","chatgpt","second","laterFinish","checked"} =>
    p.saved /\ (p.summary = (p.test # "checked")) /\ (p.verified = (p.test = "checked"))
=============================================================================
