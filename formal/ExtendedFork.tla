-------------------------- MODULE ExtendedFork ------------------------------
EXTENDS Naturals
\* A private fork may add examples when both original observations exist.
\* The provider gets a new task only after the original rows are reproduced.
\* The final delivery may differ from the seed. Keep the seed observation
\* through the edit so recovery can check the two distinct identities.
VARIABLE f

Init ==
  f = [pc |-> "select", fork |-> FALSE, kept |-> FALSE, exact |-> FALSE,
       fresh |-> FALSE, baseline |-> FALSE, seed |-> FALSE, funded |-> FALSE,
       sent |-> FALSE, saved |-> FALSE, changed |-> FALSE, checked |-> FALSE,
       recorded |-> FALSE, current |-> FALSE, pass |-> FALSE, published |-> FALSE,
       original |-> 1]

Select ==
  /\ f.pc = "select"
  /\ \E choice \in {"fork","resume","rejected","otherProfile","missingGrade","weak"} :
     LET explicit == choice # "resume"
         kept == choice # "weak"
         exact == choice \in {"fork","resume","weak"}
     IN f' = [f EXCEPT !.fork = explicit, !.kept = kept, !.exact = exact,
                      !.pc = IF explicit /\ kept /\ exact THEN "base" ELSE "done"]

Base ==
  /\ f.pc = "base"
  /\ \E outcome \in {"same","changed","absent"} :
     LET reproduced == outcome = "same"
     IN f' = [f EXCEPT !.baseline = reproduced, !.pc = IF reproduced THEN "seed" ELSE "done"]

Seed ==
  /\ f.pc = "seed"
  /\ \E outcome \in {"same","changed","absent"} :
     LET matches == outcome = "same"
     IN f' = [f EXCEPT !.seed = matches, !.pc = IF matches THEN "reserve" ELSE "done"]

Reserve ==
  /\ f.pc = "reserve"
  /\ \E grant \in BOOLEAN :
     \E budget \in BOOLEAN :
       f' = [f EXCEPT !.fresh = grant, !.funded = budget,
                       !.pc = IF grant /\ budget THEN "decide" ELSE "done"]

Decide ==
  /\ f.pc = "decide"
  /\ \E change \in BOOLEAN :
     f' = [f EXCEPT !.sent = TRUE, !.saved = change, !.changed = change, !.pc = "check"]

Check ==
  /\ f.pc = "check"
  /\ \E result \in {"ok","failed","oldRevision","missing"} :
     LET specific == result \in {"ok","failed"}
         complete == result \in {"ok","oldRevision"}
     IN f' = [f EXCEPT !.checked = specific, !.pass = complete,
                      !.pc = IF specific /\ complete THEN "store" ELSE "done"]

Store ==
  /\ f.pc = "store"
  /\ \E sync \in BOOLEAN :
     \E now \in BOOLEAN :
       f' = [f EXCEPT !.recorded = sync, !.current = now,
                       !.published = sync /\ now, !.pc = "done"]

Next == Select \/ Base \/ Seed \/ Reserve \/ Decide \/ Check \/ Store
        \/ (f.pc = "done" /\ UNCHANGED f)
Spec == Init /\ [][Next]_f /\ WF_f(Next)
Selected == f.pc = "base" => f.fork /\ f.kept /\ f.exact
Reproduced == f.sent => f.baseline /\ f.seed
Authorized == f.sent => f.fresh /\ f.funded
Recovery == f.changed => f.saved
Specific == f.published => f.checked /\ f.pass
Private == f.original = 1
Durable == f.published => f.recorded /\ f.current
Terminates == <>(f.pc = "done")
=============================================================================
