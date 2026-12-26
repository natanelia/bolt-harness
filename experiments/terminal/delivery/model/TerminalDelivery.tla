------------------------- MODULE TerminalDelivery -------------------------
EXTENDS Naturals
\* One task, one durable receipt and one attached JSON subscriber.
\* The task verdict already accounts for every pre-commit reason.
VARIABLE d
Results == {"unresolved","cancelled","failed","blocked","exhausted",
            "provider","partial","stale","verified","answered"}
Routes == {"read","closed","stalled","detached","late"}

\* The priority is not the numeric ordering of the process exit codes.
Rank(s) ==
    CASE s = "unresolved" -> 0
      [] s = "cancelled"  -> 1
      [] s = "failed"     -> 2
      [] s = "blocked"    -> 3
      [] s = "exhausted"  -> 4
      [] s = "provider"   -> 5
      [] s \in {"partial","stale"} -> 6
      [] OTHER -> 7
Code(s) ==
    CASE s = "unresolved" -> 6
      [] s = "cancelled"  -> 130
      [] s = "failed"     -> 1
      [] s = "blocked"    -> 2
      [] s = "exhausted"  -> 3
      [] s = "provider"   -> 4
      [] s \in {"partial","stale"} -> 5
      [] OTHER -> 0

Init ==
    \E status \in Results :
        d = [pc |-> "commit", task |-> status, saved |-> "none",
             route |-> "none", ack |-> FALSE, frames |-> 0,
             client |-> "pending", exited |-> FALSE, code |-> 0]

Commit ==
    /\ d.pc = "commit"
    /\ d' = [d EXCEPT !.pc = "write", !.saved = d.task]

\* A complete frame can outlive the controller's wait. Conversely a
\* successful flush need not mean the subscriber ever parsed a frame.
Write ==
    /\ d.pc = "write"
    /\ \E path \in Routes :
        LET full == path \in {"read","detached","late"}
            ack == path \in {"read","detached"}
        IN d' = [d EXCEPT !.pc = "report", !.route = path, !.ack = ack,
                          !.frames = IF full THEN 1 ELSE 0]

\* The consumer and the process may finish in either order. No
\* subscriber may infer a task verdict from the process code alone.
Observe ==
    /\ d.pc = "report" /\ d.client = "pending"
    /\ LET seen == d.frames = 1 /\ d.route # "detached"
       IN d' = [d EXCEPT !.client = IF seen THEN d.saved ELSE "unknown"]
Exit ==
    /\ d.pc = "report" /\ ~d.exited
    /\ LET keep == d.ack \/ Rank(d.saved) <= Rank("partial")
           result == IF keep THEN d.saved ELSE "partial"
       IN d' = [d EXCEPT !.exited = TRUE, !.code = Code(result)]

Done == d.exited /\ d.client # "pending"
Next == Commit \/ Write \/ Observe \/ Exit \/ (Done /\ UNCHANGED d)
Spec == Init /\ [][Next]_d /\ WF_d(Next)

Durable == d.pc # "commit" => d.saved = d.task
Single == d.frames = (IF d.route \in {"read","detached","late"} THEN 1 ELSE 0)
Barrier == d.ack = (d.route \in {"read","detached"})
Client == d.client # "pending" =>
    d.client = (IF d.route \in {"read","late"} THEN d.task ELSE "unknown")

\* Independent oracle on the original task and outcome of the write.
\* Only a successful task can be demoted to exit 5 by a failed flush.
Expected ==
    CASE d.task = "unresolved" -> 6
      [] d.task = "cancelled"  -> 130
      [] d.task = "failed"     -> 1
      [] d.task = "blocked"    -> 2
      [] d.task = "exhausted"  -> 3
      [] d.task = "provider"   -> 4
      [] d.task \in {"partial","stale"} -> 5
      [] d.route \in {"read","detached"} -> 0
      [] OTHER -> 5
Priority == d.exited => d.code = Expected
Terminates == <>(Done)
============================================================================
