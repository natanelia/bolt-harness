------------------------------ MODULE GroupRead -------------------------------
EXTENDS Naturals
\* A two-file, three-page request. Two pages can queue before a flush.
\* Only the prompt acknowledged after all pages permits a finish.
VARIABLE g
Routes == {"attached", "edit", "model"}
Selections == {"both", "firstDenied", "secondDenied", "duplicate", "oldBase"}
Sizes == {"fits", "rawOver", "wireOver"}
Changes == {"none", "first", "second", "unread", "membership"}

Init ==
    \E route \in Routes, sel \in Selections, size \in Sizes :
        g = [pc |-> "validate", mode |-> route, files |-> sel, bytes |-> size,
             handles |-> 0, posted |-> 0, flushed |-> 0, stopped |-> FALSE,
             change |-> "none", prompt |-> FALSE, answered |-> FALSE]

Allowed(a) == a.mode = "attached"
Whole(a) == a.files = "both"
Fits(a) == a.bytes = "fits"
Validate ==
    /\ g.pc = "validate"
    /\ IF Allowed(g) /\ Whole(g) /\ Fits(g)
          THEN g' = [g EXCEPT !.pc = "stream", !.handles = 2]
          ELSE g' = [g EXCEPT !.pc = "done"]

\* Data capacity is two pages. One additional slot is reserved for control.
Room(a) == a.posted - a.flushed < 2
Queue ==
    /\ g.pc = "stream" /\ g.posted < 3 /\ Room(g)
    /\ g' = [g EXCEPT !.posted = @ + 1]
Flush ==
    /\ g.pc = "stream" /\ g.flushed < g.posted
    /\ g' = [g EXCEPT !.flushed = @ + 1]
Stop ==
    /\ g.pc = "stream"
    /\ g' = [g EXCEPT !.pc = "done", !.stopped = TRUE]
Drained(a) == a.flushed = 3
Prompt ==
    /\ g.pc = "stream" /\ g.posted = 3 /\ Drained(g)
    /\ g' = [g EXCEPT !.pc = "waiting", !.prompt = TRUE]
Reply ==
    /\ g.pc = "waiting"
    /\ \E update \in Changes :
        g' = [g EXCEPT !.pc = "delivery", !.change = update]
Current(a) == a.change = "none"
Finish ==
    /\ g.pc = "delivery"
    /\ g' = [g EXCEPT !.pc = "done", !.answered = Current(g)]
Next == Validate \/ Queue \/ Flush \/ Stop \/ Prompt \/ Reply \/ Finish
        \/ (g.pc = "done" /\ UNCHANGED g)
Spec == Init /\ [][Next]_g /\ WF_g(Next)

Authorized == (g.handles > 0 \/ g.posted > 0) =>
    (g.files = "both" /\ g.mode = "attached" /\ g.bytes = "fits")
AllOrNone == g.handles \in {0,2} /\ (g.posted > 0 => g.handles = 2)
ControlReserve == g.flushed <= g.posted /\ g.posted - g.flushed <= 2
Complete == g.prompt => (g.flushed = 3 /\ g.handles = 2 /\ ~g.stopped)
CurrentAnswer == g.answered =>
    (g.prompt /\ g.change = "none" /\ ~g.stopped /\ g.pc = "done")
NoSilentLoss == (g.pc = "done" /\ g.mode = "attached" /\ g.files = "both"
    /\ g.bytes = "fits" /\ ~g.stopped /\ g.change = "none") => g.answered
Terminates == <>(g.pc = "done")
============================================================================
