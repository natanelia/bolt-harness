----------------------------- MODULE Principal -----------------------------
EXTENDS Naturals
\* A task-specific proof is evidence of continuity, never a new grant.
\* "renewed" means the same verified subject but a new ChatGPT grant,
\* or a changed bearer key for Bedrock (no verified principal there).
VARIABLE a
Init ==
    a = [pc |-> "select", route |-> "none", permitted |-> FALSE,
         looked |-> FALSE, shown |-> FALSE, recorded |-> FALSE,
         resolved |-> FALSE, identity |-> "none", restored |-> FALSE,
         current |-> "none", funded |-> FALSE, durable |-> FALSE,
         sent |-> FALSE, lost |-> FALSE, pending |-> FALSE, public |-> FALSE]

Select ==
    /\ a.pc = "select"
    /\ \E provider \in {"review","chatgpt","bedrock"} :
       \E grant \in BOOLEAN :
        LET see == grant /\ provider = "review"
            open == grant /\ provider # "review"
        IN a' = [a EXCEPT !.route = provider, !.permitted = grant,
                 !.looked = open, !.shown = see,
                 !.pc = IF open THEN "restore" ELSE "done"]

Restore ==
    /\ a.pc = "restore"
    /\ \E saved \in {"recorded","legacy","unresolved"} :
       \E owner \in {"same","renewed","substituted","missing","routeChange"} :
        LET matched == owner = "same" \/ (owner = "renewed" /\ a.route = "chatgpt")
            known == saved # "legacy"
            clean == saved # "unresolved"
            ready == matched /\ known /\ clean
        IN a' = [a EXCEPT !.identity = owner, !.recorded = known,
                 !.resolved = clean, !.restored = ready,
                 !.pc = IF ready THEN "open" ELSE "done"]

Open ==
    /\ a.pc = "open"
    /\ \E latest \in {"same","replaced","logout","revoke","stale"} :
        a' = [a EXCEPT !.current = latest,
              !.pc = IF latest = "same" THEN "send" ELSE "done"]

Send ==
    /\ a.pc = "send"
    /\ \E budget \in BOOLEAN :
       \E sync \in BOOLEAN :
        LET dispatch == budget /\ sync
        IN a' = [a EXCEPT !.funded = budget, !.durable = sync, !.sent = dispatch,
                 !.pc = IF dispatch THEN "response" ELSE "done"]

Response ==
    /\ a.pc = "response"
    /\ \E missed \in BOOLEAN :
        a' = [a EXCEPT !.lost = missed, !.pending = missed, !.public = FALSE, !.pc = "done"]

Next == Select \/ Restore \/ Open \/ Send \/ Response \/ (a.pc = "done" /\ UNCHANGED a)
Spec == Init /\ [][Next]_a /\ WF_a(Next)
ReadOnly == a.route = "review" => ~a.looked /\ ~a.sent /\ ~a.restored
Auth == (a.looked \/ a.shown) => a.permitted
Continuity == a.restored => a.looked /\ a.recorded /\ a.resolved
Owner == a.restored => a.identity = "same" \/ (a.route = "chatgpt" /\ a.identity = "renewed")
Current == a.sent => a.restored /\ a.current = "same"
Reserve == a.sent => a.funded /\ a.durable
Uncertain == a.lost => a.pending
Private == ~a.public
Terminates == <>(a.pc = "done")
=============================================================================
