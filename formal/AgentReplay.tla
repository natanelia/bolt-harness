------------------------- MODULE AgentReplay ---------------------------
EXTENDS BoltAgent, Sequences, Recorded

\* The projection expands public decisions into abstract steps. Journal
\* durability, process isolation and provider use cannot be proved by a UI log.
VARIABLES run, pos
vars == <<run, pos, s>>
r == RecordedRuns[run]
More == pos <= Len(r.steps)
Event == IF More THEN r.steps[pos] ELSE "end"

ReadInit ==
    /\ run \in 1..Len(RecordedRuns)
    /\ pos = 1
    /\ s = Initial(RecordedRuns[run].mode)

EventEnabled ==
    CASE Event = "baseline" -> s.pc = "base"
      [] Event = "reserve" -> s.pc = "ready" /\ CanRequest(s)
      [] Event = "dispatch" -> s.pc = "intent" /\ ReadyToSend(s)
      [] Event = "receive" -> s.pc = "waiting"
      [] Event \in {"inspect", "finish"} -> s.pc = "action"
      [] Event = "edit" -> s.pc = "action" /\ CanEdit(s, "writable")
      [] Event \in {"good", "bad", "refreshed"} -> s.pc = "check"
      [] Event = "prepare" -> s.pc = "prepare"
      [] Event = "deliver" -> s.pc = "delivery"
      [] OTHER -> FALSE

Advance ==
    CASE Event = "baseline" -> Base /\ s'.base
      [] Event = "reserve" -> Reserve
      [] Event = "dispatch" -> Dispatch
      [] Event = "receive" -> Receive /\ ~s'.pending
      [] Event = "inspect" -> Act /\ s'.pc = "ready" /\ Fresh(s') /\ s'.misses = 0
      [] Event = "finish" -> Act /\ s'.pc = "prepare"
      [] Event = "edit" -> Act /\ s'.pc = "check"
      [] Event = "good" -> Check /\ s'.obs = "good"
      [] Event = "bad" -> Check /\ s'.obs = "bad" /\ ~Fresh(s')
      [] Event = "refreshed" -> Check /\ s'.obs = "bad" /\ Fresh(s')
      [] Event = "prepare" -> Prepare
      [] Event = "deliver" -> Deliver
      [] OTHER -> FALSE

Read == EventEnabled /\ Advance /\ pos' = pos + 1 /\ UNCHANGED run
ReadNext == Read \/ (~EventEnabled /\ UNCHANGED vars)
ReplaySpec == ReadInit /\ [][ReadNext]_vars /\ WF_vars(Read)
ValidStep == More => EventEnabled
MatchesRun == ~More => (s.pc = "done" /\ s.result = r.verdict /\
                         s.sends = r.decisions /\ s.rev = r.edits)
ReachesEnd == <>~More
=========================================================================
