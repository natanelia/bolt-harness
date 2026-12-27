---------------------------- MODULE ChatMemory ----------------------------
EXTENDS Naturals, Sequences
\* Follow-up memory only. No shell, tool result cache or provider runs here.
VARIABLE m
Init == m = [pc |-> "start", kind |-> "start"]
MaxHints == 3

\* A token is an entire line including any terminator. Enumerate every pair
\* of zero through three rows over two symbols, including equal prefixes.
Rows == {<<>>,<<1>>,<<2>>,<<1,1>>,<<1,2>>,<<2,1>>,<<2,2>>,
         <<1,1,1>>,<<1,1,2>>,<<1,2,1>>,<<1,2,2>>,
         <<2,1,1>>,<<2,1,2>>,<<2,2,1>>,<<2,2,2>>}
Files ==
    /\ m.pc = "start"
    /\ \E old, newer \in Rows :
       LET eligible == Len(newer) > 0 /\ old # newer
       IN m' = [kind |-> "lines", pc |-> IF eligible THEN "scan" ELSE "end",
                old |-> old, after |-> newer, line |-> 0]
Walk ==
    /\ m.pc = "scan"
    /\ LET i == m.line+1
           changed == i > Len(m.old) \/ m.old[i] # m.after[i]
           stop == changed \/ i = Len(m.after)
       IN m' = [m EXCEPT !.line = i, !.pc = IF stop THEN "end" ELSE "scan"]

\* Each completed turn has a request and an outcome. Only ordinary answers
\* can carry reply prose. Only an installed candidate can emit saved lines.
Saved == {"verifiedSave","partialSave"}
Summary == {"private","liveAnswer","liveCommand"}
Results == Saved \cup Summary \cup {"answer","failed","partialPrivate","lateStop"}
General == {"ok","pending","longGoal","unsafeGoal"}
HintFaults == {"longPath","absent","mismatch"}
ReplyFaults == {"unsafeReply","emptyReply","longReply"}
Cases(t) == General \cup
    (CASE t = "answer" -> HintFaults \cup ReplyFaults \cup {"lineZero"}
       [] t \in Saved -> HintFaults \cup {"emptyFile","unchanged"}
       [] OTHER -> {})
Capture ==
    /\ m.pc = "start"
    /\ \E t \in Results : \E e \in Cases(t) :
       LET accepted == t \in {"answer","private","liveAnswer","liveCommand"} \cup Saved
           goal == IF e = "longGoal" THEN 4097 ELSE 4096
           path == IF e = "longPath" THEN 257 ELSE 256
           bytes == CASE e = "longReply" -> 769 [] e = "emptyReply" -> 0 [] OTHER -> 768
           store == accepted /\ goal <= 4096 /\ e \notin {"pending","unsafeGoal"}
           valid == store /\ path <= 256 /\ e \notin {"absent","mismatch"}
           cited == valid /\ t = "answer" /\ e # "lineZero"
           saved == valid /\ t \in Saved /\ e \notin {"emptyFile","unchanged"}
           reply == cited /\ bytes > 0 /\ bytes <= 768 /\ e # "unsafeReply"
       IN m' = [kind |-> "retain", pc |-> "end", outcome |-> t, fault |-> e,
                store |-> store, cited |-> cited, saved |-> saved, reply |-> reply,
                handle |-> FALSE]

\* Two requests. "A" and "S" have identical goal text. A was answered,
\* S saved a change. A failed task does not displace useful prior context.
History == {<<>>,<<"A">>,<<"B">>,<<"S">>,<<"A","B">>,<<"B","A">>,<<"S","B">>,<<"B","S">>}
Topic(t) == IF t = "S" THEN "A" ELSE t
Last(q) == q[Len(q)]
Repeat(q,goal) == Len(q) > 0 /\ Topic(Last(q)) = goal
Previous(q) == SubSeq(q,1,Len(q)-1)
Add(q,t) ==
    IF t = "failed" THEN q ELSE
    LET dedup == IF Repeat(q,Topic(t)) THEN Previous(q) ELSE q
        room == IF Len(dedup) = 2 THEN Tail(dedup) ELSE dedup
    IN Append(room,t)
Queue ==
    /\ m.pc = "start"
    /\ \E q \in History, t \in {"A","B","S","C","failed"} :
       m' = [kind |-> "queue", pc |-> "view", before |-> q, item |-> t,
             turns |-> Add(q,t), goal |-> "none", prior |-> <<>>]
View ==
    /\ m.pc = "view"
    /\ \E goal \in {"A","B","C"} :
       LET omit == Repeat(m.turns,goal) /\ Last(m.turns) # "S"
       IN m' = [m EXCEPT !.pc = "end", !.goal = goal,
                !.prior = IF omit THEN Previous(m.turns) ELSE m.turns]

