----------------------------- MODULE Learning -----------------------------
EXTENDS Naturals
\* Seven finite protocol cuts. No user bytes, endpoint, command or real journal.
VARIABLE b
Init == b = [kind |-> "start", pc |-> "start"]
Opening == {"ranges","search"}
LifetimeMs == 1800000
InTime(t) == t >= 1 /\ t - 1 < LifetimeMs
Flag(x) == IF x THEN 1 ELSE 0

\* Existing chat, with a selector plus coaching history unless explicitly off.
\* The old provider prefix is separate. A deliberate local grant replacement
\* preserves the prefix. Every change of generation clears all learner state.
External == {"revoke","regrant","account","model","route","schema","project","policy"}
Commands == External \cup {"status","auto","off","reset","forget","help","reject",
                           "revise","renew","permissions","hook","advice","restart"}
Manage ==
    /\ b.pc = "start"
    /\ \E before \in BOOLEAN, op \in Commands :
       LET clear == op \in External \/ op \in {"forget","restart"}
           generation == op \in {"permissions","renew"} \/ (clear /\ op # "forget")
           erase == generation \/ op \in {"off","reset","forget","help","reject","revise"}
           enabled == op = "auto" \/ op = "restart" \/ (before /\ op # "off")
       IN b' = [kind |-> "command", pc |-> "end", op |-> op, before |-> before,
                enabled |-> enabled, kept |-> before /\ ~erase, prefix |-> ~clear,
                oldGrant |-> ~generation, elevated |-> FALSE]

\* Every attempt and every cache count must be present. A reported zero
\* contributes zero. Missing metadata prevents credit on either arm.
Covered(d,a,r,c,i,o) == a = d /\ r = d /\ c = d /\ i > 0 /\ o > 0
Measure(d,i,o,c,p) == [decisions |-> d, total |-> i+o, uncached |-> i+o-c, bytes |-> p]
Reports ==
    /\ b.pc = "start"
    /\ \E d \in 1..4 : \E a \in {d,d+1}, r \in 0..d : \E c \in 0..r,
          i \in {0,8}, o \in {0,2}, hits \in {0,4,8} :
       /\ hits <= i /\ (c = 0 => hits = 0)
       /\ LET ok == Covered(d,a,r,c,i,o)
          IN b' = [kind |-> "reports", pc |-> "end", decisions |-> d, attempts |-> a,
                   reports |-> r, cacheReports |-> c, input |-> i, output |-> o, hits |-> hits,
                   known |-> ok, usage |-> IF ok THEN Measure(d,i,o,hits,60) ELSE Measure(d,0,0,0,0)]

\* A settled, cited read-only receipt. Faults are isolated.
\* Observe enumerates every count around the inclusive training bounds.
CleanFaults == {"notAnswered","empty","problems","pending","invalid","edit",
                "repeated","help","coached","noInventory"}
CoverageFaults == {"attempts","lostUsage","unknownCache","noInput","noOutput"}
ShapeFaults == {"reversed","oldSpan","wrongCitation","zeroBytes","tooLarge",
                "overlap","tooLong","extraLookup","notRange"}
SearchFaults == {"notNamed","secondName","escaped","invalidName","longName",
                 "differentLiteral","staleHit","otherInputs","perFile",
                 "noHit","twoHits","selfOverlap","missingLine","multiLine"}
Clean(e) ==
    /\ e \notin CleanFaults
    /\ Covered(2, IF e = "attempts" THEN 3 ELSE 2, IF e = "lostUsage" THEN 1 ELSE 2,
                IF e = "unknownCache" THEN 1 ELSE 2, IF e = "noInput" THEN 0 ELSE 8,
                IF e = "noOutput" THEN 0 ELSE 2)
