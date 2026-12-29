-------------------------- MODULE BoltJournal ----------------------------
EXTENDS Naturals

\* A durable frame is either completely retained at a crash boundary, lost,
\* or recognizably damaged. No assumption of atomic multi-frame append.
\* The successful path has these durable prefixes:
\*  1 start, 2 intent(base), 3 settled(base), 4 sealed,
\*  5 intent(candidate), 6 settled(candidate), 7 prepared, 8 delivery.
\* Guest loss here stops recovery. BoltRepair covers normal negative receipts.
VARIABLE j

CanSend(s) == (s.sends = 0 /\ s.disk = 2) \/ (s.sends = 1 /\ s.disk = 5)
CanRelease(s) == s.disk = 8
Readable(s) == CanRelease(s) /\ ~s.damaged
ReadResult(s) ==
    IF ~Readable(s) THEN "unknown"
    ELSE IF s.stop /\ s.disk = 8 THEN "withheld" ELSE "verified"
Recover(s, torn) ==
    [s EXCEPT !.pc = "restart", !.cut = s.sends, !.damaged = torn]

Init ==
    j = [pc |-> "writing", disk |-> 0, sends |-> 0, acks |-> 0,
         cut |-> 0, lost |-> FALSE, stop |-> FALSE, damaged |-> FALSE,
         result |-> "open"]

WriteNext ==
    /\ j.pc = "writing"
    /\ j.disk < 8
    /\ (j.disk = 2 => j.acks = 1)
    /\ (j.disk = 5 => j.acks = 2)
    /\ j' = [j EXCEPT !.disk = @ + 1]
Send ==
    /\ j.pc = "writing" /\ CanSend(j)
    /\ j' = [j EXCEPT !.pc = "running", !.sends = @ + 1]
Ack ==
    /\ j.pc = "running"
    /\ j' = [j EXCEPT !.pc = "writing", !.acks = @ + 1]
Lost ==
    /\ j.pc = "running"
    /\ j' = [Recover(j, FALSE) EXCEPT !.lost = TRUE]
LateStop ==
    /\ j.pc = "writing" /\ j.disk = 7 /\ ~j.stop
    /\ j' = [j EXCEPT !.stop = TRUE]
Crash ==
    /\ j.pc \in {"writing","running"}
    /\ \E torn \in BOOLEAN : j' = Recover(j, torn)
Replay ==
    /\ j.pc = "restart"
    /\ j' = [j EXCEPT !.pc = "recovered", !.result = ReadResult(j)]
Notify ==
    /\ j.pc = "writing" /\ CanRelease(j)
    /\ j' = [j EXCEPT !.pc = "sent", !.result = ReadResult(j)]

Ended == j.pc \in {"sent", "recovered"}
Advance == WriteNext \/ Send \/ Ack \/ Lost \/ LateStop \/ Crash \/ Replay \/ Notify
Next == Advance \/ (Ended /\ UNCHANGED j)
Spec == Init /\ [][Next]_j /\ WF_j(Advance)
Terminates == <>Ended

TypeOK ==
    /\ j.pc \in {"writing","running","restart","recovered","sent"}
    /\ j.disk \in 0..8
    /\ j.sends \in 0..2 /\ j.acks \in 0..j.sends /\ j.cut \in 0..2
    /\ j.stop \in BOOLEAN /\ j.damaged \in BOOLEAN /\ j.lost \in BOOLEAN
    /\ j.result \in {"open","verified","unknown","withheld"}
IntentBeforeDispatch ==
    /\ (j.sends >= 1 => j.disk >= 2)
    /\ (j.sends >= 2 => j.disk >= 5 /\ j.acks >= 1)
SettlementBeforeSeal ==
    /\ (j.disk >= 3 => j.acks >= 1)
    /\ (j.disk >= 6 => j.acks >= 2)
CommittedDelivery ==
    j.result \in {"verified","withheld"} => j.disk = 8 /\ ~j.damaged
StopSurvives == j.stop => j.result # "verified"
NoAutomaticRetry == j.pc \in {"restart","recovered"} => j.sends = j.cut
UncertaintyBlocks ==
    (Ended /\ (j.lost \/ j.damaged \/ j.acks < j.sends)) => j.result = "unknown"
RecoverGoodResult ==
    (Ended /\ j.disk = 8 /\ ~j.damaged) =>
        j.result = (IF j.stop THEN "withheld" ELSE "verified")
=============================================================================