\* Three independently retained locations. File 4 is a canary. It cannot be
\* backfilled when a retained line goes stale. Writable bits contribute to
\* the project revision. They are separate from the file's OS mode.
FileEvents == {"same","content","chmod","rename","absent","outside"}
Identity(i,e) == <<IF e = "rename" THEN i+4 ELSE i,
                    IF e = "chmod" THEN 600 ELSE 644,
                    IF e = "content" THEN 2 ELSE 1>>
Fresh(i,e) == e # "outside" /\ e # "absent" /\ Identity(i,e) = Identity(i,"same")
Project ==
    /\ m.pc = "start"
    /\ \E t \in {"answer","save"}, x,y,z \in FileEvents,
          other \in {"same","unrelated","access","live"} :
       /\ (other # "same" => x = "same" /\ y = "same" /\ z = "same")
       /\ LET flags == <<x,y,z,"same">>
              exact == other = "same" /\ flags = <<"same","same","same","same">>
              held == {i \in 1..4 : i <= MaxHints}
              visible == {i \in held : other # "live" /\ Fresh(i,flags[i])}
              cited == t = "answer"
          IN m' = [kind |-> "project", pc |-> "end", origin |-> t, change |-> other,
                   flags |-> flags, reply |-> cited /\ exact,
                   previous |-> IF cited THEN visible ELSE {},
                   installed |-> IF cited THEN {} ELSE visible]

\* Compare the record observed BEFORE approval with this terminal's grant.
\* 0 means absent. 1 is the existing generation. 2 and 3 are unique.
\* The state describes what can reach the next turn. A denied proposal
\* produces no envelope, without asserting the UI erased an editable draft.
Access == {"read","trusted","full"}
NewOwner == {"account","project","policy","tools","endpoint"}
Commands == Access \cup NewOwner \cup {"same","forget","untrust","peer","peerFull",
                                       "peerThenRead","restart","revoked"}
Observed(e) == CASE e \in NewOwner \cup {"revoked","untrust"} -> 0
                  [] e \in {"peer","peerFull","peerThenRead"} -> 2
                  [] OTHER -> 1
Granted(old,e) == CASE e \in {"untrust","revoked","peerFull"} -> 0
               [] old = "full" /\ e \in {"restart","peer"} -> 0
               [] e = "peerThenRead" -> 3
               [] e \in Access \cup NewOwner \cup {"peer"} -> 2
               [] OTHER -> 1
Bind ==
    /\ m.pc = "start"
    /\ \E old \in Access, e \in Commands, reuse \in BOOLEAN :
       LET local == IF e \in {"restart","untrust"} THEN 0 ELSE 1
           seen == Observed(e)
           generation == Granted(old,e)
           approved == generation > 0
           rights == CASE ~approved -> "none"
                        [] e \in Access -> e
                        [] e \in NewOwner \cup {"peerThenRead"} -> "read"
                        [] OTHER -> old
           reset == e = "forget" \/ local # seen \/ seen = 0 \/ ~approved
           live == old = "full" /\ rights = "full"
           carry == ~reset
           prefix == IF ~reuse \/ ~approved THEN 0 ELSE IF carry THEN 1 ELSE 2
           follow == reuse /\ old = "full" /\ e = "read"
       IN m' = [kind |-> "bind", pc |-> IF follow THEN "check" ELSE "end",
                old |-> old, event |-> e, reuse |-> reuse, grant |-> generation,
                rights |-> rights, prefix |-> prefix, projectTurn |-> carry,
                liveTurn |-> carry /\ live, query |-> "none", sent |-> FALSE,
                newHandle |-> FALSE, answer |-> FALSE, edit |-> FALSE]

\* Follow a saved turn and an intervening live turn through downgrade.
\* A matching old path, reply or guessed s1 cannot replace a fresh reference.
Check ==
    /\ m.pc = "check"
    /\ \E q \in {"guess","read","edit","noRefs","changedSource","changedGrant","lateGrant"} :
       LET sent == q \notin {"changedSource","changedGrant"}
           current == sent /\ q # "lateGrant"
           handle == current /\ q \in {"read","edit"}
       IN m' = [m EXCEPT !.pc = "end", !.query = q, !.sent = sent,
                !.newHandle = handle, !.answer = current /\ handle /\ q # "edit",
                !.edit = handle /\ q = "edit" /\ m.rights = "trusted"]

Terminal == m.pc = "end"
Next == Files \/ Walk \/ Capture \/ Queue \/ View \/ Project \/ Bind \/ Check
        \/ (Terminal /\ UNCHANGED m)
