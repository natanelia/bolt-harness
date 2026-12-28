----------------------------- MODULE Folder -----------------------------
EXTENDS Naturals, Sequences
VARIABLE s

\* Three eligible file slots in traversal order. Zero means absent.
\* A nonzero value denotes the complete bytes, containing one literal.
A == [root |-> 1, inode |-> 10, omitted |-> 1, files |-> <<41,7,0>>]
B == [A EXCEPT !.root = 2, !.inode = 20]
Initial(e) ==
    CASE e = "other" -> B
      [] e = "root" -> [A EXCEPT !.root = 3]
      [] e = "inode" -> [A EXCEPT !.inode = 11]
      [] e = "omitted" -> [A EXCEPT !.omitted = 2]
      [] e = "masked" -> [A EXCEPT !.files[1] = 42]
      [] e = "replace" -> [A EXCEPT !.files[1] = 43]
      [] e \in {"arrival","mixed"} -> [A EXCEPT !.files[2] = 43]
      [] e = "add" -> [A EXCEPT !.files[3] = 43]
      [] e = "remove" -> [A EXCEPT !.files[2] = 0]
      [] e = "unsafe" -> [A EXCEPT !.files[2] = 99]
      [] e \in {"side","between","beforeCheck","inCheck"} -> [A EXCEPT !.files[2] = 8]
      [] OTHER -> A

\* A proof is an abstract identity. The same tree can move to another path.
Proof(path,grant,t) == <<path,grant,t.root,t.inode,t.omitted,t.files>>
Local == s.client = "local"
Current == s.ticket # 0 /\ s.saved = s.ticket
Hits(files,q) == {i \in 1..3 : files[i] = q}
Here(t) == Proof(s.path,s.ticket,t)
Init ==
    \E c \in {"local","model"} :
       s = [client |-> c, pc |-> "start", event |-> "first", path |-> 1,
            ticket |-> 1, saved |-> 1, query |-> 43, draft |-> IF c = "local" THEN 1 ELSE 0, disk |-> A,
            refs |-> {}, prior |-> {}, walks |-> 0, head |-> 0, seen |-> A,
            hits |-> {}, ok |-> FALSE, result |-> {}, guarded |-> FALSE]

\* The terminal takes its one prior search even if this call fails. A
\* private workspace retains its pins. Check access before the first read.
Start ==
    /\ s.pc = "start"
    /\ LET enter == Current
       IN s' = [s EXCEPT !.pc = IF enter THEN "tail" ELSE "result",
                !.prior = s.refs, !.refs = IF Local THEN {} ELSE @,
                !.walks = IF enter THEN 1 ELSE 0, !.head = IF enter THEN s.disk.files[1] ELSE 0,
                !.disk.files[1] = IF s.event = "mixed" THEN 43 ELSE @,
                !.saved = IF s.event = "inRead" THEN 0 ELSE @]

\* Each read observes one stable file. In "mixed", a writer has just
\* changed file 1 and changes file 2 before the reader reaches it.
TailRead ==
    /\ s.pc = "tail"
    /\ LET now == [s.disk EXCEPT !.files[2] = IF s.event = "mixed" THEN 7 ELSE @]
           observed == [now EXCEPT !.files[1] = s.head]
           \* One edit of inode 10 to 43. The draft records its expected folder.
           overlay == ~Local /\ s.draft # 0 /\ observed.inode = 10
           view == IF overlay THEN [observed.files EXCEPT ![1] = 43] ELSE observed.files
           valid == Current /\ observed.files[2] # 99 /\ (~overlay \/ s.draft = s.path)
           reuse == Here(observed) \in s.prior
       IN s' = [s EXCEPT !.pc = IF ~valid THEN "result" ELSE IF reuse THEN "offer" ELSE "check",
                !.seen = observed, !.hits = Hits(view,s.query),
                !.disk = IF s.event \in {"between","after"} THEN Initial("arrival") ELSE now,
                !.saved = IF s.event \in {"beforeCheck","late"} THEN 0 ELSE @]

\* Proof::check runs an independent disk walk, including its own entry
\* and exit grant checks. No query or private overlay participates.
Check ==
    /\ s.pc = "check"
    /\ LET enter == Current
           finish == s.event # "inCheck"
           match == Here(s.disk) = Here(s.seen)
       IN s' = [s EXCEPT !.pc = IF enter /\ finish /\ match THEN "offer" ELSE "result",
                !.walks = IF enter THEN @ + 1 ELSE @,
                !.saved = IF finish THEN @ ELSE 0]

\* Local display needs a final permission check. Private::search cannot
\* supersede a different proof for a previously searched path.
Offer ==
    /\ s.pc = "offer"
    /\ LET proof == Here(s.seen)
           conflict == \E k \in s.refs : k[1] = s.path /\ k # proof
           accept == IF Local THEN Current ELSE ~conflict
       IN s' = [s EXCEPT !.ok = accept, !.result = IF accept THEN s.hits ELSE {},
                !.refs = IF accept THEN s.refs \cup {proof} ELSE @,
                !.pc = IF ~Local /\ accept THEN "guard" ELSE "result"]

