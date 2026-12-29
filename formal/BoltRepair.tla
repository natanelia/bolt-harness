---------------------------- MODULE BoltRepair ----------------------------
EXTENDS Naturals, FiniteSets

\* One request, one immutable working view, at most one private change.
\* The environment can intervene between any two operations. A fault is
\* monotone within this run. Reacquiring authority requires a new run.
VARIABLE state

Routes == {"recipe", "agent", "external"}
Requests == Routes \cup {"editedTests", "changedDiff", "noIsolation"}
Stops == {"stale", "exhausted", "cancelled", "revoked"}
Changes == {"correct", "clearAll", "bothRemoved"}
Observations == {"complete", "missing", "oldRevision", "changedInventory",
                 "mutatedInput", "truncated"}
Terminals == {"done", "exported"}
Phases == {"ready", "baseline", "edit", "sealed", "candidate", "decide",
           "saved", "review"} \cup Terminals
Verdicts == {"open", "verified", "cancelled", "stale", "unresolved",
             "failed", "blocked", "exhausted", "partial"}

Initial(r) ==
    [pc |-> "ready", route |-> r, stops |-> {}, stopMark |-> 0,
     base |-> "none", change |-> "none", observation |-> "none",
     guests |-> 0, calls |-> 0, pending |-> FALSE, durable |-> FALSE,
     verdict |-> "open", freshAtDelivery |-> FALSE]

Work(s) == 4 * s.guests + 2 * s.calls + (IF s.change = "none" THEN 0 ELSE 1)
Ended(s) == s.pc \in Terminals
Admitted(s) == s.route \in Routes
CanWork(s) == s.stops = {}
CanExport(s) == s.stops = {} /\ s.verdict = "verified"
BoundResult(s) == s.observation = "complete"
PreservesLinks(s) == s.change = "correct"
\* clearAll fails the survivor witness. bothRemoved passes the report but
\* contradicts a regression with a self-link at a removed node.
Contradicted(s) ==
    \/ (BoundResult(s) /\ ~PreservesLinks(s))
    \/ s.observation = "mutatedInput"

Decision(s) ==
    CASE s.pending -> "unresolved"
      [] ~s.pending ->
         IF "cancelled" \in s.stops THEN "cancelled"
         ELSE IF Contradicted(s) THEN "failed"
         ELSE IF s.route \in {"editedTests", "noIsolation"} \/ "revoked" \in s.stops
              THEN "blocked"
         ELSE IF "exhausted" \in s.stops THEN "exhausted"
         ELSE IF "stale" \in s.stops \/ s.route = "changedDiff" THEN "stale"
         ELSE IF s.base # "reproduced" \/ ~BoundResult(s)
              THEN (IF s.observation = "oldRevision" THEN "stale" ELSE "partial")
         ELSE "verified"

AtDelivery(s) == Decision(s)

\* These sets provide the enabled events, also used for replay of
\* concrete CLI observations in the trace-conformance check.
Controller(s) ==
    CASE s.pc = "ready" ->
            IF Admitted(s) /\ CanWork(s) THEN {"dispatchBase"} ELSE {"stop"}
      [] s.pc = "baseline" ->
            {"reproduced", "wrongFailure", "noBaseline", "lostAck"}
      [] s.pc = "edit" ->
            IF ~CanWork(s) THEN {"stop"}
            ELSE IF s.route = "external" THEN Changes ELSE {"correct"}
      [] s.pc = "sealed" ->
            IF CanWork(s) THEN {"dispatchCandidate"} ELSE {"stop"}
      [] s.pc = "candidate" -> Observations \cup {"lostAck"}
      [] s.pc = "decide" -> {"sync", "syncFailed"}
      [] s.pc = "saved" -> {"deliver", "tornTail"}
      [] s.pc = "review" ->
            IF CanExport(s) THEN {"leave", "export"} ELSE {"leave"}
      [] OTHER -> {}

EnabledEvents(s) ==
    IF Ended(s) THEN {} ELSE Controller(s) \cup (Stops \ s.stops)

