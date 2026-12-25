---------------------------- MODULE SearchPick ----------------------------
EXTENDS Naturals, Sequences
\* Search two independent terms with up to two matching lines. Upper-case
\* symbols stand for full paths and line numbers. A repeat is one line.
VARIABLE s

Init ==
    s = [pc |-> "find", result |-> "none", stored |-> <<>>,
         update |-> "none", pending |-> FALSE, preview |-> "none",
         focus |-> <<>>, sent |-> FALSE]

Find ==
    /\ s.pc = "find"
    /\ \E outcome \in {"two","same","miss","truncated","excess","private","file","error"} :
       LET eligible == outcome \in {"two","same"}
           distinct == IF outcome = "same" THEN <<"B">> ELSE <<"B","A">>
       IN s' = [s EXCEPT !.result = outcome, !.pending = eligible,
                !.stored = IF eligible THEN distinct ELSE <<>>, !.pc = "pick"]

Pick ==
    /\ s.pc = "pick"
    /\ \E event \in {"stable","filteredOut","policy","grants","root","otherFile",
                      "membership","selectedBytes","failedSeal","cancel"} :
       LET same == event \in {"stable","filteredOut"}
           valid == same /\ s.pending
       IN s' = [s EXCEPT !.update = event, !.pending = FALSE,
                !.pc = IF valid THEN "display" ELSE "done"]

Display ==
    /\ s.pc = "display"
    /\ \E shown \in {"full","partial","revoked","changedSelected"} :
       LET kept == shown = "full"
       IN s' = [s EXCEPT !.preview = shown, !.sent = FALSE,
                !.focus = IF kept THEN s.stored ELSE <<>>, !.pc = "done"]

Next == Find \/ Pick \/ Display \/ (s.pc = "done" /\ UNCHANGED s)
Spec == Init /\ [][Next]_s /\ WF_s(Next)

Complete == s.pending => s.result \in {"two","same"}
Minimal == ~s.pending /\ s.pc = "pick" => s.stored = <<>>
Ordered == s.pending =>
    s.stored = (IF s.result = "same" THEN <<"B">> ELSE <<"B","A">>)
Consumed == s.pc \in {"display","done"} => ~s.pending
Rechecked == s.pc = "display" =>
    s.update \in {"stable","filteredOut"} /\ s.result \in {"two","same"}
Unchanged == s.preview # "full" => s.focus = <<>>
Narrow == s.preview = "full" => s.focus = s.stored /\ s.focus # <<>>
Local == ~s.sent
Terminates == <>(s.pc = "done")
=============================================================================
