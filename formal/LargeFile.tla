----------------------------- MODULE LargeFile -----------------------------
EXTENDS Naturals
\* One live standalone file. A pin identifies the same complete file in
\* its own format. "restored" means a different second file whose old-format
\* ID matches the request. A prior page is an internal, current-format handle.
VARIABLE f

Init ==
    f = [pc |-> "start", origin |-> "none", pin |-> "none", first |-> "none",
         legacy |-> FALSE, second |-> "none", oldMatch |-> FALSE,
         format |-> "none", gate |-> "none", shown |-> FALSE]

Start ==
    /\ f.pc = "start"
    /\ \E origin \in {"cli","page"}, pin \in {"none","new","old","other"} :
       /\ origin = "cli" \/ pin # "none"
       /\ f' = [f EXCEPT !.pc = "observe", !.origin = origin, !.pin = pin]

Observe ==
    /\ f.pc = "observe"
    /\ \E result \in {"safe","sensitive","unavailable"} :
       LET exact == f.pin \in {"none","new"}
           accept == result = "safe"
           allow == f.origin = "cli" /\ ~exact
           step == IF ~accept THEN "done"
                   ELSE IF f.origin = "page" THEN IF exact THEN "authorize" ELSE "done"
                   ELSE "recheck"
       IN f' = [f EXCEPT !.pc = step, !.first = result, !.legacy = accept /\ allow,
                !.format = IF step = "authorize" THEN "new" ELSE "none"]

Recheck ==
    /\ f.pc = "recheck"
    /\ \E result \in {"same","changed","restored","missing"} :
       LET old == f.legacy /\ (result = "restored" \/ (result = "same" /\ f.pin = "old"))
           pair == result = "same"
           matched == ~f.legacy \/ old
           valid == pair /\ matched
           choice == IF f.legacy THEN "old" ELSE "new"
       IN f' = [f EXCEPT !.pc = IF valid THEN "authorize" ELSE "done",
                !.second = result, !.oldMatch = old,
                !.format = IF valid THEN choice ELSE "none"]

Authorize ==
    /\ f.pc = "authorize"
    /\ \E permission \in {"current","revoked","deadline","cancelled"} :
       f' = [f EXCEPT !.pc = "done", !.gate = permission, !.shown = permission = "current"]

Next == Start \/ Observe \/ Recheck \/ Authorize \/ (f.pc = "done" /\ UNCHANGED f)
Spec == Init /\ [][Next]_f /\ WF_f(Next)

Screened == f.format # "none" => f.first = "safe"
Separate == f.legacy => f.origin = "cli" /\ f.pin \in {"old","other"}
Current == (f.format # "none" /\ f.origin = "cli") => f.second = "same"
Exact == f.format # "none" => f.pin = "none" \/ f.pin = f.format
NoDowngrade == f.format = "old" => f.legacy /\ f.oldMatch
Cursor == (f.format # "none" /\ f.origin = "page") => f.pin = "new" /\ f.second = "none"
Authorized == f.shown => f.gate = "current" /\ f.format # "none"
Delivered == f.gate = "current" => f.shown
Terminates == <>(f.pc = "done")
============================================================================
