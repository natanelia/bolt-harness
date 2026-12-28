------------------------- MODULE CommonLayout -------------------------
EXTENDS Naturals, Sequences, FiniteSets
VARIABLE s

\* First component is a volume. The next three are candidate roots.
\* Only paths associated with explicitly opened slots can affect the root.
Project == <<"V","home","work","apps","store">>
Host ==
    <<Project \o <<"main.mjs">>,
      <<"V","home","work","lib","Core Kit","fee.mjs">>,
      <<"V","home","work","apps","other","report.py">>,
      Project \o <<"src","view.py">>,
      Project \o <<"project","main.mjs">>,
      <<"V","home","archive","total.ts">>,
      <<"V","other","lib","wide.py">>,
      <<"D","home","work","apps","lib","other.py">>,
      <<"V","home","work","root.py">>,
      <<"V","home","work","APPS","collision.py">>,
      <<"V","home","work","lib","Core Kit","fee.mjs","nested.py">>,
      <<"V","home","work","lib","Core Kit","fee.mjs">>,
      <<"V","home","work","lib",".hidden","private.py">>,
      <<"V","home","work","bolt_sandbox_driver","reserved.py">>,
      <<"V","home","work","lib","large.py">>,
      <<"V","home","work","lib","duplicate.mjs">> >>
Copy ==
    <<<<"project","main.mjs">>, <<"folder1","fee.mjs">>,
      <<"folder2","report.py">>, <<"project","src","view.py">>,
      <<"project","project","main.mjs">>, <<"folder3","total.ts">>,
      <<"folder4","wide.py">>, <<"folder4","other.py">>,
      <<"folder4","root.py">>, <<"folder4","collision.py">>,
      <<"folder4","nested.py">>, <<"folder4","duplicate.py">>,
      <<"folder4","private.py">>, <<"folder4","reserved.py">>,
      <<"folder4","large.py">>, <<"project","main.mjs">> >>
Disk == <<10,20,30,40,50,60,70,80,90,100,110,120,130,140,150,160>>

\* The plans below have already been split into a cwd kind, number of
\* leading ../, remaining cwd components and literal script components.
Args(c) ==
   CASE c = "main"      -> <<"dot",0,<<>>,<<"main.mjs">>>>
     [] c = "fee"       -> <<"up",2,<<"lib","Core Kit">>,<<"fee.mjs">>>>
     [] c = "side"      -> <<"up",1,<<"other">>,<<"report.py">>>>
     [] c = "view"      -> <<"local",0,<<"src">>,<<"view.py">>>>
     [] c = "far"       -> <<"up",3,<<"archive">>,<<"total.ts">>>>
     [] c = "copy"      -> <<"flat",0,<<"project">>,<<"main.mjs">>>>
     [] c = "feeCopy"   -> <<"flat",0,<<"folder1">>,<<"fee.mjs">>>>
     [] c = "root"      -> <<"flat",0,<<>>,<<"project","main.mjs">>>>
     [] c = "alias"     -> <<"dot",0,<<>>,<<"project","main.mjs">>>>
     [] c = "explicit"  -> <<"local",0,<<>>,<<"project","main.mjs">>>>
     [] c = "missing"   -> <<"dot",0,<<>>,<<"absent.mjs">>>>
     [] c = "wrong"     -> <<"up",1,<<"other">>,<<"main.mjs">>>>
     [] c = "empty"     -> <<"up",2,<<>>,<<"apps","store","main.mjs">>>>
     [] c = "internal"  -> <<"up",2,<<"lib","..","apps","store">>,<<"main.mjs">>>>
     [] c = "argument"  -> <<"local",0,<<"src">>,<<"..","main.mjs">>>>
     [] c = "above1"    -> <<"up",2,<<"apps","store">>,<<"main.mjs">>>>
     [] c = "above2"    -> <<"up",3,<<"work","apps","store">>,<<"main.mjs">>>>
     [] c = "above3"    -> <<"up",4,<<"home","work","apps","store">>,<<"main.mjs">>>>

