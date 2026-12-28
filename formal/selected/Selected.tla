----------------------------- MODULE Selected -----------------------------
EXTENDS Naturals, Sequences
VARIABLE x

\* The driver checks the pinned cut, an added guard and a relocated guard
\* after the intent journal flush. A later disk write remains possible.
PostJournal == FALSE
MovedPrepare == FALSE
Disk == <<10,20,30>>
Draft == <<11,0,31>>
Plans == {"pair","ask","alias","missing","invalid","range","wide",
          "aliasWide","stale","screen","capacity"}
Lost == {"revoke","shrink","renew","stop"}
Writes == {"editA","editB","editC"}
Good == {"pair","ask","alias"}
End == x.pc = "end"

\* Files A and C already have private edits. Only A and B are selected.
\* The active reference is valid, with no inherited span handles. A unit
\* of charged source is 1 KiB. The fixed prefix and cache namespace start at 1.
Init ==
    \E plan \in Plans :
      x = [pc |-> "restore", plan |-> plan, fault |-> "none", at |-> "none",
           host |-> IF plan = "stale" THEN <<10,20,35>> ELSE Disk,
           pin |-> <<10,0,30>>, copy |-> <<0,0,0>>, grant |-> 1, right |-> "s",
           stopped |-> FALSE, ops |-> <<>>, handles |-> {}, staged |-> <<>>,
           bytes |-> 0, group |-> <<>>, prompt |-> <<>>, editable |-> FALSE,
           last |-> <<>>, intent |-> FALSE, flight |-> <<>>, sent |-> <<>>,
           disclosed |-> <<>>, answered |-> FALSE, boundary |-> "none",
           previous |-> {}, draft |-> TRUE, scope |-> 1, prefix |-> 1,
           nextView |-> {}, nextKey |-> <<>>]

\* At most one external event. The work can be stopped, revoked or
\* granted again under the same letter. A write to B before its first
\* read defines the new input. A and C already have frozen preimages.
Interfere ==
    /\ x.plan = "pair" /\ x.fault = "none"
    /\ x.pc \in {"opening","first","second","prepare","authorize","intent",
                "journal","wire","answer"}
    /\ \E event \in (IF x.pc = "wire" THEN Writes ELSE Writes \cup Lost) :
       LET file == CASE event = "editA" -> 1 [] event = "editB" -> 2 [] OTHER -> 3
       IN x' = [x EXCEPT !.fault = event, !.at = x.pc,
                !.host = IF event \in Writes THEN [x.host EXCEPT ![file] = @ + 5] ELSE x.host,
                !.stopped = event = "stop",
                !.grant = CASE event = "revoke" -> 0 [] event \in {"shrink","renew"} -> 2 [] OTHER -> 1,
                !.right = IF event = "shrink" THEN "r" ELSE "s"]

Ticket == x.right = "s" /\ x.grant = 1 /\ ~x.stopped
Fresh == \A i \in 1..3 : x.pin[i] = 0 \/ x.pin[i] = x.host[i]
Restore ==
    /\ x.pc = "restore"
    /\ LET ok == Ticket /\ Fresh
       IN x' = [x EXCEPT !.copy = IF ok THEN Draft ELSE x.copy,
                !.ops = <<"restore">>, !.pc = IF ok THEN "parse" ELSE "end"]
Parse ==
    /\ x.pc = "parse"
    /\ x' = [x EXCEPT !.pc = IF x.plan = "invalid" THEN "end" ELSE "opening"]
Opening ==
    /\ x.pc = "opening"
    /\ x' = [x EXCEPT !.pc = IF Ticket /\ Fresh THEN "first" ELSE "end"]

\* The inspect gate checks authority on each call. Its first successful
\* result can be staged locally even if the second one fails.
First ==
    /\ x.pc = "first"
    /\ LET read == Ticket
       IN x' = [x EXCEPT !.ops = IF read THEN Append(x.ops,"A") ELSE x.ops,
                !.staged = IF read THEN <<x.copy[1]>> ELSE <<>>,
                !.bytes = IF ~read THEN 0 ELSE IF x.plan = "aliasWide" THEN 7 ELSE 6,
                !.handles = IF read THEN {1} ELSE {},
                !.pc = IF read THEN "second" ELSE "end"]

