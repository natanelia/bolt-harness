---------------------------- MODULE BoltOutput ----------------------------
EXTENDS Naturals

\* One JSON change task with an otherwise successful private result.
\* Sizes include framing, in KiB. Represent all progress by one FIFO entry.
\* Boundary representatives exercise the reserved bytes and the full queue.
\* Plan and terminal barriers can time out even after the last write and
\* before acknowledgement. An unresponsive consumer need never read.
VARIABLE out

Pending(s) == (IF s.plan THEN 1 ELSE 0) + s.progress + s.terminal
CanStart(s) == ~s.plan /\ ~s.failed
AdmitProgress(n) == n <= 160
AdmitTerminal(s, n) == Pending(s) + n <= 256
CanConfirm(s) == ~s.failed /\ Pending(s) = 0 /\ s.written
CanJoin(s) == Pending(s) = 0

Init ==
    out = [pc |-> "plan", plan |-> TRUE, planWritten |-> FALSE, dispatched |-> FALSE,
           progress |-> 0, terminal |-> 0, written |-> FALSE, failed |-> FALSE,
           acknowledged |-> FALSE, exit |-> "open", joined |-> FALSE]

\* A single writer consumes the earliest frame. Pending bytes include the
\* current (possibly stalled) write until write_all and flush return.
Write ==
    /\ out.pc # "closed" /\ ~out.failed /\ Pending(out) > 0
    /\ \E ok \in BOOLEAN :
        out' = [out EXCEPT
            !.failed = ~ok,
            !.plan = FALSE,
            !.planWritten = IF out.plan THEN ok ELSE @,
            !.progress = IF out.plan THEN @ ELSE 0,
            !.terminal = IF out.plan \/ out.progress > 0 THEN @ ELSE 0,
            !.written = ok /\ ~out.plan /\ out.progress = 0 /\ out.terminal > 0]

\* No action may start just because the plan was enqueued.
Dispatch ==
    /\ out.pc = "plan" /\ CanStart(out)
    /\ out' = [out EXCEPT !.pc = "running", !.dispatched = TRUE]

Progress ==
    /\ out.pc = "running"
    /\ \E n \in {0, 160, 161} :
        out' = IF AdmitProgress(n)
               THEN [out EXCEPT !.pc = "publish", !.progress = n]
               ELSE [out EXCEPT !.pc = "release", !.exit = "partial"]

Terminal ==
    /\ out.pc = "publish"
    /\ \E n \in {96, 97, 257} :
        out' = IF ~out.failed /\ AdmitTerminal(out, n)
               THEN [out EXCEPT !.pc = "flush", !.terminal = n]
               ELSE [out EXCEPT !.pc = "release", !.exit = "partial"]

Confirm ==
    /\ out.pc = "flush" /\ CanConfirm(out)
    /\ out' = [out EXCEPT !.pc = "release", !.acknowledged = TRUE, !.exit = "success"]

Timeout ==
    /\ out.pc \in {"plan", "flush"}
    /\ out' = [out EXCEPT !.pc = "release",
                          !.exit = IF out.pc = "plan" THEN "blocked" ELSE "partial"]

\* In this single-producer trace the only remaining messages after pending
\* reaches zero are non-blocking barriers. No writer is awaited on a full pipe.
Release ==
    /\ out.pc = "release"
    /\ out' = [out EXCEPT !.pc = "closed", !.joined = CanJoin(out)]

Ended == out.pc = "closed"
Advance == Write \/ Dispatch \/ Progress \/ Terminal \/ Confirm \/ Timeout \/ Release
Next == Advance \/ (Ended /\ UNCHANGED out)
Spec == Init /\ [][Next]_out /\ WF_out(Advance)
Terminates == <>Ended

TypeOK ==
    /\ out.pc \in {"plan","running","publish","flush","release","closed"}
    /\ out.exit \in {"open","success","partial","blocked"}
    /\ out.progress \in {0, 160, 161} /\ out.terminal \in {0, 96, 97, 257}
    /\ out.plan \in BOOLEAN /\ out.planWritten \in BOOLEAN /\ out.failed \in BOOLEAN /\ out.written \in BOOLEAN
    /\ out.acknowledged \in BOOLEAN /\ out.dispatched \in BOOLEAN /\ out.joined \in BOOLEAN

PlanDelivered == out.dispatched => out.planWritten
ControlReserved == out.progress <= 160
BoundedBytes == Pending(out) <= 256
RoomForControl == out.pc = "publish" /\ ~out.failed => AdmitTerminal(out, 96)
NoEarlySuccess ==
    out.exit = "success" =>
        out.dispatched /\ out.written /\ ~out.failed /\ out.acknowledged /\ Pending(out) = 0
NoBlockedJoin == out.joined => Pending(out) = 0
JoinedOnSuccess == Ended /\ out.exit = "success" => out.joined
=============================================================================