ExactRanges(e,a) ==
    LET bytes == CASE e = "zeroBytes" -> 0 [] e = "tooLarge" -> 4097
                      [] a = "search" -> 1024 [] OTHER -> 4096
        lines == CASE e = "tooLong" -> 101 [] a = "search" -> 1 [] OTHER -> 100
    IN /\ e \notin {"reversed","oldSpan","wrongCitation","overlap","extraLookup","notRange"}
       /\ bytes > 0 /\ bytes <= 4096 /\ lines <= 100
ExactLiteral(e) ==
    LET count == CASE e = "noHit" -> 0 [] e = "twoHits" -> 2 [] OTHER -> 1
    IN /\ e \notin {"notNamed","secondName","escaped","invalidName","longName"}
       /\ e \notin {"differentLiteral","staleHit","otherInputs","perFile"}
       /\ count = 1 /\ e \notin {"selfOverlap","missingLine","multiLine"}
Learnable(n,d) == d >= 2 /\ d <= 1 + n
Observe ==
    /\ b.pc = "start"
    /\ \E a \in Opening, n \in 0..4, d \in 1..5,
          e \in {"ok"} \cup CleanFaults \cup CoverageFaults \cup ShapeFaults \cup SearchFaults :
       /\ e = "ok" \/ (n = 1 /\ d = 2 /\ (a = "search") = (e \in SearchFaults))
       /\ a # "search" \/ n = 1
       /\ LET valid == Clean(e) /\ n \in 1..3 /\ ExactRanges(e,a)
                       /\ (a # "search" \/ ExactLiteral(e))
              qualify == valid /\ Learnable(n,d)
          IN b' = [kind |-> "observe", pc |-> "end", action |-> a,
                   n |-> n, decisions |-> d, fault |-> e,
                   store |-> IF qualify THEN a ELSE "none", raw |-> FALSE]

\* Observing a new exact question can replace the single example. Ineligible
\* turns consume lifetime too. An abandoned Read or Control must retire first.
Context == {"prior","focus","queries","session","follow","candidate","patch","from","fork"}
Excluded == {"partial","manual","write","frozen","live","parent","addons","pins","recipe"}
NotReady == {"retired","missing","unfinishedRead","unfinishedControl"}
TimeFaults == {"backward","expired","turns","source"}
TurnCases == Context \cup Excluded \cup NotReady \cup TimeFaults \cup {"plain","other","off"}
Choose ==
    /\ b.pc = "start"
    /\ \E a \in Opening, wins \in {2,3}, e \in TurnCases :
       LET now == CASE e = "backward" -> 0 [] e = "expired" -> LifetimeMs+1 [] OTHER -> LifetimeMs
           used == IF e = "turns" THEN 12 ELSE 11
           retain == e # "off" /\ e # "source" /\ InTime(now) /\ used < 12
           skip == e = "off" \/ e \in Context \/ e \in Excluded
           trial == CASE skip -> "skip"
                      [] ~retain \/ e = "other" -> "observe"
                      [] e \in NotReady -> "skip"
                      [] wins >= 3 -> "control"
                      [] OTHER -> a
       IN b' = [kind |-> "choose", pc |-> "end", action |-> a, wins |-> wins,
                event |-> e, trial |-> trial, turns |-> IF retain THEN used+1 ELSE 0]

\* A selected shortcut starts with no current evidence or request. At each
\* barrier the environment can invalidate the operation. Replay of the saved
\* answer, a scoped shortcut for a whole search and extra requests are wrong.
Stops == {"revoke","replace","account","policy","source","budget"}
Begin ==
    /\ b.pc = "start"
    /\ \E a \in Opening :
       b' = [kind |-> "run", pc |-> "open", action |-> a, fault |-> "none", at |-> "none",
             rights |-> "read", opened |-> "none", query |-> "none", full |-> FALSE, fresh |-> FALSE,
             calls |-> 0, pending |-> FALSE, result |-> "none",
             recorded |-> FALSE, shown |-> FALSE, kept |-> FALSE]
