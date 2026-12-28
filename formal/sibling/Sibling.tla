---------------------------- MODULE Sibling ----------------------------
EXTENDS Naturals, Sequences, FiniteSets
VARIABLE p

\* A slot denotes one opened file. Values denote complete byte identities.
\* Slots 1..7 cover ordinary requests. The remaining rows are independent
\* validation fixtures, including deliberately inconsistent input maps.
Names == << <<"project","bill.mjs">>, <<"folder1","fees.mjs">>,
            <<"folder1","label.ts">>, <<"project","values.ts">>,
            <<"project","project","bill.mjs">>, <<"project","rates","print.py">>,
            <<"folder2","rate.py">>, <<"folder2","far.py">>,
            <<"folder2","more.py">>, <<"folder2","nested.py">>,
            <<"folder2","duplicate.py">>, <<"folder2","reserved.py">>,
            <<"folder2","large.py">>, <<"project","bill.mjs">> >>
Paths == << <<"shop","bill.mjs">>, <<"Cart Library","fees.mjs">>,
            <<"Cart Library","label.ts">>, <<"shop","values.ts">>,
            <<"shop","project","bill.mjs">>, <<"shop","rates","print.py">>,
            <<"other","rate.py">>, <<>>,
            <<"SHOP","more.py">>, <<"shop","bill.mjs","nested.py">>,
            <<"shop","bill.mjs">>, <<"bolt_sandbox_driver","reserved.py">>,
            <<"extra","large.py">>, <<"shop","another.mjs">> >>
Disk == <<10,550,30,840,50,60,40,80,90,100,110,120,130,140>>

\* The first component distinguishes "." from explicit "./". An empty
\* sequence means the root of the virtual tree. Strip an optional "./"
\* from the entry before this step.
Args(cmd) ==
    CASE cmd = "bill" -> <<<<".">>, <<"bill.mjs">>>>
      [] cmd = "label" -> <<<<"../","Cart Library">>, <<"label.ts">>>>
      [] cmd = "report" -> <<<<"./","rates">>, <<"print.py">>>>
      [] cmd = "copy" -> <<<<"project">>, <<"bill.mjs">>>>
      [] cmd = "fee" -> <<<<"folder1">>, <<"fees.mjs">>>>
      [] cmd = "root" -> <<<<>>, <<"project","bill.mjs">>>>
      [] cmd = "alias" -> <<<<".">>, <<"project","bill.mjs">>>>
      [] cmd = "shadow" -> <<<<"./">>, <<"project","bill.mjs">>>>
      [] cmd = "missing" -> <<<<".">>, <<"cart.mjs">>>>
      [] cmd = "wrong" -> <<<<"../","Cart Library">>, <<"bill.mjs">>>>
      [] cmd = "above" -> <<<<"../","..","shop">>, <<"bill.mjs">>>>
      [] cmd = "argument" -> <<<<"./","rates">>, <<"..","bill.mjs">>>>

\* All sixteen reinspection sets for the two import directions, a
\* project copy, a sibling copy and the virtual root alias.
Cases ==
    {<<cmd,s>> : cmd \in {"bill","label","copy","fee","alias"}, s \in SUBSET (1..4)}
    \cup {<<cmd,{1,2,i}>> : cmd \in {"bill","copy"}, i \in 8..14}
    \cup {<<cmd,{1,5}>> : cmd \in {"alias","shadow","copy","root"}}
    \cup {<<cmd,{1}>> : cmd \in {"missing","wrong","above","argument"}}
    \cup {<<cmd,1..5>> : cmd \in {"bill","copy"}}
    \cup {<<"alias",{5}>>, <<"report",{6,7}>>}

Init ==
    \E batch \in BOOLEAN :
       p = [pc |-> "edit", turn |-> 1, batch |-> batch, cmd |-> "bill",
            requested |-> {1,2}, opened |-> {1,2}, names |-> Names, work |-> Disk,
            draft |-> {}, natural |-> FALSE, clash |-> FALSE, cwd |-> <<>>,
            entry |-> <<>>, run |-> FALSE, tree |-> {}]

\* A successful private change can include both sides of the import.
\* Store only the edited slots, under their original copy names.
Edit ==
    /\ p.pc = "edit"
    /\ LET after == [p.work EXCEPT ![1] = IF p.batch THEN 11 ELSE @, ![2] = 585]
           changed == IF p.batch THEN {1,2} ELSE {2}
       IN p' = [p EXCEPT !.work = after, !.pc = "select",
                !.draft = {<<i,p.names[i],after[i]>> : i \in changed}]

Select ==
    /\ p.pc = "select"
    /\ LET dir == Args(p.cmd)[1]
           script == Args(p.cmd)[2]
           alias == dir = <<".">> /\ \E i \in p.opened : p.names[i] = script
           clash == alias /\ \E i \in p.opened : Paths[i] = <<"shop">> \o script
           keep == ~alias /\ dir # <<>> /\ Head(dir) \in {".","./","../"}
           base == CASE ~keep -> IF dir = <<".">> THEN <<>> ELSE dir
                     [] Head(dir) = "../" -> Tail(dir)
                     [] OTHER -> <<"shop">> \o Tail(dir)
       IN p' = [p EXCEPT !.pc = "validate", !.clash = clash, !.natural = keep,
                !.cwd = base, !.entry = base \o script]