\* All inspection subsets for two import directions, a subfolder, a
\* sibling and two explicit copy directories. Extra rows concentrate on
\* changing depth, clashes, unsupported names, ceilings and missing inputs.
Plans ==
    {<<c,x>> : c \in {"main","fee","side","view","copy","feeCopy"}, x \in SUBSET (1..4)}
    \cup {<<c,x>> : c \in {"main","fee","far","feeCopy"}, x \in {{1,2,6},{1,6},{2,6},{6}}}
    \cup {<<c,{1,2,i}>> : c \in {"main","copy"}, i \in 7..16}
    \cup {<<c,x>> : c \in {"alias","explicit","root","copy"}, x \in {{1,5},{5}}}
    \cup {<<"alias",{1}>>, <<"alias",{1,2}>>}
    \cup {<<c,1..5>> : c \in {"main","copy"}}
    \cup {<<c,{1,2,3,4}>> : c \in {"missing","wrong","empty","internal","argument"}}
    \cup {<<"above1",{1}>>, <<"above2",{1,2}>>, <<"above3",{1,2,6}>>}
Cases ==
    {<<"same",pair>> : pair \in Plans}
    \cup {<<event,<<c,x>>>> : event \in {"regrant","off","late"},
            c \in {"main","fee","far","copy"}, x \in {{1,2},{1,2,6}}}

Init ==
    s = [pc |-> "edit", event |-> "same", cmd |-> "-", selected |-> {},
         grant |-> 1, ticket |-> 1, opened |-> {1,2}, disk |-> Disk,
         draft |-> {}, work |-> Disk, keep |-> FALSE, cut |-> 0,
         cwd |-> <<>>, entry |-> <<>>, legal |-> FALSE, tree |-> {},
         run |-> FALSE, observed |-> 0]

Edit ==
    /\ s.pc = "edit"
    /\ LET work == [s.work EXCEPT ![1] = 11, ![2] = 22]
       IN s' = [s EXCEPT !.pc = "turn", !.work = work,
                         !.draft = {<<i,Copy[i],work[i]>> : i \in s.opened}]

\* Regrant discards the active draft, including when access is again
\* Sandboxed. A late replacement occurs after inspection and before launch.
Turn ==
    /\ s.pc = "turn"
    /\ \E row \in Cases :
        LET event == row[1]
            grant == CASE event = "off" -> 0 [] event = "regrant" -> 2 [] OTHER -> 1
            draft == IF grant = s.ticket THEN s.draft ELSE {}
            work == IF draft = {} THEN s.disk ELSE s.work
        IN s' = [s EXCEPT !.pc = "inspect", !.event = event, !.cmd = row[2][1],
                  !.selected = row[2][2], !.opened = {}, !.draft = draft,
                  !.work = work, !.ticket = grant, !.grant = grant]

Inspect ==
    /\ s.pc = "inspect"
    /\ s' = [s EXCEPT !.pc = "plan", !.opened = IF s.grant > 0 THEN s.selected ELSE {}]

\* The largest prefix belongs to the parent of every participating
\* file and the project's parent. Never choose a root to suit a command.
Shares(x,n) ==
    \A i \in x : n < Len(Host[i]) /\ SubSeq(Host[i],1,n) = SubSeq(Project,1,n)
Depth(x) ==
    CHOOSE n \in 0..4 : Shares(x,n) /\ (n = 4 \/ ~Shares(x,n+1))
Below(path,n) == SubSeq(path,n+1,Len(path))
Ascend(anchor,n) == SubSeq(anchor,1,Len(anchor)-n)

