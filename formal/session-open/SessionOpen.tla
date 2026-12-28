--------------------------- MODULE SessionOpen ---------------------------
EXTENDS Naturals, Sequences
VARIABLE s

\* 1 and 2 are visible checkpoints. 2 is empty. 3 is the original chat.
\* 4 belongs to another project, 5 to a different policy, 6 has a pending
\* effect, 7 is damaged, 8 is absent, 9 is newly allocated. 0 is detached.
\* The three axes are operation, typed reference and intervening event.
Cases ==
    {<<op,arg,e>> : op \in {"open","view"}, arg \in {"1","2","A"},
                     e \in {"still","reorder","relist","append"}}
    \cup {<<"open","1",e>> : e \in {"busyFirst","listProject","listPolicy",
                                  "listFlush","forget","project","read","retain"}}
    \cup {<<"open","2","short">>, <<"open","A","listFlush">>,
           <<"open","B","still">>, <<"open","A","detached">>}
    \cup {<<op,arg,"still">> : op \in {"open","view"},
            arg \in {"0","01","+1","3","prefix","active","foreign","obsolete","pending","bad","lost"}}
    \cup {<<op,"1",e>> : op \in {"open","view"},
            e \in {"files","test","pins","glob","witness","follow","copied","swapped",
                   "revoked","missing","busy","unsettled","receipt","lateRoot","latePolicy","stop","flush"}}
    \cup {<<op,"-",e>> : op \in {"new","close"},
                     e \in {"still","detached","files","glob","witness","stop","flush"}}
    \cup {<<"new","-",e>> : e \in {"lateRoot","latePolicy","retain","disk"}}

\* Compare the checks at 89dabec with the revised order at 0a558b0.
Historical == FALSE
Op == s.case[1]
Arg == s.case[2]
Event == s.case[3]
Held == {"editor","draft","turns","hints","scan","folder","cursor","review","totals","learning"}
Before(e) ==
    LET forget == e \in {"forget","project"}
    IN [id |-> IF e \in {"detached","project"} THEN 0 ELSE 3,
        last |-> IF forget THEN 0 ELSE 31,
        permission |-> IF e = "project" THEN 0 ELSE 3,
        grant |-> IF e = "project" THEN 0 ELSE 42,
        cache |-> IF forget THEN 0 ELSE 8, pref |-> ~forget,
        memory |-> IF forget THEN {} ELSE Held]
Init ==
    \E c \in Cases :
        s = [pc |-> "list", case |-> c, chat |-> Before(c[3]), page |-> <<2,1>>,
             shown |-> <<>>, buffer |-> <<>>, order |-> <<1,2>>, target |-> 99,
             root |-> 1, policy |-> 1, loaded |-> FALSE, created |-> FALSE,
             task |-> 0, ready |-> FALSE, ack |-> FALSE, switched |-> FALSE, ops |-> {}]

\* Stage rows privately, skipping inaccessible checkpoints. A failed
\* refresh discards both the previous mapping and the partial list.
Owner(i) == IF i = 4 THEN 2 ELSE 1
Rule(i) == IF i = 5 THEN 2 ELSE 1
Row(i) ==
    IF Owner(i) = 1 /\ Rule(i) = 1 /\ i # 6 /\ i # 7 /\ ~(Event = "busyFirst" /\ i = 1)
    THEN <<i>> ELSE <<>>
List ==
    /\ s.pc = "list"
    /\ LET order == IF Event = "relist" THEN <<2,1>> ELSE s.order
           rows == Row(4) \o Row(5) \o Row(order[1]) \o Row(6) \o Row(7) \o Row(order[2])
           page == IF Event = "short" THEN SubSeq(rows,1,1) ELSE rows
       IN s' = [s EXCEPT !.pc = "show", !.buffer = page, !.page = <<>>,
                !.order = order, !.ops = {"list"}]
Show ==
    /\ s.pc = "show"
    /\ LET ok == Event # "listProject" /\ Event # "listPolicy" /\ Event # "listFlush"
           order == IF Event = "reorder" THEN <<2,1>> ELSE s.order
       IN s' = [s EXCEPT !.pc = "pick", !.shown = IF ok THEN s.buffer ELSE <<>>,
                !.page = IF ok THEN s.buffer ELSE s.page, !.order = order]

\* An ordinal always resolves against the delivered page. A complete ID
\* works even without that page. A project change or /forget clears rows.
Pick ==
    /\ s.pc = "pick"
    /\ LET page == IF Event \in {"forget","project"} THEN <<>> ELSE s.page
           row == CASE Arg = "1" -> 1 [] Arg = "2" -> 2 [] OTHER -> 0
           id == CASE Op = "close" -> 0 [] Op = "new" -> 9
                   [] row > 0 /\ row <= Len(page) -> page[row]
                   [] Arg = "A" -> 1 [] Arg = "B" -> 2 [] Arg = "active" -> 3
                   [] Arg = "foreign" -> 4 [] Arg = "obsolete" -> 5
                   [] Arg = "pending" -> 6 [] Arg = "bad" -> 7 [] Arg = "lost" -> 8
                   [] OTHER -> 99
       IN s' = [s EXCEPT !.pc = "load", !.target = id, !.page = page,
                !.root = IF Event \in {"swapped","project"} THEN 2 ELSE 1,
                !.policy = IF Event = "revoked" THEN 2 ELSE 1]