\* Exact raw duplicates are gone before the first read. A second
\* spelling of the same range can resolve to the very same handle.
Second ==
    /\ x.pc = "second"
    /\ LET allowed == Ticket
           present == allowed /\ x.plan # "missing"
           index == IF x.plan \in {"alias","aliasWide"} THEN 1 ELSE 2
           load == present /\ index = 2
           value == IF index = 1 THEN x.copy[1] ELSE x.host[2]
           add == present /\ index \notin x.handles
           size == IF x.plan \in {"wide","aliasWide"} THEN 7 ELSE 6
       IN x' = [x EXCEPT !.ops = IF allowed THEN Append(x.ops,"B") ELSE x.ops,
                !.pin[2] = IF load THEN x.host[2] ELSE 0,
                !.copy[2] = IF load THEN value ELSE 0,
                !.handles = IF present THEN x.handles \cup {index} ELSE x.handles,
                !.staged = IF add THEN Append(x.staged,value) ELSE x.staged,
                !.bytes = IF present THEN x.bytes + size ELSE x.bytes,
                !.pc = IF present THEN "collect" ELSE "end"]

\* A complete tool result can still be a short requested range. Charge
\* source bytes before deduplicating by span. Keep one whole observation.
Collect ==
    /\ x.pc = "collect"
    /\ LET exact == x.plan # "range"
           fits == x.bytes <= 12 /\ x.plan # "capacity"
           keep == exact /\ fits
       IN x' = [x EXCEPT !.group = IF keep THEN x.staged ELSE <<>>,
                !.pc = IF keep THEN "prepare" ELSE "end"]
Prepare ==
    /\ x.pc = "prepare"
    /\ LET enter == Ticket /\ (MovedPrepare \/ Fresh)
           project == enter /\ x.plan # "screen"
       IN x' = [x EXCEPT !.ops = IF enter THEN Append(x.ops,"context") ELSE x.ops,
                !.prompt = IF project THEN x.group ELSE <<>>,
                !.editable = project /\ x.plan # "ask",
                !.pc = IF project THEN "authorize" ELSE "end"]

\* Local authorization exchanges a nonce before the effect intent.
\* A cancellation while waiting can abort the handshake. Other changes
\* during it are observed at the next full guard.
Authorize ==
    /\ x.pc = "authorize"
    /\ x' = [x EXCEPT !.ops = Append(x.ops,"authorize"),
             !.pc = IF x.stopped THEN "end" ELSE "intent"]
Intent ==
    /\ x.pc = "intent"
    /\ LET commit == Ticket /\ Fresh
       IN x' = [x EXCEPT !.intent = commit,
                !.last = IF commit THEN x.host ELSE <<>>,
                !.pc = IF commit THEN "journal" ELSE "end"]

\* The local decision counter and timing start after append, even if
\* the final authority check refuses dispatch. No code was sent yet.
Dispatch ==
    /\ x.pc = "journal"
    /\ LET proceed == Ticket /\ (~PostJournal \/ Fresh)
       IN x' = [x EXCEPT !.ops = Append(x.ops,"local"),
                !.flight = IF proceed THEN x.prompt ELSE <<>>,
                !.pc = IF proceed THEN "wire" ELSE "end"]
Transfer ==
    /\ x.pc = "wire"
    /\ x' = [x EXCEPT !.sent = x.flight, !.disclosed = x.host, !.pc = "answer"]
Answer ==
    /\ x.pc = "answer"
    /\ LET accept == Ticket /\ Fresh
       IN x' = [x EXCEPT !.answered = accept,
                !.previous = IF accept THEN {"liveGoal"} ELSE {},
                !.pc = IF accept THEN "choice" ELSE "end"]

\* A fresh task never inherits span authority. Only a matching grant can
\* retain the live goal and draft. An explicit local switch can keep its
\* compatible cache namespace. An external regrant or /forget cannot.
Choice ==
    /\ x.pc = "choice"
    /\ \E event \in {"same","renew","narrow","external","base","forget"} :
       LET generation == IF event \in {"renew","narrow","external"} THEN 2 ELSE 1
           prune == generation # 1 \/ event \in {"base","forget"}
           clear == event \in {"external","forget"}
       IN x' = [x EXCEPT !.boundary = event, !.grant = generation,
                !.right = IF event = "narrow" THEN "r" ELSE x.right,
                !.draft = ~prune, !.previous = IF prune THEN {} ELSE x.previous,
                !.handles = {}, !.scope = IF clear THEN 2 ELSE x.scope,
                !.pc = "follow"]
Follow ==
    /\ x.pc = "follow"
    /\ LET prior == x.previous \cup (IF x.draft THEN {"draft"} ELSE {})
       IN x' = [x EXCEPT !.nextView = prior \cup x.handles,
                !.nextKey = <<x.prefix,x.scope>>, !.pc = "end"]

