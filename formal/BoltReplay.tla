--------------------------- MODULE BoltReplay -----------------------------
EXTENDS BoltRepair, Recorded, Sequences

\* Recorded.tla is generated solely from the bounded projection of local
\* Gate A events. No receipt text is executed. Each record has a route, an
\* ordered event list, observed counts, final status and export outcome.
VARIABLES number, position
vars == <<state, number, position>>
Sample == RecordedRuns[number]
More == position <= Len(Sample.steps)
Allowed == IF More THEN Sample.steps[position] \in EnabledEvents(state) ELSE FALSE

Begin ==
    /\ number \in 1..Len(RecordedRuns)
    /\ state = Initial(RecordedRuns[number].route)
    /\ position = 1
ReadStep ==
    /\ Allowed
    /\ state' = Step(state, Sample.steps[position])
    /\ position' = position + 1
    /\ UNCHANGED number
ReadNext == ReadStep \/ (~Allowed /\ UNCHANGED vars)
ReplaySpec == Begin /\ [][ReadNext]_vars /\ WF_vars(ReadStep)
ReachesEnd == <>~More

\* A bad action must fail visibly instead of disappearing as a disabled path.
ValidStep == More => Allowed
MatchesRun ==
    ~More =>
        /\ Ended(state)
        /\ state.verdict = Sample.verdict
        /\ state.guests = Sample.guests
        /\ state.calls = Sample.calls
        /\ (state.pc = "exported") = Sample.exported

=============================================================================