Plan ==
    /\ s.pc = "plan"
    /\ LET a == Args(s.cmd)
           alias == a[1] = "dot" /\ \E i \in s.opened : Copy[i] = a[4]
           clash == alias /\ \E i \in s.opened : Host[i] = Project \o a[4]
           keep == a[1] # "flat" /\ ~alias
           cut == IF keep THEN Depth(s.opened) ELSE 0
           anchor == Below(Project,cut)
           allowed == a[2] <= Len(anchor) /\ (a[1] # "up" \/ a[3] # <<>>)
           prefix == IF keep /\ allowed THEN Ascend(anchor,a[2]) ELSE <<>>
           cwd == prefix \o a[3]
           legal == ~clash /\ (~keep \/ (cut >= 2 /\ allowed))
           now == IF s.event = "late" THEN 2 ELSE s.grant
       IN s' = [s EXCEPT !.pc = "dispatch", !.keep = keep, !.cut = cut,
                !.cwd = cwd, !.entry = cwd \o a[4], !.legal = legal, !.grant = now,
                !.draft = IF now = s.ticket THEN s.draft ELSE {}]

\* Only the concrete invalid components and case pair in the table above
\* are modeled. Slot 15 exceeds the packed allowance, regardless of name.
Suitable(path) ==
    /\ Len(path) >= 2 /\ Head(path) # "bolt_sandbox_driver"
    /\ \A i \in 1..Len(path) : path[i] \notin {"..",".hidden"}
Separate(a,b) ==
    /\ (Len(a) <= Len(b) => SubSeq(b,1,Len(a)) # a)
    /\ ~(Head(a) = "APPS" /\ Head(b) = "apps")
Dispatch ==
    /\ s.pc = "dispatch"
    /\ LET paths == IF s.keep THEN [i \in s.opened |-> Below(Host[i],s.cut)] ELSE Copy
           present == \E i \in s.opened : paths[i] = s.entry
           good == \A i \in s.opened : Suitable(paths[i])
           apart == \A i,j \in s.opened : i # j => Separate(paths[i],paths[j])
           fits == Cardinality(s.opened) <= 4 /\ 15 \notin s.opened
           permit == s.grant > 0 /\ s.grant = s.ticket
           launch == s.legal /\ permit /\ fits /\ present /\ Suitable(s.entry) /\ good /\ apart
           rows == {<<i,paths[i],s.work[i]>> : i \in s.opened}
       IN s' = [s EXCEPT !.pc = "observe", !.run = launch, !.tree = IF launch THEN rows ELSE {}]

\* Follow a relative dependency only through the disposable tree. A
\* missing helper is an observation, never a request to add a host file.
Dependency(n,tail) == IF Len(s.cwd) >= n THEN Ascend(s.cwd,n) \o tail ELSE <<>>
Import ==
    CASE s.cmd = "main" -> Dependency(2,<<"lib","Core Kit","fee.mjs">>)
      [] s.cmd = "fee" -> Dependency(2,<<"apps","store","main.mjs">>)
      [] s.cmd = "far" -> Dependency(1,<<"work","apps","store","main.mjs">>)
      [] OTHER -> <<>>
Observe ==
    /\ s.pc = "observe"
    /\ LET hits == {row \in s.tree : row[2] = Import}
           value == IF hits = {} THEN 0 ELSE (CHOOSE row \in hits : TRUE)[3]
       IN s' = [s EXCEPT !.pc = "done", !.observed = value,
                         !.disk = s.disk, !.draft = s.draft]

End == s.pc = "done"
Next == Edit \/ Turn \/ Inspect \/ Plan \/ Dispatch \/ Observe \/ (End /\ UNCHANGED s)
Spec == Init /\ [][Next]_s /\ WF_s(Next)
Terminates == <>End

\* Independent expectation table. No depth calculation, alias resolver,
\* cwd parser, file map or import lookup from the actions is used here.
Alias == s.cmd = "alias" /\ 1 \in s.selected
Flat == s.cmd \in {"copy","feeCopy","root"} \/ Alias
Target ==
    CASE s.cmd \in {"fee","feeCopy"} -> 2
      [] s.cmd = "side" -> 3
      [] s.cmd = "view" -> 4
      [] s.cmd = "explicit" \/ (s.cmd = "alias" /\ ~Alias) -> 5
      [] s.cmd = "far" -> 6
      [] OTHER -> 1