Next == Interfere \/ Restore \/ Parse \/ Opening \/ First \/ Second \/ Collect
        \/ Prepare \/ Authorize \/ Intent \/ Dispatch \/ Transfer \/ Answer
        \/ Choice \/ Follow \/ (End /\ UNCHANGED x)
Spec == Init /\ [][Next]_x /\ WF_x(Next)
Terminates == <>End

\* Independent postconditions on effects and observed trace prefixes.
ReadA == <<"restore","A">>
ReadBoth == <<"restore","A","B">>
Handshake == <<"restore","A","B","context","authorize">>
Call == Append(Handshake,"local")
Expected == IF x.plan = "alias" THEN <<11>> ELSE <<11,x.pin[2]>>
Prior == x.at \in {"opening","first","second","prepare","authorize","intent"}
Hostile == x.fault \in Lost
NoFallback == x.plan = "stale" => x.copy = <<0,0,0>> /\ x.pc \in {"restore","end"}
Parsed == x.plan = "invalid" => Len(x.ops) <= 1
OpeningGate == x.at = "opening" /\ x.fault \in {"editA","editC"} => Len(x.ops) = 1
PerRead == Hostile =>
    /\ (x.at \in {"opening","first"} => Len(x.ops) <= 1)
    /\ (x.at = "second" => Len(x.ops) = 2)
LocalOnly == x.plan = "missing" =>
    /\ x.group = <<>> /\ x.prompt = <<>> /\ ~x.intent
    /\ (End => x.ops = ReadBoth /\ x.staged = <<11>>)
Attempts == End /\ x.plan \in {"range","wide","aliasWide","capacity"} => x.ops = ReadBoth
Limits == x.plan \in {"range","wide","aliasWide","capacity"} => x.group = <<>>
Whole == x.group # <<>> =>
    /\ x.group = Expected /\ x.group[1] = 11
    /\ (x.plan # "alias" => x.group[2] \in {20,25})
Projection == x.prompt # <<>> =>
    /\ x.plan \in Good /\ x.prompt = Expected
    /\ x.editable = (x.plan # "ask")
PrepareGate == x.at = "prepare" /\ x.fault # "none" => Len(x.ops) = 3
IntentGate == x.intent =>
    /\ ~Prior \/ (x.fault = "editB" /\ x.at \in {"opening","first","second"})
    /\ x.last[1] = 10 /\ x.last[3] = 30
    /\ (x.plan # "alias" => x.last[2] = x.pin[2])
Order == x.sent # <<>> => x.intent /\ x.ops = Call /\ x.sent = Expected
Authority == x.flight # <<>> => ~Hostile \/ x.at = "answer"
CurrentAnswer == x.answered =>
    /\ x.host[1] = 10 /\ x.host[3] = 30
    /\ (x.plan # "alias" => x.host[2] = x.pin[2])
    /\ x.fault \notin Lost
Usable == End /\ x.plan \in Good /\ x.fault = "none" => x.answered /\ x.sent = Expected
NewGrant == x.boundary # "none" =>
    /\ (x.grant = 2) = (x.boundary \in {"renew","narrow","external"})
    /\ (x.right = "r") = (x.boundary = "narrow")
NoCarry == End /\ x.boundary # "none" =>
    /\ x.nextView = (IF x.boundary = "same" THEN {"draft","liveGoal"} ELSE {})
    /\ x.handles = {}
Cache == End /\ x.boundary # "none" =>
    x.nextKey = (IF x.boundary \in {"external","forget"} THEN <<1,2>> ELSE <<1,1>>)
Quiet == x.boundary # "none" => x.ops = Call

\* The moved guard can admit local projection, but cannot send stale bytes.
PrepareGrant == x.at = "prepare" /\ Hostile => Len(x.ops) = 3
EarlyRefusal == x.at = "prepare" /\ x.fault \in Writes =>
    ~x.intent /\ x.flight = <<>> /\ x.sent = <<>>
PostGuard == x.at = "journal" /\ x.fault \in Writes => x.flight = <<>>
LateAtJournal == End /\ x.at = "journal" /\ x.fault = "editA" /\ x.ops = Call
    /\ x.last = Disk /\ x.disclosed = <<15,20,30>> /\ x.sent = <<11,20>> /\ ~x.answered
AfterLastCheck == End /\ x.at = "wire" /\ x.fault = "editA" /\ x.ops = Call
    /\ x.last = Disk /\ x.disclosed = <<15,20,30>> /\ x.sent = <<11,20>> /\ ~x.answered
=============================================================================
