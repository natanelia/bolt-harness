-------------------------- MODULE TaskPreview --------------------------
EXTENDS Naturals, Sequences
\* One submitted goal and two distinct trusted inputs. The first allows
\* only a bounded local preview. The second approves the displayed task.
\* One source file, one protected test, one omitted entry. An identifier
\* stands for the entire object, never a short label from the terminal.
VARIABLE q

Ticket(mode,plan,d) ==
    [task |-> IF d = "task" THEN "new" ELSE "original",
     intent |-> IF d = "mode" THEN "other" ELSE mode,
     project |-> IF d = "root" THEN "other" ELSE "root",
     files |-> <<IF d = "name" THEN "other.py" ELSE "price.py",
                 IF d = "identity" THEN 2 ELSE 1,
                 IF d = "bytes" THEN "changed" ELSE "original",
                 IF d = "permissions" THEN "other" ELSE IF mode = "ask" THEN "read" ELSE "edit">>,
     omitted |-> IF d = "inventory" THEN 2 ELSE 1,
     test |-> IF d = "test" THEN "other" ELSE IF plan = "selected" THEN "test_price.py" ELSE "none",
     account |-> IF d = "route" THEN "other" ELSE "chosen",
     policy |-> IF d = "policy" THEN 2 ELSE 1]

Init ==
    q = [pc |-> "choose", mode |-> "none", opened |-> FALSE, plan |-> "none",
         preview |-> <<>>, key |-> "none", grant |-> FALSE, drift |-> "none",
         started |-> FALSE, read |-> "none", inspected |-> FALSE, before |-> "none",
         op |-> "none", edited |-> FALSE, answer |-> FALSE, after |-> "none",
         gate |-> "none", shown |-> FALSE, verified |-> FALSE, review |-> "none",
         accepted |-> FALSE, exported |-> FALSE, hostWrite |-> FALSE]

\* A fresh y permits a preview. Input already specifies ordinary chat
\* or an explicit shortcut. No selection of the outcome is needed.
Choose ==
    /\ q.pc = "choose"
    /\ \E key \in {"chat","ask","fix","1","2","buffered","model","cancel"} :
       LET open == key \in {"chat","ask","fix"}
       IN q' = [q EXCEPT !.mode = key, !.opened = open,
                !.pc = IF open THEN "capture" ELSE "done"]

Capture ==
    /\ q.pc = "capture"
    /\ \E plan \in {"none","selected","oversize","stale","revoked"} :
       /\ IF plan = "selected" THEN q.mode # "ask" ELSE TRUE
       /\ LET fits == plan \in {"none","selected"}
          IN q' = [q EXCEPT !.plan = plan,
                   !.preview = IF fits THEN <<Ticket(q.mode,plan,"same")>> ELSE <<>>,
                   !.pc = IF fits THEN "approve" ELSE "done"]

\* The goal, stale input, a model reply or an undelivered notice cannot
\* answer the fresh prompt. The scope becomes immutable at this point.
Approve ==
    /\ q.pc = "approve"
    /\ \E key \in {"fresh","buffered","pasted","model","cancel","unflushed","changed","policy"} :
       LET grant == key = "fresh"
       IN q' = [q EXCEPT !.key = key, !.grant = grant,
                !.pc = IF grant THEN "dispatch" ELSE "done"]

Dispatch ==
    /\ q.pc = "dispatch"
    /\ \E d \in {"same","task","mode","root","name","identity","bytes","permissions",
                  "inventory","test","route","policy","cancel","budget"} :
       LET same == q.preview = <<Ticket(q.mode,q.plan,d)>>
           start == q.grant /\ same /\ d # "cancel" /\ d # "budget"
       IN q' = [q EXCEPT !.drift = d, !.started = start, !.grant = FALSE,
                !.pc = IF start THEN "inspect" ELSE "done"]

Inspect ==
    /\ q.pc = "inspect"
    /\ \E read \in {"inside","outside","cancel","revoked"} :
       LET allow == read = "inside"
           step == IF q.plan = "selected" /\ q.mode = "fix" THEN "before" ELSE "act"
       IN q' = [q EXCEPT !.read = read, !.inspected = allow,
                !.pc = IF allow THEN step ELSE "done"]