Denied ==
    \/ s.event \in {"off","late"}
    \/ s.cmd \in {"missing","wrong","empty","internal","argument","above1","above2","above3"}
    \/ Target \notin s.selected
    \/ Alias /\ 5 \in s.selected
    \/ (~Flat /\ s.selected \cap (7..14) # {})
    \/ (Flat /\ 16 \in s.selected)
    \/ 15 \in s.selected \/ (1..5) \subseteq s.selected

\* Among admissible requests, file 6 crosses work, files 2 and 16 cross
\* apps. Opening only the store and nearby tools must reveal neither.
Far == 6 \in s.selected
Wide == Far \/ 2 \in s.selected \/ 16 \in s.selected
ExpectedCut == CASE Flat -> 0 [] Far -> 2 [] Wide -> 3 [] OTHER -> 4
WorkDir == IF Far THEN <<"work">> ELSE <<>>
AppsDir == WorkDir \o (IF Wide THEN <<"apps">> ELSE <<>>)
StoreDir == AppsDir \o <<"store">>
Wire(i) ==
    CASE Flat -> Copy[i]
      [] i = 1 -> StoreDir \o <<"main.mjs">>
      [] i = 2 -> WorkDir \o <<"lib","Core Kit","fee.mjs">>
      [] i = 3 -> AppsDir \o <<"other","report.py">>
      [] i = 4 -> StoreDir \o <<"src","view.py">>
      [] i = 5 -> StoreDir \o <<"project","main.mjs">>
      [] i = 6 -> <<"archive","total.ts">>
      [] i = 16 -> WorkDir \o <<"lib","duplicate.mjs">>
      [] OTHER -> <<>>
ExpectedDir ==
    CASE s.cmd = "copy" -> <<"project">>
      [] s.cmd = "feeCopy" -> <<"folder1">>
      [] Flat -> <<>>
      [] s.cmd = "fee" -> WorkDir \o <<"lib","Core Kit">>
      [] s.cmd = "side" -> AppsDir \o <<"other">>
      [] s.cmd = "view" -> StoreDir \o <<"src">>
      [] s.cmd = "far" -> <<"archive">>
      [] OTHER -> StoreDir
ExpectedBytes(i) == IF s.event = "same" /\ i \in {1,2} THEN Disk[i]+i ELSE Disk[i]
ExpectedImport ==
    CASE s.cmd = "main" /\ 2 \in s.selected -> ExpectedBytes(2)
      [] s.cmd \in {"fee","far"} /\ 1 \in s.selected -> ExpectedBytes(1)
      [] OTHER -> 0
Retired == s.event \in {"off","regrant"} \/ (s.event = "late" /\ s.pc \in {"dispatch","observe","done"})
Private ==
    /\ s.disk = Disk
    /\ s.draft = IF s.pc = "edit" \/ Retired THEN {}
                 ELSE {<<1,<<"project","main.mjs">>,11>>,<<2,<<"folder1","fee.mjs">>,22>>}
Fresh ==
    /\ (s.pc = "inspect" => s.opened = {})
    /\ (s.pc \in {"plan","dispatch","observe","done"} =>
        s.opened = IF s.event = "off" THEN {} ELSE s.selected)
Reject == Denied => ~s.run
Useful == End /\ ~Denied => s.run
Whole == IF s.run THEN {row[1] : row \in s.tree} = s.selected
                       /\ Cardinality(s.tree) = Cardinality(s.selected)
         ELSE s.tree = {}
Minimal == s.run => s.cut = ExpectedCut /\ s.keep = ~Flat
Binding == s.run => s.cwd = ExpectedDir /\ s.entry = Wire(Target)
OneLayout == s.run => \A row \in s.tree : row[2] = Wire(row[1])
Contents == s.run => \A row \in s.tree : row[3] = ExpectedBytes(row[1])
Imports == End => s.observed = IF s.run THEN ExpectedImport ELSE 0
=============================================================================
