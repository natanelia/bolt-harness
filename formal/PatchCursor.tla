---------------------------- MODULE PatchCursor ----------------------------
EXTENDS Naturals, Sequences
\* A sequence element is one whole line, including its ending. Empty
\* sequences represent the unconsumed side of an insertion or deletion.
\* The first two traces model compacted alignment at repeated lines.
VARIABLE p
Row(i,j,old,new) == [at |-> i, dst |-> j, before |-> old, after |-> new]
Samples == <<
  [base |-> <<"new","a","keep">>, target |-> <<"a","a","keep">>,
   rows |-> <<Row(0,0,<<"new">>,<<>>), Row(1,0,<<"a">>,<<"a">>),
             Row(2,1,<<>>,<<"a">>), Row(2,2,<<"keep">>,<<"keep">>)>>],
  [base |-> <<"a","a">>, target |-> <<"new","a">>,
   rows |-> <<Row(0,0,<<>>,<<"new">>), Row(0,1,<<"a">>,<<"a">>),
             Row(1,2,<<"a">>,<<>>)>>],
  [base |-> <<"p","p","a","u","v","b","tail">>,
   target |-> <<"p","p","x","u","v","y","tail">>,
   rows |-> <<Row(0,0,<<"p","p">>,<<"p","p">>), Row(2,2,<<"a">>,<<>>),
             Row(3,2,<<>>,<<"x">>), Row(3,3,<<"u","v">>,<<"u","v">>),
             Row(5,5,<<"b">>,<<>>), Row(6,5,<<>>,<<"y">>),
             Row(6,6,<<"tail">>,<<"tail">>)>>],
  [base |-> <<>>, target |-> <<"x">>, rows |-> <<Row(0,0,<<>>,<<"x">>)>>],
  [base |-> <<"x">>, target |-> <<>>, rows |-> <<Row(0,0,<<"x">>,<<>>)>>]
>>
Init ==
    \E k \in 1..Len(Samples), mode \in {"local","external","offset","preimage","truncated","wrong"} :
        p = [sample |-> k, mode |-> mode, pc |-> "scan", row |-> 1,
             read |-> 0, out |-> <<>>, accepted |-> FALSE]

Sample == Samples[p.sample]
Limit == IF p.mode = "truncated" THEN Len(Sample.rows) - 1 ELSE Len(Sample.rows)
Scan ==
    /\ p.pc = "scan" /\ p.row <= Limit
    /\ LET r == Sample.rows[p.row]
           insert == r.before = <<>>
           delete == r.after = <<>>
           \* Misaligned numbers may occur on the empty side only for
           \* local compaction. External positions are never repaired.
           drift == p.mode \in {"local","offset"}
           rawOld == IF drift /\ insert THEN r.at + 1 ELSE r.at
           rawNew == IF drift /\ delete THEN r.dst + 1 ELSE r.dst
           local == p.mode = "local"
           at == IF local /\ insert THEN p.read ELSE rawOld
           dst == IF local /\ delete THEN Len(p.out) ELSE rawNew
           pos == at = p.read /\ dst = Len(p.out)
           selected == SubSeq(Sample.base,p.read + 1,p.read + Len(r.before))
           supplied == IF p.mode = "preimage" /\ p.row = 1 THEN <<"other">> ELSE r.before
           matches == selected = supplied
           bytes == IF p.mode = "wrong" /\ p.row = 1 THEN <<"other">> ELSE r.after
       IN p' = IF pos /\ matches
               THEN [p EXCEPT !.read = p.read + Len(r.before), !.row = p.row + 1,
                              !.out = p.out \o bytes]
               ELSE [p EXCEPT !.pc = "done"]
Seal ==
    /\ p.pc = "scan" /\ p.row > Limit
    /\ LET whole == p.read = Len(Sample.base) /\ p.row > Len(Sample.rows)
           agreed == p.out = Sample.target
       IN p' = [p EXCEPT !.pc = "done", !.accepted = whole /\ agreed]
Next == Scan \/ Seal \/ (p.pc = "done" /\ UNCHANGED p)
Spec == Init /\ [][Next]_p /\ WF_p(Next)

Reached == p.pc = "done" /\ p.mode \in {"local","external"} => p.accepted
Offsets == p.mode = "offset" => ~p.accepted
ExactSource == p.mode = "preimage" => ~p.accepted
Complete == p.accepted => p.read = Len(Sample.base) /\ p.row = Len(Sample.rows) + 1
Result == p.accepted => p.out = Sample.target
Terminates == <>(p.pc = "done")
============================================================================