Guard(e,next) == [b EXCEPT !.pc = IF e = "ok" THEN next ELSE "end",
                           !.fault = e, !.at = b.pc]
Inspect ==
    /\ b.pc = "open"
    /\ \E e \in Stops \cup {"ok","failedRead"} :
       LET allowed == e = "ok"
           lookup == IF allowed THEN b.action ELSE "none"
       IN b' = [Guard(e,"send") EXCEPT !.opened = lookup,
                !.query = IF lookup = "search" THEN "goal" ELSE "none",
                !.full = lookup = "search", !.fresh = allowed]
Send ==
    /\ b.pc = "send"
    /\ \E e \in Stops \cup {"ok","noIntent"} :
       LET paid == e = "ok" /\ b.fresh
       IN b' = [Guard(e,"reply") EXCEPT !.calls = Flag(paid), !.pending = paid]
Reply ==
    /\ b.pc = "reply"
    /\ \E e \in Stops \cup {"ok","lost","staleRef","uncited","different"} :
       LET valid == e \in {"ok","different"} /\ b.fresh
           step == IF valid THEN "ok" ELSE e
       IN b' = [Guard(step,"prepare") EXCEPT !.fault = e, !.pending = e = "lost",
                !.result = IF valid THEN e ELSE "none"]
Journal ==
    /\ b.pc \in {"prepare","sync"}
    /\ \E e \in Stops \cup {"ok","io"} :
       LET first == b.pc = "prepare"
           valid == e = "ok"
           done == ~first /\ valid
       IN b' = [Guard(IF valid THEN "ok" ELSE e,IF first THEN "sync" ELSE "ui") EXCEPT
                !.fault = e,
                !.recorded = done, !.kept = done /\ b.result = "ok"]
Render ==
    /\ b.pc = "ui"
    /\ \E e \in {"ok","revoke","replace","policy"} :
       b' = [Guard(e,"end") EXCEPT !.shown = e = "ok" /\ b.recorded]

\* Two-range routine. First three shortcuts compare to the observation,
\* subsequent ones compare to the latest successful control. A branch at
\* each of the first three boundary points can terminate the experiment.
Initial == Measure(3,100,20,50,100)
Control == Measure(2,80,10,40,75)
Costs(e) == Measure(IF e = "extra" THEN 2 ELSE 1,
                    IF e = "tokens" THEN 80 ELSE 60, 10,
                    CASE e = "tokens" -> 40 [] e = "uncached" -> 10 [] OTHER -> 20,
                    IF e = "bytes" THEN 75 ELSE 60)
Challenge(e) == CASE e = "cheap" -> Measure(1,60,10,20,60)
                  [] e = "expensive" -> Measure(4,140,30,80,130)
                  [] OTHER -> Control
SameFaults == {"different","citation","targets","newSource","interrupt","newKind"}
Failures == SameFaults \cup {"unknownCache","lostUsage","pending","repeated","help"}
Trials(t) == CASE t = 3 -> Failures \cup {"cheap","expensive"}
               [] t = 0 -> Failures \cup {"extra"}
               [] t = 4 -> {"tokens","uncached","bytes"}
               [] OTHER -> {}
StartCycle ==
    /\ b.pc = "start"
    /\ b' = [kind |-> "cycle", pc |-> "repeat", last |-> "initial", fault |-> "none",
             old |-> Initial, turns |-> 0, wins |-> 0, controls |-> 0, retired |-> FALSE,
             decisions |-> 0, tokens |-> 0]