\* The selection guards apply to switching, not to looking at history.
\* Creating a checkpoint writes an empty file before terminal confirmation.
Load ==
    /\ s.pc = "load"
    /\ LET id == s.target
           clear == Event \notin {"files","test","pins","glob","witness","follow"}
           allowed == Op = "view" \/ (id # s.chat.id /\ clear)
           rights == Event # "read" /\ (Op = "view" \/ Event # "retain")
           exists == id # 7 /\ id # 8 /\ Event \notin {"disk","copied","missing","busy"}
           bound == Owner(id) = s.root /\ Rule(id) = s.policy
           load == id # 99 /\ allowed /\ (Op = "close" \/ (rights /\ exists /\ bound))
           create == load /\ Op = "new"
           ops == IF create THEN {"empty"} ELSE IF load /\ Op # "close" THEN {"load"} ELSE {}
       IN s' = [s EXCEPT !.pc = "prior", !.loaded = load, !.created = create, !.ops = @ \cup ops]

\* A newer valid task under the chosen ID supersedes the page's old
\* reference. Reading the prior journal can span a project or policy change.
Prior ==
    /\ s.pc = "prior"
    /\ LET id == s.target
           last == CASE id = 1 -> IF Event = "append" THEN 12 ELSE 11
                     [] id = 3 -> 31 [] OTHER -> 0
           good == id # 6 /\ Event # "unsettled" /\ Event # "receipt"
           root == IF Event = "lateRoot" THEN 2 ELSE s.root
           policy == IF Event = "latePolicy" THEN 2 ELSE s.policy
           repeat == ~Historical \/ Op = "view"
           current == ~repeat \/ (Owner(id) = root /\ Rule(id) = policy)
           ready == s.loaded /\ good /\ current /\ Event # "stop"
           ops == IF s.loaded /\ last # 0 THEN {"prior"} ELSE {}
       IN s' = [s EXCEPT !.pc = "report", !.root = root, !.policy = policy,
                !.ready = ready, !.task = IF ready THEN last ELSE 0, !.ops = @ \cup ops]

Report ==
    /\ s.pc = "report"
    /\ s' = [s EXCEPT !.pc = "commit", !.ack = s.ready /\ Event # "flush",
                        !.ops = @ \cup (IF s.ready THEN {"report"} ELSE {})]
Commit ==
    /\ s.pc = "commit"
    /\ LET apply == s.ready /\ Op # "view" /\ (Historical \/ s.ack)
           next == [id |-> s.target, last |-> s.task, permission |-> 0, grant |-> 0,
                    cache |-> 0, pref |-> FALSE, memory |-> {}]
       IN s' = [s EXCEPT !.pc = "done", !.switched = apply,
                 !.chat = IF apply THEN next ELSE @, !.page = IF apply THEN <<>> ELSE @]

End == s.pc = "done"
Next == List \/ Show \/ Pick \/ Load \/ Prior \/ Report \/ Commit \/ (End /\ UNCHANGED s)
Spec == Init /\ [][Next]_s /\ WF_s(Next)
Terminates == <>End

\* Independent fixture table. The expected ID comes only from the page the
\* user saw, never from the current order or the implementation's lookup.
ExpectedRows ==
    CASE Event \in {"listProject","listPolicy","listFlush"} -> <<>>
      [] Event = "busyFirst" -> <<2>>
      [] Event = "short" -> <<1>>
      [] Event = "relist" -> <<2,1>>
      [] OTHER -> <<1,2>>
Remembered == IF Event \in {"forget","project"} THEN <<>> ELSE ExpectedRows
Chosen ==
    CASE Op = "new" -> 9 [] Op = "close" -> 0
      [] Arg = "1" /\ Len(Remembered) > 0 -> Remembered[1]
      [] Arg = "2" /\ Len(Remembered) = 2 -> Remembered[2]
      [] Arg = "A" -> 1 [] Arg = "B" -> 2 [] Arg = "active" -> 3
      [] Arg = "foreign" -> 4 [] Arg = "obsolete" -> 5 [] Arg = "pending" -> 6
      [] Arg = "bad" -> 7 [] Arg = "lost" -> 8 [] OTHER -> 99
Eligible ==
    /\ Chosen \in {0,1,2,3,6,9}
    /\ ~(Op = "open" /\ Chosen = 3)
    /\ ~(Op = "close" /\ Event = "detached")
    /\ (Op = "view" \/ Event \notin {"files","test","pins","glob","witness","follow"})
    /\ Event \notin {"read","retain","swapped","revoked","disk","missing","busy","copied"}
Current == Eligible /\ Chosen # 6 /\
    Event \notin {"unsettled","receipt","lateRoot","latePolicy","stop"}
Success == Current /\ Event # "flush"
Switch == Success /\ Op # "view"
Latest == CASE Chosen = 1 /\ Event = "append" -> 12 [] Chosen = 1 -> 11
            [] Chosen = 3 -> 31 [] OTHER -> 0

Page == s.pc = "pick" => s.shown = ExpectedRows /\ s.page = ExpectedRows
Reference == s.pc = "load" => s.target = Chosen /\ s.page = Remembered
Scope == s.pc = "prior" => s.loaded = Eligible
Valid == s.pc = "report" => s.ready = Current
NoFalseSuccess == End => s.ack = Success
Unchanged == End /\ (~s.ack \/ Op = "view") =>
    ~s.switched /\ s.chat = Before(Event) /\ s.page = Remembered
Attached == End /\ Switch => s.switched /\ s.chat.id = Chosen /\
    s.chat.last = Latest /\ s.page = <<>>
NoRights == End /\ s.switched => s.chat.permission = 0 /\ s.chat.grant = 0
Cold == End /\ s.switched => s.chat.cache = 0 /\ ~s.chat.pref /\ s.chat.memory = {}
Quiet == s.ops \subseteq {"list","load","empty","prior","report"}
Creation == End => s.created = (Op = "new" /\ Eligible) /\ ("empty" \in s.ops) = s.created
=============================================================================