Step(s, e) ==
    CASE e \in Stops ->
         [s EXCEPT !.stops = @ \cup {e},
                   !.stopMark = IF s.stops = {} THEN Work(s) ELSE @]
      [] e \in {"dispatchBase", "dispatchCandidate"} ->
         [s EXCEPT !.pc = IF e = "dispatchBase" THEN "baseline" ELSE "candidate",
                   !.guests = @ + 1, !.pending = TRUE]
      [] e \in {"reproduced", "wrongFailure", "noBaseline"} ->
         [s EXCEPT !.pc = IF e = "reproduced" THEN "edit" ELSE "decide",
                   !.base = e, !.pending = FALSE]
      [] e \in Changes ->
         [s EXCEPT !.pc = "sealed", !.change = e,
                   !.calls = IF s.route = "agent" THEN @ + 1 ELSE @]
      [] e \in Observations ->
         [s EXCEPT !.pc = "decide", !.observation = e, !.pending = FALSE]
      [] e \in {"lostAck", "stop"} -> [s EXCEPT !.pc = "decide"]
      [] e = "sync" ->
         [s EXCEPT !.pc = "saved", !.durable = TRUE, !.verdict = Decision(s)]
      [] e \in {"syncFailed", "tornTail"} ->
         [s EXCEPT !.pc = "done", !.durable = FALSE, !.verdict = "unresolved"]
      [] e = "deliver" ->
         [s EXCEPT !.pc = IF AtDelivery(s) = "verified" THEN "review" ELSE "done",
                   !.verdict = AtDelivery(s), !.freshAtDelivery = (s.stops = {})]
      [] e = "export" -> [s EXCEPT !.pc = "exported"]
      [] e = "leave" -> [s EXCEPT !.pc = "done"]

Init == \E r \in Requests : state = Initial(r)
Advance == \E e \in EnabledEvents(state) : state' = Step(state, e)
Next == Advance \/ (Ended(state) /\ UNCHANGED state)
Spec == Init /\ [][Next]_state /\ WF_state(Advance)
Terminates == <>Ended(state)

TypeOK ==
    /\ state.pc \in Phases
    /\ state.route \in Requests
    /\ state.stops \subseteq Stops
    /\ state.stopMark \in 0..11
    /\ state.guests \in 0..2
    /\ state.calls \in 0..1
    /\ state.base \in {"none", "reproduced", "wrongFailure", "noBaseline"}
    /\ state.change \in Changes \cup {"none"}
    /\ state.observation \in Observations \cup {"none"}
    /\ state.pending \in BOOLEAN
    /\ state.durable \in BOOLEAN
    /\ state.freshAtDelivery \in BOOLEAN
    /\ state.verdict \in Verdicts

Authorized ==
    /\ (state.guests > 0 => state.route \in Routes)
    /\ (state.calls > 0 => state.route = "agent" /\ state.base = "reproduced")
    /\ (state.guests = 2 => state.base = "reproduced" /\ state.change \in Changes)
    /\ (state.change # "none" => state.base = "reproduced")
NoPostStopWork == state.stops # {} => Work(state) = state.stopMark
NoFalseGreen ==
    state.verdict = "verified" =>
        /\ state.durable
        /\ ~state.pending
        /\ state.base = "reproduced"
        /\ state.guests = 2
        /\ state.change = "correct"
        /\ state.observation = "complete"
        /\ state.calls = (IF state.route = "agent" THEN 1 ELSE 0)
FreshDelivery ==
    (state.verdict = "verified" /\ state.pc # "saved") => state.freshAtDelivery
FreshExport ==
    state.pc = "exported" => (state.verdict = "verified" /\ state.stops = {})
UnknownBlocks ==
    (state.pending /\ state.pc \in {"saved", "review", "done", "exported"})
         => state.verdict = "unresolved"
OldRevisionIsStale ==
    (state.pc \in {"saved","done"} /\ state.durable /\ state.stops = {}
     /\ state.observation = "oldRevision") => state.verdict = "stale"
RequiredFailure ==
    (state.pc = "done" /\ state.durable /\ "cancelled" \notin state.stops
     /\ state.observation = "complete" /\ state.change \in {"clearAll","bothRemoved"})
      => state.verdict = "failed"

=============================================================================
