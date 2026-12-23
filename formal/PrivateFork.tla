------------------------- MODULE PrivateFork ----------------------------
EXTENDS Naturals

\* A second task can import only inert candidate bytes from the first.
\* Model one confirmed failure, or a draft with newly supplied checks.
\* Original is immutable. A fresh scope, budget and checker are mandatory.
VARIABLE f
ParentKinds == {"failed", "draft", "pending", "closed", "rejected"}
Mismatch == {"none", "scope", "provider", "checks", "expired"}
Observation == {"pass", "fail", "missing"}

Initial(kind, change, budget) ==
    [pc |-> "open", kind |-> kind, change |-> change, budget |-> budget,
     active |-> TRUE, stoppedAt |-> 0, dispatched |-> 0,
     base |-> FALSE, used |-> 0, revision |-> 0,
     handle |-> "none", badEdit |-> FALSE, observation |-> "none",
     checked |-> 0, inherited |-> FALSE, result |-> "none"]

Init == \E k \in ParentKinds, m \in Mismatch, b \in 1..2 : f = Initial(k,m,b)
Authorized(a) == a.kind \in {"draft", "failed"} /\ a.change = "none"
CanImport(a) == a.base /\ a.used < a.budget
CanEdit(a) == a.handle = "fresh" /\ a.used < a.budget
Conflicting(a) == a.kind = "failed" /\ a.revision = 1

Open ==
    /\ f.pc = "open"
    /\ IF Authorized(f)
       THEN f' = [f EXCEPT !.pc = "base"]
       ELSE f' = [f EXCEPT !.pc = "done",
                  !.result = IF f.kind = "pending" THEN "unresolved" ELSE "blocked"]

Baseline ==
    /\ f.pc = "base"
    /\ \E b \in BOOLEAN :
         f' = [f EXCEPT !.pc = "restore", !.base = b, !.dispatched = @ + 1]

Restore ==
    /\ f.pc = "restore"
    /\ IF CanImport(f)
       THEN f' = [f EXCEPT !.pc = "check", !.revision = 1, !.used = @ + 1,
                  !.handle = "none", !.inherited = FALSE]
       ELSE f' = [f EXCEPT !.pc = "done", !.result = "partial"]

Check ==
    /\ f.pc = "check"
    /\ \E o \in Observation :
        f' = [f EXCEPT !.observation = o, !.checked = f.revision, !.dispatched = @ + 1,
                 !.pc = IF o = "pass" THEN "prepare"
                        ELSE IF o = "fail" /\ f.revision = 1 THEN "inspect" ELSE "done",
                 !.result = IF o = "missing" THEN "partial" ELSE IF o = "fail" THEN "failed" ELSE "none"]

Inspect ==
    /\ f.pc = "inspect"
    /\ IF f.used < f.budget
       THEN \E h \in {"fresh", "old"} :
              f' = [f EXCEPT !.pc = "edit", !.handle = h, !.dispatched = @ + 1]
       ELSE f' = [f EXCEPT !.pc = "done"]

Edit ==
    /\ f.pc = "edit"
    /\ IF CanEdit(f)
       THEN f' = [f EXCEPT !.pc = "check", !.revision = 2, !.used = @ + 1,
                   !.badEdit = f.handle # "fresh", !.handle = "none",
                   !.observation = "none", !.checked = 0, !.result = "none"]
       ELSE f' = [f EXCEPT !.pc = "done"]

Prepare ==
    /\ f.pc = "prepare"
    /\ f' = [f EXCEPT !.pc = "delivery",
               !.result = IF Conflicting(f) THEN "blocked" ELSE "verified"]
Deliver ==
    /\ f.pc = "delivery"
    /\ f' = [f EXCEPT !.pc = "done",
               !.result = IF f.active THEN f.result ELSE "blocked"]

Revoke ==
    /\ f.active /\ f.pc # "done"
    /\ f' = [f EXCEPT !.active = FALSE, !.stoppedAt = f.dispatched + f.used]
Stop ==
    /\ ~f.active /\ f.pc \notin {"delivery", "done"}
    /\ f' = [f EXCEPT !.pc = "done",
              !.result = IF f.kind = "pending" THEN "unresolved" ELSE "blocked"]

Next ==
    \/ f.active /\ (Open \/ Baseline \/ Restore \/ Check \/ Inspect \/ Edit \/ Prepare)
    \/ Revoke \/ Stop \/ Deliver
    \/ f.pc = "done" /\ UNCHANGED f
Spec == Init /\ [][Next]_f /\ WF_f(Next)

Selected == (f.dispatched > 0 \/ f.used > 0) =>
            (f.kind \in {"draft", "failed"} /\ f.change = "none")
PendingBlocks == (f.kind = "pending" /\ f.pc = "done") => f.result = "unresolved"
NewBasis == f.revision # 0 => (f.base /\ ~f.inherited)
Charged == f.used = f.revision /\ f.used <= f.budget
FreshEdit == ~f.badEdit
Stopped == ~f.active => f.dispatched + f.used = f.stoppedAt
FreshResult == (f.pc = "done" /\ f.result = "verified") =>
    (f.active /\ f.base /\ f.observation = "pass" /\ f.revision = f.checked /\ f.checked > 0)
NoRetryToGreen == (f.kind = "failed" /\ f.result = "verified") => f.revision = 2
Terminates == <>(f.pc = "done")
========================================================================