Baseline ==
    /\ q.pc = "before"
    /\ \E result \in {"assertion","startup","missing","pass"} :
       LET next == IF q.op = "patch" THEN "after" ELSE "act"
           step == IF result = "assertion" THEN next ELSE "done"
       IN q' = [q EXCEPT !.before = result, !.edited = (step = "after"), !.pc = step]

\* A model can propose an answer or a private patch. An edit to the
\* protected test, an arbitrary command and a host write are all refused.
Act ==
    /\ q.pc = "act"
    /\ \E op \in {"answer","patch","editTest","run","write","cancel"} :
       LET reply == q.mode \in {"chat","ask"} /\ op = "answer"
           patch == q.mode \in {"chat","fix"} /\ op = "patch"
           check == patch /\ q.plan = "selected"
           defer == check /\ q.mode = "chat"
           step == IF defer THEN "before" ELSE IF check THEN "after" ELSE IF patch \/ reply THEN "show" ELSE "done"
       IN q' = [q EXCEPT !.op = op, !.edited = patch /\ ~defer, !.answer = reply,
                !.hostWrite = FALSE, !.pc = step]

\* Only "full" represents a complete independent pass on the exact patch.
Candidate ==
    /\ q.pc = "after"
    /\ \E result \in {"full","failed","missing","otherRevision","newSkip","modelClaim"} :
       q' = [q EXCEPT !.after = result, !.pc = "show"]

Show ==
    /\ q.pc = "show"
    /\ \E gate \in {"current","changed","revoked","cancel","unresolved"} :
       LET show == gate = "current"
           good == q.before = "assertion" /\ q.after = "full"
       IN q' = [q EXCEPT !.gate = gate, !.shown = show, !.verified = show /\ good,
                !.pc = IF show /\ q.edited THEN "review" ELSE "done"]

\* Looking at the diff records no judgment. Even deliberate acceptance
\* records only local feedback. Authority to export is a separate action.
Review ==
    /\ q.pc = "review"
    /\ \E decision \in {"none","human","model","buffered"} :
       LET accept == decision = "human"
       IN q' = [q EXCEPT !.review = decision, !.accepted = accept,
                !.exported = FALSE, !.pc = "done"]

Next == Choose \/ Capture \/ Approve \/ Dispatch \/ Inspect \/ Baseline
        \/ Act \/ Candidate \/ Show \/ Review \/ (q.pc = "done" /\ UNCHANGED q)
Spec == Init /\ [][Next]_q /\ WF_q(Next)

LocalOnly == q.opened => q.mode \in {"chat","ask","fix"}
Bounded == q.preview # <<>> => q.opened /\ q.plan \in {"none","selected"}
Fresh == (q.grant \/ q.started) => q.key = "fresh" /\ q.preview # <<>>
Consumed == q.grant => q.pc = "dispatch"
Bound == q.started => q.drift = "same" /\ q.preview = <<Ticket(q.mode,q.plan,"same")>>
InScope == q.inspected => q.started /\ q.read = "inside"
Frozen == (q.before # "none" \/ q.pc = "after" \/ q.after # "none") =>
           q.mode \in {"chat","fix"} /\ q.plan = "selected" /\ q.inspected
Requested == (q.pc = "after" \/ q.after # "none") => q.edited
Complete == (q.edited /\ q.plan = "selected" /\ q.pc # "after") => q.after # "none"
Deferred == (q.mode = "chat" /\ q.before # "none") => q.op = "patch"
Meaningful == (q.plan = "selected" /\ q.edited) => q.before = "assertion"
Private == q.edited => q.inspected /\ q.mode \in {"chat","fix"} /\ q.op = "patch"
ReadOnly == q.answer => q.inspected /\ q.mode \in {"chat","ask"} /\ q.op = "answer"
                         /\ ~q.edited /\ q.before = "none"
Current == q.shown => q.gate = "current" /\ (q.edited \/ q.answer)
Visible == q.gate = "current" => q.shown
Independent == q.verified = (q.shown /\ q.edited /\ q.plan = "selected" /\
                              q.before = "assertion" /\ q.after = "full")
Human == q.accepted => q.shown /\ q.edited /\ q.review = "human"
Unpublished == ~q.hostWrite /\ ~q.exported
Terminates == <>(q.pc = "done")
============================================================================
