----------------------------- MODULE PickGroup ------------------------------
EXTENDS Naturals
\* One approved directory, an opening range in A, a second range in
\* another file (or again in A), then the first submission without new
\* grants. Hits and excerpts are distinct from whole-file identities.
VARIABLE p

Wanted == IF p.second = "repeat" THEN {"A"} ELSE {"A","B"}
Rights == IF p.tree = "read" THEN {}
          ELSE IF p.second = "test" THEN {"A"} ELSE Wanted

Init ==
    p = [pc |-> "parse", tree |-> "none", second |-> "none",
         capture |-> "none", display |-> "none", active |-> "tree",
         files |-> {}, pins |-> {}, edits |-> {}, changed |-> "none",
         sent |-> FALSE]

Parse ==
    /\ p.pc = "parse"
    /\ \E tree \in {"read","edit"}, peer \in {"code","test","repeat","outside","filtered"} :
       LET all == peer \in {"code","test","repeat"}
       IN p' = [p EXCEPT !.tree = tree, !.second = peer,
                 !.pc = IF all THEN "capture" ELSE "done"]

Capture ==
    /\ p.pc = "capture"
    /\ \E result \in {"ok","existingPin","treePin","stale","overlap","aggregate","lastMissing","denied"} :
       LET valid == result \in {"ok","existingPin"}
       IN p' = [p EXCEPT !.capture = result, !.pc = IF valid THEN "show" ELSE "done"]

Show ==
    /\ p.pc = "show"
    /\ \E output \in {"whole","prefix","revoked","cancelled"} :
       LET commit == output = "whole"
       IN p' = [p EXCEPT !.display = output,
                  !.active = IF commit THEN "files" ELSE "tree",
                  !.files = IF commit THEN Wanted ELSE {},
                  !.pins = IF commit THEN Wanted ELSE {},
                  !.edits = IF commit THEN Rights ELSE {},
                  !.pc = IF commit THEN "submit" ELSE "done"]

Submit ==
    /\ p.pc = "submit"
    /\ \E update \in {"unchanged","A","B","otherLine","policy","limit"} :
       LET allowed == update = "unchanged" \/ (update = "B" /\ p.second = "repeat")
       IN p' = [p EXCEPT !.changed = update, !.sent = allowed, !.pc = "done"]

Next == Parse \/ Capture \/ Show \/ Submit \/ (p.pc = "done" /\ UNCHANGED p)
Spec == Init /\ [][Next]_p /\ WF_p(Next)

Members == p.pc = "capture" => p.second \in {"code","test","repeat"}
Complete == p.pc = "show" => p.capture \in {"ok","existingPin"}
Unchanged == p.display # "whole" =>
    p.active = "tree" /\ p.pins = {} /\ p.files = {} /\ p.edits = {}
Narrow == p.display = "whole" => p.active = "files" /\ p.files = Wanted
PinAll == p.display = "whole" => p.pins = Wanted
LocalRights == p.display = "whole" => p.edits = Rights
Current == p.sent => (p.display = "whole" /\ p.changed # "policy" /\ p.changed # "limit"
                 /\ p.changed # "otherLine" /\ p.changed \notin p.files)
Terminates == <>(p.pc = "done")
=============================================================================