\* Sample one later controller guard, keeping the disk stable during it.
\* In "otherChanged", the earlier, unqueried folder B now differs.
AtGuard(path) ==
    IF path = s.path THEN s.disk
    ELSE IF path = 1 THEN A
    ELSE IF s.event = "otherChanged" THEN [B EXCEPT !.files[2] = 8] ELSE B
Guard ==
    /\ s.pc = "guard"
    /\ LET allow == Current /\ \A k \in s.refs : k = Proof(k[1],s.ticket,AtGuard(k[1]))
       IN s' = [s EXCEPT !.pc = "result", !.guarded = allow]

\* Start with a successful zero-hit search. Try one continuation, plus
\* a return to A after searching B. "foreign" injects the old proof at
\* find's API boundary independently of the real session's renewal reset.
Events ==
    {"repeat","query","draft","other","root","inode","omitted","replace",
     "arrival","side","add","remove","mixed","after","unsafe","between",
     "denied","external","inRead","beforeCheck","inCheck","late"}
    \cup (IF Local THEN {"command","malformed","renew","foreign","move"}
          ELSE {"wrongPath","masked","newTask"})
Again ==
    /\ s.pc = "result" /\ s.event \in {"first","other"}
    /\ \E e \in (IF s.event = "first" THEN Events
                 ELSE IF Local THEN {"return"} ELSE {"return","otherChanged"}) :
        LET token == CASE e = "denied" -> 0 [] e \in {"renew","foreign"} -> 2 [] OTHER -> 1
            clear == e \in {"command","malformed","renew","newTask"}
        IN s' = [s EXCEPT !.pc = "start", !.event = e, !.disk = Initial(e),
                 !.path = IF e \in {"other","move"} THEN 2 ELSE 1,
                 !.ticket = token, !.saved = IF e = "external" THEN 2 ELSE token,
                 !.query = IF e \in {"query","unsafe","return","otherChanged"} THEN 41 ELSE 43,
                 !.draft = CASE e = "wrongPath" -> 2
                          [] e \in {"draft","masked","newTask"} -> 1
                          [] Local /\ token = 1 -> 1 [] OTHER -> 0,
                 !.refs = IF clear THEN {} ELSE @, !.prior = {}, !.walks = 0,
                 !.head = 0, !.seen = A, !.hits = {}, !.ok = FALSE, !.result = {}, !.guarded = FALSE]

Result == s.pc = "result"
End == Result /\ s.event \notin {"first","other"}
Next == Start \/ TailRead \/ Check \/ Offer \/ Guard \/ Again \/ (End /\ UNCHANGED s)
Spec == Init /\ [][Next]_s /\ WF_s(Next)
Terminates == <>End

\* Expectations by scenario, independent of proof comparison and matching.
Changed == {"masked","root","inode","omitted","replace","arrival","side","add","remove"}
NoAccess == s.event \in {"denied","external"}
Failed == NoAccess \/ s.event \in {"unsafe","between","inRead","beforeCheck","inCheck","wrongPath"}
          \/ (Local /\ s.event = "late") \/ (~Local /\ s.event \in Changed)
Cold == s.event \in Changed \cup {"first","other","command","malformed","renew","foreign",
                                 "move","newTask","between","inCheck"} \/ (Local /\ s.event = "return")
ExpectedHits ==
    CASE s.event \in {"query","replace","return","otherChanged"} -> {1}
      [] s.event \in {"draft","newTask"} /\ ~Local -> {1}
      [] s.event = "arrival" -> {2}
      [] s.event = "add" -> {3}
      [] OTHER -> {}

Access == NoAccess => s.walks = 0
Observed == Result /\ s.ok => s.seen = (IF s.event = "mixed" THEN A ELSE Initial(s.event))
Visits == Result /\ ~NoAccess => s.walks = (IF Cold THEN 2 ELSE 1)
Refusal == Result /\ Failed => ~s.ok /\ s.result = {}
Available == Result /\ ~Failed => s.ok
Answers == Result /\ s.ok => s.result = ExpectedHits
Retention == Result => s.refs =
    IF Local THEN (IF s.ok THEN {<<s.path,s.ticket,s.seen.root,s.seen.inode,s.seen.omitted,s.seen.files>>}
                   ELSE {})
    ELSE IF s.event \in {"other","return","otherChanged"}
         THEN {Proof(1,1,A),Proof(2,1,B)} ELSE {Proof(1,1,A)}
Rechecked == Result /\ ~Local => s.guarded =
    (s.ok /\ s.event \notin {"after","mixed","late","otherChanged"})
=============================================================================