\* Validate the complete source tree before returning it. Empty Paths[8]
\* denotes a file outside the shared parent. Only the two spellings of
\* shop exercise case folding. Slot 13 exceeds the packed byte limit.
Valid(path) ==
    /\ Len(path) >= 2 /\ Head(path) # "bolt_sandbox_driver"
    /\ \A i \in 1..Len(path) : path[i] # ".."
Separate(a,b) ==
    /\ (Len(a) <= Len(b) => SubSeq(b,1,Len(a)) # a)
    /\ ~(Head(a) = "SHOP" /\ Head(b) = "shop")
Validate ==
    /\ p.pc = "validate"
    /\ LET paths == IF p.natural THEN Paths ELSE p.names
           items == {<<i,paths[i],p.work[i]>> : i \in p.opened}
           fits == Cardinality(p.opened) <= 4 /\ 13 \notin p.opened
           present == \E i \in p.opened : paths[i] = p.entry
           valid == \A i \in p.opened : Valid(paths[i])
           disjoint == \A i,j \in p.opened : i # j => Separate(paths[i],paths[j])
           launch == ~p.clash /\ fits /\ present /\ Valid(p.entry) /\ valid /\ disjoint
       IN p' = [p EXCEPT !.pc = "result", !.run = launch,
                !.tree = IF launch THEN items ELSE {}]

\* A finished first proposal is available on the next turn. Restore
\* its changed copies, clear the previous launch and open a fresh subset.
Restored(i) == CHOOSE row \in p.draft : row[1] = i
Restore ==
    /\ p.pc = "result" /\ p.turn = 1
    /\ LET names == [Names EXCEPT ![2] = Restored(2)[2],
                    ![1] = IF p.batch THEN Restored(1)[2] ELSE @]
           work == [Disk EXCEPT ![2] = Restored(2)[3],
                    ![1] = IF p.batch THEN Restored(1)[3] ELSE @]
       IN p' = [p EXCEPT !.pc = "inspect", !.turn = 2, !.names = names,
                !.work = work, !.requested = {}, !.opened = {}, !.natural = FALSE,
                !.clash = FALSE, !.cwd = <<>>, !.entry = <<>>, !.tree = {}, !.run = FALSE]
Inspect ==
    /\ p.pc = "inspect"
    /\ \E pair \in Cases :
        p' = [p EXCEPT !.pc = "select", !.cmd = pair[1],
              !.requested = pair[2], !.opened = p.opened \cup pair[2]]

End == p.pc = "result" /\ p.turn = 2
Next == Edit \/ Select \/ Validate \/ Restore \/ Inspect \/ (End /\ UNCHANGED p)
Spec == Init /\ [][Next]_p /\ WF_p(Next)
Terminates == <>End

\* Independent expectations by request. An absent import may make the
\* interpreter fail later. Only the entry itself is required for launch.
AliasCopy == p.cmd = "alias" /\ 1 \in p.requested
Flat == p.cmd \in {"copy","fee","root"} \/ AliasCopy
Target ==
    CASE p.cmd = "label" -> 3
      [] p.cmd = "fee" -> 2
      [] p.cmd = "report" -> 6
      [] p.cmd = "shadow" \/ (p.cmd = "alias" /\ ~AliasCopy) -> 5
      [] OTHER -> 1
ExpectedDir ==
    CASE p.cmd = "label" -> <<"Cart Library">>
      [] p.cmd = "report" -> <<"shop","rates">>
      [] p.cmd = "copy" -> <<"project">>
      [] p.cmd = "fee" -> <<"folder1">>
      [] Flat -> <<>>
      [] OTHER -> <<"shop">>
Blocked ==
    \/ p.cmd \in {"missing","wrong","above","argument"}
    \/ Target \notin p.requested
    \/ AliasCopy /\ 5 \in p.requested
    \/ (~Flat /\ p.requested \cap (8..12) # {})
    \/ (Flat /\ 14 \in p.requested)
    \/ 13 \in p.requested \/ (1..5) \subseteq p.requested

Stable == p.names = Names /\ (p.pc # "edit" =>
    p.draft = ({<<2,<<"folder1","fees.mjs">>,585>>} \cup
               (IF p.batch THEN {<<1,<<"project","bill.mjs">>,11>>} ELSE {})))
Fresh == p.opened = p.requested
Rejection == Blocked => ~p.run
Available == p.pc = "result" /\ ~Blocked => p.run
Whole == IF p.run THEN {f[1] : f \in p.tree} = p.requested
                       /\ Cardinality(p.tree) = Cardinality(p.requested)
         ELSE p.tree = {}
Binding == p.run => p.cwd = ExpectedDir /\ p.entry = (IF Flat THEN Names[Target] ELSE Paths[Target])
OneLayout == p.run => \A f \in p.tree : f[2] = (IF Flat THEN Names[f[1]] ELSE Paths[f[1]])
Bytes == p.run => \A f \in p.tree :
    f[3] = CASE f[1] = 2 -> 585 [] f[1] = 1 /\ p.batch -> 11 [] OTHER -> Disk[f[1]]
=============================================================================
