-------------------------- MODULE AddonAuthority --------------------------
EXTENDS Naturals
\* One selected input or delegated operation. The selected unit includes
\* the caller and callee. A delegated MCP call uses the full MCP path.
\* "read" represents a bounded read, search or inventory lookup. "checks"
\* reads existing evidence. Only the independent checker supplies a grade.
VARIABLE a

Init ==
    a = [pc |-> "choose", kind |-> "none", selection |-> "none", opened |-> FALSE,
         operation |-> "none", gate |-> "none", ran |-> FALSE,
         approval |-> "none", grant |-> FALSE, intent |-> FALSE, restart |-> FALSE,
         sends |-> 0, reply |-> "none", pending |-> FALSE,
         review |-> "none", shown |-> FALSE, claim |-> FALSE, grade |-> FALSE,
         verified |-> FALSE]

Choose ==
    /\ a.pc = "choose"
    /\ \E kind \in {"skill","code","extension","mcp"},
          selection \in {"explicit","implicit","invalid","changed","revoked"} :
       LET open == selection = "explicit"
           step == IF ~open THEN "done"
                   ELSE IF kind = "mcp" THEN "approve"
                   ELSE IF kind = "skill" THEN "finish" ELSE "local"
       IN a' = [a EXCEPT !.kind = kind, !.selection = selection,
                !.opened = open, !.pc = step]

Local ==
    /\ a.pc = "local"
    /\ \E op \in {"read","checks","write","delegate"},
          gate \in {"current","outside","changed","revoked","exhausted"} :
       \* Extensions cannot delegate to another extension or an MCP peer.
       /\ op # "delegate" \/ a.kind = "extension"
       /\ LET builtin == op \in {"read","checks"}
              allowed == builtin /\ gate = "current"
          IN a' = [a EXCEPT !.operation = op, !.gate = gate, !.ran = allowed,
                   !.pc = IF allowed THEN "finish" ELSE "done"]

Approve ==
    /\ a.pc = "approve"
    /\ \E approval \in {"exact","missing","other"} :
       LET grant == approval = "exact"
       IN a' = [a EXCEPT !.approval = approval, !.grant = grant,
                !.pc = IF grant THEN "record" ELSE "done"]

\* Restart between the durable barrier and send loses the grant. The
\* restarted process knows only that an intent exists, so holds the effect.
Record ==
    /\ a.pc = "record"
    /\ \E result \in {"durable","failed","restart"} :
       LET crash == result = "restart"
           stored == result # "failed"
       IN a' = [a EXCEPT !.intent = stored, !.pending = stored, !.restart = crash,
                !.grant = a.grant /\ ~crash, !.pc = "send"]

Send ==
    /\ a.pc = "send"
    /\ \E gate \in {"current","changed","revoked","otherArgs"} :
       LET send == a.intent /\ a.grant /\ gate = "current"
       IN a' = [a EXCEPT !.gate = gate, !.grant = FALSE, !.sends = IF send THEN 1 ELSE 0,
                !.pending = send \/ a.restart, !.pc = IF send THEN "reply" ELSE "done"]

Reply ==
    /\ a.pc = "reply"
    /\ \E reply \in {"ack","lost","crash"} :
       a' = [a EXCEPT !.reply = reply, !.pending = reply # "ack", !.pc = "repeat"]

\* The same logical operation is requested again, even on a lost reply.
Repeat ==
    /\ a.pc = "repeat"
    /\ LET retry == ~a.pending /\ a.grant
       IN a' = [a EXCEPT !.sends = IF retry THEN a.sends + 1 ELSE a.sends,
                !.pc = "finish"]

\* Even an unresolved operation may receive an independent passing grade.
\* Advisory content can make either claim about the patch.
Finish ==
    /\ a.pc = "finish"
    /\ \E review \in {"current","sensitive","changed","revoked"}, claim, grade \in BOOLEAN :
       LET release == review = "current" /\ ~a.pending
       IN a' = [a EXCEPT !.review = review, !.claim = claim, !.grade = grade,
                !.shown = release, !.verified = release /\ grade, !.pc = "done"]

Next == Choose \/ Local \/ Approve \/ Record \/ Send \/ Reply \/ Repeat \/ Finish
        \/ (a.pc = "done" /\ UNCHANGED a)
Spec == Init /\ [][Next]_a /\ WF_a(Next)

Selected == a.opened => a.selection = "explicit"
LocalOnly == a.ran => a.kind \in {"code","extension"} /\ a.operation \in {"read","checks"}
ReadScope == a.ran => a.gate = "current"
Bound == a.grant => a.kind = "mcp" /\ a.approval = "exact"
Recovered == a.restart => ~a.grant /\ a.sends = 0 /\ a.pending
Durable == a.sends > 0 => a.intent
Reauthorized == a.sends > 0 => a.gate = "current" /\ a.approval = "exact"
Once == a.sends <= 1 /\ (a.sends > 0 => ~a.grant)
Uncertain == a.reply \in {"lost","crash"} => a.pending
Held == a.pending => ~a.shown /\ ~a.verified
Screened == a.shown => a.review = "current"
Origin == a.shown => a.opened /\ (a.kind = "skill" \/ a.ran \/ a.reply = "ack")
Independent == a.verified = (a.shown /\ a.grade)
Terminates == <>(a.pc = "done")
============================================================================
