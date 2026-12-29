-------------------------- MODULE BoltRecovery -----------------------------
EXTENDS BoltJournal, RecoveryRuns, FiniteSets

\* Check a real reader against the same Replay action used by BoltJournal.
\* An incomplete frame does not advance the last trusted record. A duplicate
\* delivery leaves eight records but makes the whole journal ambiguous.
VARIABLE trial
vars == <<trial, j>>
Faults ==
    ({"prefix"} \X (1..7)) \cup ({"torn","checksum"} \X (1..8)) \cup
    ({"duplicate","inconsistent","intact"} \X {8})
ASSUME /\ Cardinality(Trials) = 26
       /\ {<<r.fault,r.frame>> : r \in Trials} = Faults

IntactFrames(r) ==
    IF r.fault \in {"torn","checksum","inconsistent"} THEN r.frame - 1 ELSE r.frame
Damaged(r) == r.fault \notin {"prefix","intact"}
Confirmed(n) == IF n < 3 THEN 0 ELSE IF n < 6 THEN 1 ELSE 2
\* An intent at the end is ambiguous. Both a pre-dispatch crash and a
\* lost response must recover safely, even for a reader that cannot tell.
PossibleSends(n) ==
    IF n \in {2,5} THEN {Confirmed(n),Confirmed(n)+1} ELSE {Confirmed(n)}
Reboot(r,n,k) ==
    [pc |-> "restart", disk |-> n, sends |-> k, acks |-> Confirmed(n),
     cut |-> k, lost |-> k > Confirmed(n), stop |-> FALSE, damaged |-> Damaged(r),
     result |-> "open"]
BeginRead ==
    /\ trial \in Trials
    /\ LET n == IntactFrames(trial)
       IN \E sends \in PossibleSends(n) : j = Reboot(trial,n,sends)
Read == Replay /\ UNCHANGED trial
ReadNext == Read \/ (Ended /\ UNCHANGED vars)
ReadSpec == BeginRead /\ [][ReadNext]_vars /\ WF_vars(Read)
ReadTerminates == <>Ended

ReportedExit == IF j.result = "verified" THEN 0 ELSE 6
MatchesRecovery ==
    Ended => /\ trial.review = ReportedExit
             /\ trial.export = ReportedExit
EffectIdentity ==
    Ended => trial.identified =
        (IF ~j.damaged /\ j.disk \in {2,5} THEN j.disk ELSE 0)

=============================================================================
