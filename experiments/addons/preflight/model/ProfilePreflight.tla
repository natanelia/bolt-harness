------------------------ MODULE ProfilePreflight ------------------------
EXTENDS Naturals
\* At most one optional profile check and one independently selected task.
\* Each discovery uses initialize, initialized and tools/list in order.
VARIABLE m
Gates == {"current","project","policy","profile","cancel"}
Inventories == {"match","drift","unlisted","mutating","incomplete"}

Init ==
    m = [pc |-> "probe", probe |-> "none", pFrames |-> 0, pList |-> "none",
         pGate |-> "none", matched |-> FALSE, output |-> "none",
         request |-> "none", socket |-> FALSE, stoppedBy |-> "none",
         journal |-> "none", pending |-> FALSE, tFrames |-> 0, tList |-> "none",
         deniedWrite |-> FALSE, discoveryBody |-> "none", dispatch |-> "none",
         payload |-> "none", calls |-> 0, reply |-> "none", review |-> "none",
         shown |-> FALSE]

Probe ==
    /\ m.pc = "probe"
    /\ \E mode \in {"skip","selected","invalid","missing","noHistory"} :
       LET start == mode = "selected"
       IN m' = [m EXCEPT !.probe = mode,
                         !.pc = IF mode = "skip" THEN "task"
                                ELSE IF start THEN "discover" ELSE "done"]

\* Model each frame's authority check. Preserve a failed check as a
\* violation only if that frame still goes out. A known pre-call denial
\* after durable intent can settle without starting tools/call.
Discover ==
    /\ m.pc = "discover"
    /\ \E gate \in Gates :
       LET task == m.request # "none"
           prior == IF task THEN m.tFrames ELSE m.pFrames
           send == gate = "current"
           body == "metadata"
           step == IF ~send THEN "done" ELSE IF prior < 2 THEN "discover"
                   ELSE IF task THEN "call" ELSE "confirm"
       IN m' = [m EXCEPT !.pc = step, !.pending = m.pending /\ send,
                    !.pFrames = IF send /\ ~task THEN prior + 1 ELSE m.pFrames,
                    !.tFrames = IF send /\ task THEN prior + 1 ELSE m.tFrames,
                    !.stoppedBy = IF send THEN "none" ELSE gate,
                    !.deniedWrite = send /\ gate # "current",
                    !.discoveryBody = IF send THEN body ELSE m.discoveryBody]

Confirm ==
    /\ m.pc = "confirm"
    /\ \E list \in Inventories, gate \in Gates :
       LET matched == list = "match" /\ gate = "current"
       IN m' = [m EXCEPT !.pList = list, !.pGate = gate, !.matched = matched,
                         !.output = IF matched THEN "binding" ELSE "none",
                         !.pc = IF matched THEN "task" ELSE "done"]

\* A match is neither necessary nor sufficient. "fresh" covers a new
\* endpoint, a selected profile, an exact alias and current authorization.
Task ==
    /\ m.pc = "task"
    /\ \E request \in {"noneSelected","fresh","probeSocket","anotherAlias",
                       "extraArgs","denied","noHistory","pending"} :
       LET accepted == request = "fresh"
       IN m' = [m EXCEPT !.request = request, !.socket = accepted,
                         !.pc = IF accepted THEN "record" ELSE "done"]

\* Taking the one-use channel consumes it before writing the task intent.
\* A restart here can see the intent but cannot prove absence of a send.
Record ==
    /\ m.pc = "record"
    /\ \E result \in {"durable","failed","restart"} :
       LET proceed == result = "durable"
       IN m' = [m EXCEPT !.journal = result, !.socket = FALSE,
                         !.pending = result # "failed",
                         !.pc = IF proceed THEN "discover" ELSE "done"]

Call ==
    /\ m.pc = "call"
    /\ \E list \in Inventories, gate \in Gates :
       LET pinned == list = "match"
           send == pinned /\ gate = "current"
           body == "fixed"
       IN m' = [m EXCEPT !.tList = list, !.dispatch = gate, !.pending = send,
                         !.calls = IF send THEN 1 ELSE 0,
                         !.payload = IF send THEN body ELSE "none",
                         !.pc = IF send THEN "reply" ELSE "done"]

\* Partial write, malformed answer, lost reply or lost settlement all
\* leave an unresolved effect. Only a usable, recorded reply clears it.
Reply ==
    /\ m.pc = "reply"
    /\ \E outcome \in {"ack","partial","lost","invalid","crash","syncFailed"} :
       LET settled == outcome = "ack"
       IN m' = [m EXCEPT !.reply = outcome, !.pending = ~settled, !.pc = "finish"]

Finish ==
    /\ m.pc = "finish"
    /\ \E gate \in Gates :
       LET repeat == m.socket /\ ~m.pending
           disclose == ~m.pending /\ gate = "current"
       IN m' = [m EXCEPT !.review = gate, !.shown = disclose, !.pc = "done",
                         !.calls = IF repeat THEN m.calls + 1 ELSE m.calls]

Next == Probe \/ Discover \/ Confirm \/ Task \/ Record \/ Call \/ Reply \/ Finish
        \/ (m.pc = "done" /\ UNCHANGED m)
Spec == Init /\ [][Next]_m /\ WF_m(Next)

DiscoveryOnly == ~m.deniedWrite /\ m.discoveryBody \in {"none","metadata"}
ProbeScope == m.pFrames > 0 => m.probe = "selected"
ValidMatch == m.matched => m.pFrames = 3 /\ m.pList = "match" /\ m.pGate = "current"
MetadataOnly == m.output = (IF m.matched THEN "binding" ELSE "none")
OwnAuthority == (m.socket \/ m.journal # "none") => m.request = "fresh"
Durable == m.tFrames > 0 => m.journal = "durable"
RestartHeld == m.journal = "restart" => m.pending /\ ~m.socket /\ m.tFrames = 0
FreshCall == m.calls > 0 => m.tFrames = 3 /\ m.tList = "match" /\ m.dispatch = "current"
Arguments == m.payload = (IF m.calls > 0 THEN "fixed" ELSE "none")
Once == m.calls <= 1 /\ (m.journal # "none" => ~m.socket)
Uncertain == m.reply \notin {"none","ack"} => m.pending
Advisory == m.shown => m.reply = "ack" /\ ~m.pending /\ m.review = "current"
Terminates == <>(m.pc = "done")
=========================================================================