Repeat ==
    /\ b.pc = "repeat"
    /\ \E e \in Trials(b.turns) \cup {"ok"} :
       LET blind == b.wins >= 3
           current == IF blind THEN Challenge(e) ELSE Costs(e)
           fewer == current.decisions = 1 /\ current.total < b.old.total
                     /\ current.uncached <= b.old.uncached /\ current.bytes < b.old.bytes
           agreed == Clean(e) /\ e \notin SameFaults
           pass == agreed /\ (IF blind THEN Learnable(2,current.decisions) ELSE fewer)
           saved == pass /\ ~blind
           update == pass /\ blind
       IN b' = [b EXCEPT !.pc = IF pass /\ b.turns < 11 THEN "repeat" ELSE "end",
                !.last = IF blind THEN "control" ELSE "trial", !.fault = e,
                !.turns = b.turns+1, !.controls = b.controls + Flag(blind),
                !.wins = IF update THEN 0 ELSE b.wins + Flag(saved),
                !.retired = ~pass, !.old = IF update THEN current ELSE b.old,
                !.decisions = IF saved THEN b.decisions + b.old.decisions-1 ELSE b.decisions,
                !.tokens = IF saved THEN b.tokens + b.old.total-current.total ELSE b.tokens]

\* Generic recovery feedback carries only a timestamp per family. It can
\* survive a revision change. It cannot carry any old span or create a turn.
NoSignal == {"off","host","addon","manual","failed","priorHint","noHelp","pending","lostUsage"}
FirstTask == {"ok"} \cup NoSignal
LaterTask == {"plain","newSource","otherFamily","expired","backward","noShape",
              "tight","alreadyEdited","reset","regrant","off","otherTrigger"}
Feedback ==
    /\ b.pc = "start"
    /\ \E origin \in FirstTask, later \in LaterTask :
       LET trained == origin \notin {"off","host","addon","manual","failed"}
                      /\ origin \notin {"priorHint","noHelp","pending","lostUsage"}
           present == trained /\ later \notin {"reset","regrant","off"}
           take == present /\ later # "otherFamily"
           now == CASE later = "expired" -> LifetimeMs+1 [] later = "backward" -> 0 [] OTHER -> LifetimeMs
           offer == take /\ InTime(now)
           room == later \notin {"tight","noShape","alreadyEdited","otherTrigger"}
           hint == offer /\ room
       IN b' = [kind |-> "feedback", pc |-> "end", origin |-> origin, later |-> later,
                retained |-> present /\ ~take, offer |-> offer,
                text |-> IF hint THEN "current" ELSE "none", extra |-> 0]

Terminal == b.pc = "end"
Next == Manage \/ Reports \/ Observe \/ Choose \/ Begin \/ Inspect \/ Send \/ Reply
        \/ Journal \/ Render \/ StartCycle \/ Repeat \/ Feedback \/ (Terminal /\ UNCHANGED b)
Spec == Init /\ [][Next]_b /\ WF_b(Next)
Terminates == <>Terminal

\* Reference conditions are independent of the action used to create the state.
Cmd == b.kind = "command"
Switches == Cmd => b.enabled =
    (IF b.op \in {"auto","restart"} THEN TRUE ELSE IF b.op = "off" THEN FALSE ELSE b.before)
Erase == Cmd => b.kept = (b.before /\ b.op \in {"status","auto","hook","advice"})
Generation == Cmd =>
    /\ b.oldGrant = (b.op \notin External \cup {"permissions","renew","restart"})
    /\ ~b.elevated
Prefix == Cmd => b.prefix = (b.op \notin External \cup {"forget","restart"})

CompleteReports == b.kind = "reports" =>
    b.known = (b.attempts = b.cacheReports /\ b.reports = b.decisions
               /\ b.input = 8 /\ b.output = 2)
Usage == b.kind = "reports" =>
    /\ (b.known => b.usage.total = 10 /\ b.usage.uncached = (8-b.hits) + 2)
    /\ (~b.known => b.usage.total = 0 /\ b.usage.uncached = 0)

Observation == b.kind = "observe"
Stored == b.store # "none"
Receipt == Observation /\ Stored => b.fault \notin CleanFaults \cup CoverageFaults
Ranges == Observation /\ Stored => b.fault \notin ShapeFaults /\ b.n > 0 /\ b.n < 4
Literal == Observation /\ Stored /\ b.action = "search" =>
    b.fault \notin SearchFaults /\ b.store = "search" /\ b.n = 1