Spec == Init /\ [][Next]_m /\ WF_m(Next)
Terminates == <>Terminal

\* Independent checks for each cut.
Lines == m.kind = "lines"
Survivor == Lines =>
    /\ m.line <= Len(m.after)
    /\ (Terminal => (m.line = 0) = (m.after = <<>> \/ m.old = m.after))
Anchor == Lines /\ Terminal /\ m.line > 0 =>
    /\ \A j \in 1..(m.line-1) : j <= Len(m.old) /\ m.old[j] = m.after[j]
    /\ (m.line <= Len(m.old) /\ m.after[m.line] = m.old[m.line]
        => m.line = Len(m.after) /\ Len(m.old) > m.line)

Retain == m.kind = "retain"
Settled == Retain =>
    m.store = (m.outcome \in Saved \cup Summary \cup {"answer"}
               /\ m.fault \notin {"pending","longGoal","unsafeGoal"})
Cited == Retain => m.cited = (m.outcome = "answer" /\ m.fault \in ReplyFaults \cup {"ok"})
Installed == Retain => m.saved = (m.outcome \in Saved /\ m.fault = "ok")
Short == Retain => m.reply = (m.outcome = "answer" /\ m.fault = "ok")
NoHandles == Retain => ~m.handle

Window == m.kind = "queue"
Recent == Window =>
    /\ Len(m.turns) <= 2
    /\ (m.item = "failed" => m.turns = m.before)
    /\ (m.item # "failed" => Len(m.turns) > 0 /\ Last(m.turns) = m.item)
Replace == Window /\ m.item # "failed" =>
    CASE Len(m.before) = 0 -> m.turns = <<m.item>>
      [] Topic(Last(m.before)) # Topic(m.item) -> m.turns = <<Last(m.before),m.item>>
      [] Len(m.before) = 2 -> m.turns = <<Head(m.before),m.item>>
      [] OTHER -> m.turns = <<m.item>>
Omission == Window /\ Terminal =>
    LET skip == Len(m.turns) > 0 /\ Last(m.turns) = m.goal
    IN /\ Len(m.prior) + (IF skip THEN 1 ELSE 0) = Len(m.turns)
       /\ \A j \in 1..Len(m.prior) : m.prior[j] = m.turns[j]

Projected == m.kind = "project"
Visible == m.previous \cup m.installed
OnlyCurrent == Projected => \A i \in Visible : m.flags[i] = "same" /\ m.change # "live"
Preserved == Projected /\ m.change # "live" =>
    \A i \in 1..3 : m.flags[i] = "same" => i \in Visible
Three == Projected => Visible \subseteq 1..3
Classified == Projected =>
    /\ (m.origin = "save" => m.previous = {})
    /\ (m.origin = "answer" => m.installed = {})
Whole == Projected =>
    m.reply = (m.origin = "answer" /\ m.change = "same" /\ Visible = 1..3)

Bound == m.kind = "bind"
Denied == m.event \in {"untrust","revoked","peerFull"}
          \/ (m.old = "full" /\ m.event \in {"restart","peer"})
Continues == m.event \in Access \cup {"same"}
Authority == Bound =>
    /\ (m.grant = 0) = Denied
    /\ (m.rights = "none") = Denied
    /\ (m.event \in Access => m.rights = m.event /\ m.grant = 2)
    /\ (m.event \in {"same","forget"} => m.rights = m.old /\ m.grant = 1)
    /\ (m.event = "peerThenRead" => m.grant = 3 /\ m.rights = "read")
    /\ (m.event \in NewOwner => m.grant = 2 /\ m.rights = "read")
    /\ (m.event = "peer" /\ ~Denied => m.grant = 2 /\ m.rights = m.old)
    /\ (m.event = "restart" /\ ~Denied => m.grant = 1 /\ m.rights = m.old)
HistoryBound == Bound => m.projectTurn = Continues
Downgrade == Bound =>
    m.liveTurn = (m.old = "full" /\ m.event \in {"full","same"})
Namespace == Bound =>
    m.prefix = (IF Denied \/ ~m.reuse THEN 0 ELSE IF Continues THEN 1 ELSE 2)
Checked == Bound /\ m.query # "none"
CurrentGrant == Checked => m.sent = (m.query \in {"read","edit","guess","noRefs","lateGrant"})
FreshEvidence == Checked =>
    /\ m.answer = (m.query = "read")
    /\ m.newHandle = (m.query \in {"read","edit"})
ReadOnly == Checked => m.rights = "read" /\ ~m.edit /\ ~m.liveTurn /\ m.projectTurn
=============================================================================
