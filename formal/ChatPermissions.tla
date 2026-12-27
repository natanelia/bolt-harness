----------------------- MODULE ChatPermissions -----------------------
EXTENDS Naturals
\* One ordinary project chat, its previous usage, one permission command
\* or restart, one model decision and an optional live child process.
\* Every value of prior is a cut through the same ongoing conversation.
VARIABLE p

Rights == {"read","trusted","full"}
Commands == Rights \cup {"keep","restart","peerFull","untrust","cancel",
                          "pasted","hook","changed","managedFull","failedSave"}
Operations == {"read","external","edit","test","host","addon"}

Init ==
    \E prior \in Rights \cup {"none"} :
        p = [pc |-> "choose", old |-> prior, key |-> "none", saved |-> prior,
             epoch |-> 1, token |-> IF prior = "full" THEN 1 ELSE 0,
             restart |-> FALSE, narrowed |-> FALSE, ticket |-> 0, grant |-> "none", race |-> "none",
             same |-> TRUE, budget |-> TRUE,
             login |-> 1, folder |-> 1, instructions |-> 1, schema |-> 1,
             requests |-> 2, input |-> 11, cached |-> 5, issued |-> FALSE,
             ask |-> FALSE, live |-> FALSE, edit |-> FALSE, command |-> FALSE,
             origin |-> "none", op |-> "none", approved |-> FALSE,
             spans |-> 0, intent |-> FALSE, started |-> FALSE, pending |-> FALSE,
             atStart |-> "none",
             lost |-> FALSE, passes |-> FALSE, claim |-> FALSE, verified |-> FALSE]

\* A fresh selection replaces the generation even when choosing the same
\* permission. A peer's Full access record cannot populate the local token.
\* 'changed' is a failed comparison across a prompt. 'managedFull' is an
\* attempted Full access selection when the policy excludes it.
Choose ==
    /\ p.pc = "choose"
    /\ \E key \in Commands :
       LET save == key \in Rights
           advance == save \/ key \in {"keep","restart","peerFull","untrust"}
           reset == key = "restart"
           saved == IF save THEN key ELSE IF key = "untrust" THEN "none"
                    ELSE IF key = "peerFull" THEN "full" ELSE p.saved
           epoch == IF save \/ key = "peerFull" THEN 2 ELSE 1
           token == IF save THEN IF key = "full" THEN epoch ELSE 0
                    ELSE IF reset \/ key = "untrust" THEN 0 ELSE p.token
       IN p' = [p EXCEPT !.pc = IF advance THEN "resolve" ELSE "denied",
                !.key = key, !.saved = saved, !.epoch = epoch, !.token = token,
                !.restart = reset, !.narrowed = p.old = "full" /\ key \in {"read","trusted"},
                !.login = p.login, !.folder = p.folder,
                !.requests = IF reset THEN 0 ELSE p.requests,
                !.input = IF reset THEN 0 ELSE p.input,
                !.cached = IF reset THEN 0 ELSE p.cached]

\* Project identity, principal, route and policy are bound together. The
\* model stops at the next permission prompt when a new key is required.
Resolve ==
    /\ p.pc = "resolve"
    /\ LET reuse == p.saved # "none" /\ (p.saved # "full" \/ p.token = p.epoch)
       IN p' = [p EXCEPT !.pc = IF reuse THEN "ready" ELSE "denied",
                !.grant = IF reuse THEN p.saved ELSE "none",
                !.ticket = IF reuse THEN p.epoch ELSE 0,
                !.key = IF reuse THEN "none" ELSE p.key, !.old = "none"]

\* One external event at a dispatch boundary or during a live command.
\* 'renew' includes revoke followed by a grant with the very same rights.
Race ==
    /\ p.pc \in {"ready","reply","spawn","running"} /\ p.race = "none"
    /\ \E event \in {"revoke","renew","downgrade","binding","exhausted"} :
       p' = [p EXCEPT !.race = event,
             !.saved = IF event = "revoke" THEN "none"
                      ELSE IF event = "downgrade" THEN "read" ELSE p.saved,
             !.epoch = IF event \in {"renew","downgrade"} THEN 3 ELSE p.epoch,
             !.same = event # "binding", !.budget = event # "exhausted"]

Current == p.saved = p.grant /\ p.epoch = p.ticket /\ p.same /\ p.budget

\* The dynamic projection can narrow a task (e.g. /ask). The static
\* instructions and tool grammar are fixed across permission changes.
Issue ==
    /\ p.pc = "ready"
    /\ \E ask \in BOOLEAN :
       LET send == Current
           live == p.grant = "full"
           writes == ~ask /\ p.grant # "read"
       IN p' = [p EXCEPT !.pc = IF send THEN "sent" ELSE "denied",
                !.issued = send, !.requests = IF send THEN p.requests + 1 ELSE p.requests,
                !.ask = ask, !.instructions = 1, !.schema = 1,
                !.live = live, !.edit = writes /\ ~live, !.command = writes /\ live]

\* A fixed sample response reports three input tokens, with an unknown
\* cached count. No cache read may be inferred from the unchanged prefix.
Receive ==
    /\ p.pc = "sent"
    /\ p' = [p EXCEPT !.pc = "reply", !.input = p.input + 3, !.cached = p.cached]

