--------------------------- MODULE Regrade -----------------------------------
EXTENDS Naturals
\* An independent assessment reads one completed task. A saved patch stays
\* private. Expanded contracts can append examples while keeping the original
\* checks, order and expectations intact. No provider authorization transfers.
VARIABLE r

Init ==
  r = [pc |-> "read", eligible |-> FALSE, exact |-> FALSE, kept |-> FALSE,
       dispatched |-> FALSE, provider |-> FALSE, base |-> FALSE,
       oldSeen |-> FALSE, newSeen |-> FALSE, full |-> FALSE,
       late |-> FALSE, durable |-> FALSE, ok |-> FALSE, parent |-> 1]

Read ==
  /\ r.pc = "read"
  /\ \E state \in {"complete","stale","pending","blocked","torn"} :
     LET allowed == state = "complete"
     IN r' = [r EXCEPT !.eligible = allowed,
                       !.pc = IF allowed THEN "select" ELSE "done"]

Select ==
  /\ r.pc = "select"
  /\ \E chosen \in {"first","last","short","alias","changed","otherRoot"} :
     LET same == chosen \in {"first","last"}
     IN r' = [r EXCEPT !.exact = same, !.pc = IF same THEN "contract" ELSE "done"]

Contract ==
  /\ r.pc = "contract"
  /\ \E edit \in {"same","append","weaken","reorder","rename","replace"} :
     LET kept == edit \in {"same","append"}
     IN r' = [r EXCEPT !.kept = kept,
                       !.pc = IF kept THEN "dispatch" ELSE "done"]

Dispatch ==
  /\ r.pc = "dispatch"
  /\ r' = [r EXCEPT !.dispatched = TRUE, !.pc = "base"]

Base ==
  /\ r.pc = "base"
  /\ \E fresh \in BOOLEAN :
     r' = [r EXCEPT !.base = fresh, !.pc = IF fresh THEN "candidate" ELSE "finish"]

Candidate ==
  /\ r.pc = "candidate"
  /\ \E observation \in {"same","different","missing"} :
     \E result \in {"pass","fail","missing"} :
       LET prior == observation = "same"
           current == result # "missing"
           complete == result = "pass"
       IN r' = [r EXCEPT !.oldSeen = prior, !.newSeen = current,
                  !.full = complete,
                  !.pc = IF prior /\ current /\ complete THEN "seal" ELSE "finish"]

Seal ==
  /\ r.pc = "seal"
  /\ \E revoked \in BOOLEAN :
     \E synchronized \in BOOLEAN :
       r' = [r EXCEPT !.late = revoked, !.durable = synchronized,
                      !.ok = ~revoked /\ synchronized, !.pc = "finish"]

Finish ==
  /\ r.pc = "finish"
  /\ r' = [r EXCEPT !.pc = "done"]

Next == Read \/ Select \/ Contract \/ Dispatch \/ Base \/ Candidate \/ Seal \/ Finish
        \/ (r.pc = "done" /\ UNCHANGED r)
Spec == Init /\ [][Next]_r /\ WF_r(Next)
Eligible == r.dispatched => r.eligible
Identity == r.dispatched => r.exact
Superset == r.dispatched => r.kept
Independent == ~r.provider
Isolated == r.parent = 1
Fresh == r.pc = "candidate" => r.base
Agreement == r.ok => (r.base /\ r.oldSeen)
Sufficient == r.ok => (r.newSeen /\ r.full)
Durable == r.ok => (r.durable /\ ~r.late)
Terminates == <>(r.pc = "done")
=============================================================================