Effort == Observation /\ Stored => b.decisions \in 2..(b.n+1)
Completeness == Observation /\ b.fault = "ok" /\ b.n \in 1..3 /\ b.decisions \in 2..(b.n+1) =>
    b.store = b.action
Minimized == Observation => ~b.raw

Choice == b.kind = "choose"
Scope == Choice /\ b.event \in Context \cup Excluded \cup NotReady \cup {"off"} =>
    b.trial = "skip"
Expiry == Choice =>
    /\ b.turns = (IF b.event \in TimeFaults \cup {"off"} THEN 0 ELSE 12)
    /\ (b.event \in TimeFaults \cup {"other"} => b.trial = "observe")
Selection == Choice /\ b.event = "plain" =>
    b.trial = (IF b.wins = 3 THEN "control" ELSE b.action)

Run == b.kind = "run"
Stopped == b.fault \notin {"ok","none","different"}
FixedRights == Run => b.rights = "read" /\ b.calls <= 1
OpeningRead == Run =>
    /\ (b.opened # "none" => b.opened = b.action /\ b.fresh /\ b.full = (b.action = "search"))
    /\ b.query = (IF b.opened = "search" THEN "goal" ELSE "none")
    /\ (b.at = "open" => b.fresh = ~Stopped /\ (b.opened # "none") = ~Stopped)
Dispatch == Run =>
    /\ (b.calls > 0 => b.opened # "none" /\ b.fresh)
    /\ (b.at = "send" => (b.calls = 1) = ~Stopped)
ReplyGuard == Run /\ b.at = "reply" =>
    /\ (b.result # "none") = ~Stopped
    /\ b.pending = (b.fault = "lost")
    /\ (Stopped => Terminal)
    /\ (~Stopped => b.result = b.fault)
Precommit == Run /\ b.at = "prepare" =>
    ~b.recorded /\ (b.pc = "sync") = ~Stopped
Settlement == Run /\ b.at = "sync" =>
    b.recorded = ~Stopped /\ (b.pc = "ui") = ~Stopped
Evidence == Run /\ (b.shown \/ b.recorded) =>
    b.calls = 1 /\ ~b.pending /\ b.fresh /\ b.result \in {"ok","different"}
LateRevocation == Run /\ b.at = "ui" => b.shown = ~Stopped /\ b.recorded
RetireOnChange == Run => b.kept = (b.recorded /\ b.result = "ok")

Loop == b.kind = "cycle"
Successes == b.turns - b.controls - Flag(b.retired /\ b.last = "trial")
Early == IF Successes > 3 THEN 3 ELSE Successes
Cadence == Loop =>
    /\ b.controls = b.turns \div 4
    /\ (b.last = "control") = (b.turns # 0 /\ b.turns % 4 = 0)
    /\ (~b.retired => b.wins = b.turns % 4)
Baseline == Loop =>
    b.old = (IF b.turns < 4 \/ (b.turns = 4 /\ b.retired) THEN Initial ELSE Control)
Regression == Loop /\ b.last # "initial" => b.retired = (b.fault # "ok")
Credit == Loop =>
    /\ b.decisions = Successes + Early
    /\ b.tokens = 20*Successes + 30*Early
Bound == Loop => b.turns <= 12 /\ Terminal = (b.retired \/ b.turns = 12)

Signal == b.kind = "feedback"
SingleUse == Signal =>
    /\ b.retained = (b.origin = "ok" /\ b.later = "otherFamily")
    /\ b.offer = (b.origin = "ok" /\ b.later \in {"plain","newSource","noShape",
            "tight","alreadyEdited","otherTrigger"})
CurrentOnly == Signal =>
    /\ b.extra = 0
    /\ b.text = (IF b.origin = "ok" /\ b.later \in {"plain","newSource"} THEN "current" ELSE "none")
=============================================================================