\* An assisted decision can propose any operation. A hook itself cannot
\* trigger an effect. Project chat has no implicitly selected add-ons.
Act ==
    /\ p.pc = "reply"
    /\ \E op \in Operations, origin \in {"model","assisted","hook"} :
       LET scope == op = "read"
                    \/ (op = "external" /\ p.grant = "full")
                    \/ (op \in {"edit","test"} /\ p.grant = "trusted" /\ ~p.ask)
                    \/ (op = "host" /\ p.grant = "full" /\ ~p.ask)
           ok == Current /\ origin # "hook" /\ scope
       IN p' = [p EXCEPT !.pc = IF ok THEN "approved" ELSE "denied",
                !.approved = ok, !.origin = IF Current \/ ok THEN origin ELSE "none",
                !.op = IF Current \/ ok THEN op ELSE "none",
                !.spans = IF ok /\ op = "host" THEN 1 ELSE 0]

\* Start with one old live observation to test invalidation. Journal
\* failure and an intervening revocation both have to prevent spawn.
Record ==
    /\ p.pc = "approved" /\ p.op = "host"
    /\ \E synced \in BOOLEAN :
       p' = [p EXCEPT !.pc = "spawn", !.intent = synced,
             !.pending = synced, !.spans = IF synced THEN 0 ELSE p.spans]

Spawn ==
    /\ p.pc = "spawn"
    /\ LET start == p.intent /\ Current
       IN p' = [p EXCEPT !.started = start, !.pending = start, !.atStart = p.race,
                !.pc = IF start THEN "running" ELSE "denied"]

\* Account for completed, interrupted or lost commands. Only a separate
\* independent pass for a project edit can support verification here.
Finish ==
    /\ (p.pc = "approved" /\ p.op # "host") \/ p.pc = "running"
    /\ \E claim, observed \in BOOLEAN :
       LET lost == p.started /\ (~observed \/ ~Current)
           pass == p.op = "edit" /\ observed
       IN p' = [p EXCEPT !.pc = "done", !.lost = lost, !.pending = lost,
                !.claim = claim, !.passes = pass, !.verified = pass]

Terminal == p.pc \in {"denied","done"}
Next == Choose \/ Resolve \/ Race \/ Issue \/ Receive \/ Act \/ Record
        \/ Spawn \/ Finish \/ (Terminal /\ UNCHANGED p)
Spec == Init /\ [][Next]_p /\ WF_p(Next)

HumanChoice == p.key \in {"cancel","hook","pasted","changed","managedFull","failedSave"}
               => p.pc = "denied" /\ p.saved = p.old /\ p.epoch = 1
NewGeneration == p.key \in Rights => p.saved = p.key /\ p.epoch = 2
Forgotten == p.key = "untrust" => p.token = 0 /\ p.saved = "none" /\ ~p.issued
Downgraded == p.narrowed => p.token = 0 /\ ~p.live /\ ~p.command
              /\ (p.approved => p.op \notin {"external","host"})
SessionOnly == (p.restart => p.token = 0)
               /\ (p.key = "peerFull" => p.token # p.epoch)
               /\ (p.grant = "full" => p.ticket = p.token)
Bound == p.grant # "none" => p.ticket > 0
         /\ (p.pc = "ready" /\ p.race = "none" => p.ticket = p.epoch /\ p.saved = p.grant)
SameChat == p.login = 1 /\ p.folder = 1
StablePrefix == p.instructions = 1 /\ p.schema = 1
Calls == p.requests = (IF p.restart THEN 0 ELSE 2) + (IF p.issued THEN 1 ELSE 0)
Usage == p.cached = (IF p.restart THEN 0 ELSE 5)
         /\ p.input = (IF p.restart THEN 0 ELSE 11)
                       + (IF p.issued /\ p.pc # "sent" THEN 3 ELSE 0)
Projection == p.issued => (p.live = (p.grant = "full"))
              /\ (p.edit = (p.grant = "trusted" /\ ~p.ask))
              /\ (p.command = (p.grant = "full" /\ ~p.ask))
Ready == p.pc = "sent" => p.race = "none" /\ p.grant \in Rights
Rechecked == p.pc = "approved" => p.race = "none"
Scope == p.approved =>
         CASE p.op = "read" -> p.grant \in Rights
           [] p.op = "external" -> p.grant = "full"
           [] p.op \in {"edit","test"} -> p.grant = "trusted" /\ ~p.ask
           [] p.op = "host" -> p.grant = "full" /\ ~p.ask
           [] OTHER -> FALSE
Advisory == p.approved => p.origin \in {"model","assisted"}
Durable == p.started => p.intent
FreshSpawn == p.started => p.atStart = "none"
Interrupted == p.pc = "done" /\ p.started /\ p.race # "none" => p.lost
Expired == p.started => p.spans = 0
Uncertain == p.lost => p.pending /\ ~p.verified
Independent == p.verified = p.passes /\ (p.verified => p.op = "edit")
Terminates == <>Terminal
=====================================================================
