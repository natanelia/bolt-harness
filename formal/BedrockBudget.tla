------------------------- MODULE BedrockBudget -------------------------
EXTENDS Naturals
\* One shared planning budget. The accounting unit is a quarter of a
\* micro-unit. The allowance is one whole unit. Prices are synthetic.
VARIABLE b

Cards == {"v1","base","read","write"}
ReadRate(c) == IF c = "v1" THEN 0 ELSE IF c = "read" THEN 7 ELSE 1
WriteRate(c) == IF c = "v1" THEN 0 ELSE IF c = "write" THEN 6 ELSE 2
Highest(x,y) == IF x > y THEN x ELSE y
Round(x,o) == 1 + ((x + 3*o + 3) \div 4)
Peak(c) == Round(3 * Highest(4, Highest(ReadRate(c),WriteRate(c))), 2)
Price(c,i,r,w,o) == Round((i-r-w)*4 + r*ReadRate(c) + w*WriteRate(c), o)
Fits(c,prior) == prior + Peak(c) <= 15

\* Independent oracle. Every split of 0..3 input and 0..2 output,
\* including both zero usage and the most expensive class at capacity.
Expected(c) == CASE c = "read" -> 8 [] c = "write" -> 7 [] OTHER -> 6
Init == b = [pc |-> "start", kind |-> "start"]
Arithmetic ==
    /\ b.pc = "start"
    /\ \E c \in Cards, f,r,w \in 0..3, o \in 0..2 :
       /\ f+r+w <= 3
       /\ c # "v1" \/ r+w = 0
       /\ b' = [pc |-> "end", kind |-> "price", card |-> c,
                ordinary |-> f, read |-> r, write |-> w, output |-> o,
                raw |-> 4 + 4*f + r*(IF c = "read" THEN 7 ELSE 1)
                     + w*(IF c = "write" THEN 6 ELSE 2) + 3*o,
                cost |-> Price(c,f+r+w,r,w,o), peak |-> Peak(c),
                equal |-> Fits(c,15-Expected(c)), short |-> Fits(c,16-Expected(c))]

\* The live flow uses ordinary and write-heavy rate sheets. One earlier
\* unit is already committed. No path can buy an invoice guarantee.
GateErrors == {"consent","strict","expired","target","unknownField","schema",
               "zeroRate","differentSheet","locked","openLine","noSpace"}
Plan ==
    /\ b.pc = "start"
    /\ \E c \in {"v1","write"}, opt \in BOOLEAN, e \in GateErrors \cup {"ok","over"} :
       LET prior == IF e = "over" THEN 16-Expected(c) ELSE 1
           allow == e \notin GateErrors /\ Fits(c,prior) /\ (~opt \/ c # "v1")
       IN b' = [pc |-> IF allow THEN "reserve" ELSE "end", kind |-> "flow",
                card |-> c, ask |-> opt, checkpoint |-> allow /\ opt,
                gate |-> e, admitted |-> allow, peak |-> Peak(c),
                before |-> prior, spent |-> prior, held |-> 0,
                reserved |-> FALSE, intent |-> FALSE, pending |-> FALSE,
                guard |-> "none", sent |-> 0, reply |-> "none",
                known |-> FALSE, input |-> 0, cost |-> 0,
                status |-> "none", action |-> FALSE, user |-> "none", next |-> FALSE]

Reserve ==
    /\ b.pc = "reserve"
    /\ \E saved \in BOOLEAN :
       b' = [b EXCEPT !.pc = IF saved THEN "intent" ELSE "end",
             !.reserved = saved, !.held = IF saved THEN b.peak ELSE 0]

Intent ==
    /\ b.pc = "intent"
    /\ \E durable \in BOOLEAN :
       b' = [b EXCEPT !.pc = IF durable THEN "guard" ELSE "inspect",
             !.intent = durable, !.pending = durable]

\* A durable intent counts as an attempt. A later policy, expiry, budget
\* or file binding failure can leave that attempt with no bytes sent.
Dispatch ==
    /\ b.pc = "guard"
    /\ \E e \in {"ok","revoked","expired","sheet","ledger","cancel"} :
       LET send == e = "ok" /\ b.intent /\ b.held = b.peak
       IN b' = [b EXCEPT !.pc = IF send THEN "reply" ELSE "inspect",
                !.guard = e, !.sent = IF send THEN 1 ELSE 0]

\* 99 represents absence. Malformed known fields are rejected separately.
NA == 99
N(x) == IF x = NA THEN 0 ELSE x
Wire(f,r,w,o,t) == [fresh |-> f, read |-> r, write |-> w, output |-> o, total |-> t]
Broken == {"lost","denied","duplicate","null","badType","missingTotal"}
Replies == Broken \cup {"zero","fresh","mixed","read","write","absent","zeroRead","zeroWrite",
    "readOnly","writeOnly","badSum","oldSum","overInput","overOutput","badTool","extra"}
Data(k) ==
    CASE k = "zero" -> Wire(0,0,0,0,0)
      [] k = "mixed" -> Wire(1,1,1,1,4)
      [] k = "read" -> Wire(1,1,0,1,3)
      [] k = "write" -> Wire(1,0,1,1,3)
      [] k = "absent" -> Wire(1,NA,NA,1,2)
      [] k = "zeroRead" -> Wire(1,0,NA,1,2)
      [] k = "zeroWrite" -> Wire(1,NA,0,1,2)
      [] k = "readOnly" -> Wire(1,1,NA,1,3)
      [] k = "writeOnly" -> Wire(1,NA,1,1,3)
      [] k = "badSum" -> Wire(1,1,1,1,3)
      [] k = "oldSum" -> Wire(1,1,1,1,2)
      [] k = "overInput" -> Wire(2,1,1,1,5)
      [] k = "overOutput" -> Wire(1,0,0,3,4)
      [] OTHER -> Wire(1,0,0,1,2)
Split(c,r,w) ==
    IF c = "v1" THEN N(r) = 0 /\ N(w) = 0
    ELSE r # NA /\ w # NA

Receive ==
    /\ b.pc = "reply"
    /\ \E k \in Replies :
       LET a == Data(k)
           i == a.fresh + N(a.read) + N(a.write)
           report == k \notin Broken /\ a.output <= 2 /\ a.total = i + a.output
           priceable == report /\ i <= 3 /\ Split(b.card,a.read,a.write)
       IN b' = [b EXCEPT !.pc = IF priceable THEN "settle" ELSE "inspect",
                !.reply = k, !.known = report, !.input = IF report THEN i ELSE 0,
                !.cost = IF priceable THEN Price(b.card,i,N(a.read),N(a.write),a.output) ELSE 0]

\* These are separate durable files. Lost task acknowledgement after
\* settlement cannot restore the reservation or authorize the proposed tool.
Settle ==
    /\ b.pc = "settle"
    /\ \E e \in {"ledgerLost","taskLost","ackLost","ok"} :
       LET charged == e # "ledgerLost"
           recorded == charged /\ e # "taskLost"
       IN b' = [b EXCEPT !.pc = "inspect", !.status = e,
                !.spent = IF charged THEN b.spent + b.cost ELSE b.spent,
                !.held = IF charged THEN 0 ELSE b.held,
                !.pending = ~recorded,
                !.action = recorded /\ e # "ackLost" /\ b.reply # "badTool"]

\* Only a fresh, separately authorized operation can be considered by a
\* subsequent ledger holder. A prior task can remain unresolved separately.
Inspect ==
    /\ b.pc = "inspect"
    /\ \E user \in {"inspect","same","new"} :
       LET permit == user = "new" /\ b.held = 0 /\ Fits(b.card,b.spent)
       IN b' = [b EXCEPT !.pc = "end", !.user = user, !.next = permit]

\* Replay two completed estimates. At base-heavy rates one read and
\* one write cost two units each after rounding. Swapping the per-turn
\* splits keeps all running totals, prices and input counts identical.
ReplayCases == {"ok","oldDetail","archive","mixedArchive","archiveCache","currentBare",
   "order","duplicate","effect","charge","prior","peak","extraLine","field",
   "wrongTotal","swap","missingRead","missingWrite","unpriced","overlap"}
Matches(c,read,write,a,d) ==
    IF c = "v1" THEN N(a) + N(d) = 0 ELSE a = read /\ d = write
Replay ==
    /\ b.pc = "start"
    /\ \E c \in {"v1","base"}, e \in ReplayCases :
       LET old == e \in {"archive","mixedArchive","archiveCache","oldDetail"}
           bare == e \in {"archive","currentBare","archiveCache"}
           historical == c = "v1" /\ old /\ bare /\ e # "archiveCache"
           x == IF c = "v1" THEN 0 ELSE 1
           r1 == IF e = "swap" THEN 0 ELSE x
           w1 == CASE e = "swap" -> 1 [] e = "missingWrite" -> NA [] OTHER -> 0
           r2 == CASE e \in {"swap","unpriced"} -> 1 [] e = "missingRead" -> NA [] OTHER -> 0
           w2 == IF e = "swap" THEN 0 ELSE x
           exact == Matches(c,x,0,r1,w1) /\ Matches(c,0,x,r2,w2)
           id1 == IF e = "order" THEN 2 ELSE 1
           id2 == IF e \in {"order","duplicate"} THEN 1 ELSE 2
           span2 == IF e = "effect" THEN 1 ELSE 2
           detailed == ~bare /\ e # "mixedArchive" /\ span2 = id2 /\ exact
           charge == IF e = "charge" THEN 3 ELSE 2
           balance == IF e = "prior" THEN 2 ELSE 3
           quote == IF e = "peak" THEN 5 ELSE 6
           lines == id1 = 1 /\ id1 # id2 /\ e \notin {"extraLine","field","overlap"}
           price == charge = Price(c,1,0,x,0) /\ balance = 1 + Price(c,1,x,0,0) /\ quote = Peak(c)
           valid == lines /\ price /\ (historical \/ detailed) /\ e # "wrongTotal"
       IN b' = [pc |-> "end", kind |-> "replay", card |-> c, defect |-> e,
                valid |-> valid, aggregate |-> valid /\ historical]

\* A separate projection cut over every pair of attempt shapes, including
\* an empty position, a missing reply, and a historical aggregate-only turn.
Views == {"empty","lost","old","zero","unknown","read","write","hit","miss"}
Present(k) == k \notin {"empty","lost"}
Measured(k) == Present(k) /\ k # "old"
View(k) ==
    CASE k = "zero" -> Wire(0,0,0,0,0)
      [] k = "unknown" -> Wire(4,NA,NA,0,4)
      [] k = "read" -> Wire(1,1,NA,0,2)
      [] k = "write" -> Wire(2,NA,1,0,3)
      [] k = "hit" -> Wire(1,2,1,0,4)
      [] k = "miss" -> Wire(3,0,1,0,4)
      [] OTHER -> Wire(0,NA,NA,0,0)
One(p) == IF p THEN 1 ELSE 0
Rate(n,d) == IF d = 0 THEN <<0,0>> ELSE <<n,d>>
Unknown == <<0,0>>
Part(a) == IF a.read # NA THEN a.total ELSE 0

Projection ==
    /\ b.pc = "start"
    /\ \E x,y \in Views :
       LET a == View(x)
           d == View(y)
           attempts == One(x # "empty") + One(y # "empty")
           reports == One(Present(x)) + One(Present(y))
           turns == One(Measured(x)) + One(Measured(y))
           all == reports > 0 /\ reports = turns
           rc == One(a.read # NA) + One(d.read # NA)
           wc == One(a.write # NA) + One(d.write # NA)
           reads == all /\ rc = reports
           writes == all /\ wc = reports
           observed == all /\ rc > 0
           input == a.total + d.total
           cached == N(a.read) + N(d.read)
           added == N(a.write) + N(d.write)
           positive == One(N(a.read) > 0) + One(N(d.read) > 0)
       IN b' = [pc |-> "end", kind |-> "view", x |-> x, y |-> y,
                attempts |-> attempts, reports |-> reports, rc |-> rc, wc |-> wc,
                cached |-> IF reads THEN cached ELSE NA,
                new |-> IF reads THEN input - cached ELSE NA,
                written |-> IF writes THEN added ELSE NA,
                ordinary |-> IF reads /\ writes THEN input - cached - added ELSE NA,
                coverage |-> Rate(rc,attempts),
                incidence |-> IF observed THEN Rate(positive,rc) ELSE Unknown,
                share |-> IF observed THEN Rate(cached,Part(a)+Part(d)) ELSE Unknown,
                effective |-> IF reads /\ reports = attempts THEN Rate(cached,input) ELSE Unknown,
                eligible |-> Unknown, invoice |-> NA]

Terminal == b.pc = "end"
Next == Arithmetic \/ Plan \/ Reserve \/ Intent \/ Dispatch \/ Receive
        \/ Settle \/ Inspect \/ Replay \/ Projection \/ (Terminal /\ UNCHANGED b)
Spec == Init /\ [][Next]_b /\ WF_b(Next)
Terminates == <>Terminal

ExactPeak == b.kind = "price" => b.peak = Expected(b.card)
Ceiling == b.kind = "price" => b.cost <= b.peak
RoundOnce == b.kind = "price" => b.raw <= 4*b.cost /\ 4*b.cost < b.raw + 4
Boundary == b.kind = "price" => b.equal /\ ~b.short

Flow == b.kind = "flow"
Admitted == Flow => b.admitted = (b.gate = "ok" /\ (~b.ask \/ b.card = "write"))
Checkpoint == Flow => b.checkpoint = (b.admitted /\ b.ask /\ b.card = "write")
Reserved == Flow /\ b.pc \in {"intent","guard","reply","settle"} =>
    b.reserved /\ b.held = Expected(b.card)
IntentFirst == Flow /\ b.pc \in {"guard","reply","settle"} => b.intent
Authorized == Flow /\ b.sent # 0 =>
    b.sent = 1 /\ b.intent /\ b.reserved /\ b.guard = "ok" /\ b.admitted
Report == Flow /\ b.reply # "none" =>
    b.known = (b.reply \notin Broken \cup {"badSum","oldSum","overOutput"})
Normalized == Flow /\ b.known => b.input + Data(b.reply).output = Data(b.reply).total
Billable(c) == {"fresh","zero","badTool","extra"} \cup
    (IF c = "v1" THEN {"absent","zeroRead","zeroWrite"} ELSE {"mixed","read","write"})
Terms == Flow /\ b.reply # "none" => (b.cost > 0) = (b.reply \in Billable(b.card))
ThisRequest == Flow /\ b.cost > 0 =>
    LET a == Data(b.reply)
    IN b.cost = Price(b.card,b.input,N(a.read),N(a.write),a.output)
Held == Flow /\ b.reserved /\ b.status \in {"none","ledgerLost"} =>
    b.held = b.peak /\ b.spent = b.before /\ ~b.action
SettledOnce == Flow /\ b.status \in {"taskLost","ackLost","ok"} =>
    b.held = 0 /\ b.spent = b.before + b.cost /\ b.cost > 0
Within == Flow /\ b.admitted => b.held + b.spent <= 15
Pending == Flow /\ b.intent => b.pending = (b.status \in {"none","ledgerLost","taskLost"})
Release == Flow => b.action = (b.status = "ok" /\ b.reply # "badTool" /\ b.cost > 0)
NoRetry == Flow /\ b.next => b.user = "new"
NoReuse == Flow /\ b.next => b.held = 0 /\ b.spent + b.peak <= 15

Compatible == b.kind = "replay" =>
    b.valid = (b.defect \in {"ok","oldDetail"} \/
               (b.card = "v1" /\ b.defect \in {"archive","missingRead","missingWrite"}))
Historical == b.kind = "replay" /\ b.aggregate => b.card = "v1" /\ b.defect = "archive"

Project == b.kind = "view"
ReadCount(k) == One(k \in {"zero","read","hit","miss"})
WriteCount(k) == One(k \in {"zero","write","hit","miss"})
Native(k) == View(k).fresh + N(View(k).read) + N(View(k).write)
Covered(k) == IF ReadCount(k) = 0 THEN 0 ELSE Native(k)
Reuse(k) == CASE k = "read" -> 1 [] k = "hit" -> 2 [] OTHER -> 0
Ratio(n,d) == IF d > 0 THEN <<n,d>> ELSE Unknown
AllReads == b.reports # 0 /\ b.reports = b.rc
AllWrites == b.reports # 0 /\ b.reports = b.wc
Observed == b.x # "old" /\ b.y # "old" /\ b.rc # 0
TotalRead == Reuse(b.x) + Reuse(b.y)
TotalNew == View(b.x).fresh + View(b.y).fresh + N(View(b.x).write) + N(View(b.y).write)
Coverage == Project =>
    /\ b.rc = ReadCount(b.x) + ReadCount(b.y)
    /\ b.wc = WriteCount(b.x) + WriteCount(b.y)
    /\ b.coverage = Ratio(b.rc,b.attempts)
ReadDetail == Project =>
    /\ b.cached = (IF AllReads THEN TotalRead ELSE NA)
    /\ b.new = (IF AllReads THEN TotalNew ELSE NA)
WriteDetail == Project =>
    b.written = (IF AllWrites THEN N(View(b.x).write) + N(View(b.y).write) ELSE NA)
Ordinary == Project =>
    b.ordinary = (IF AllReads /\ AllWrites THEN View(b.x).fresh + View(b.y).fresh ELSE NA)
Incidence == Project =>
    b.incidence = (IF Observed THEN <<One(Reuse(b.x)>0)+One(Reuse(b.y)>0),b.rc>> ELSE Unknown)
Share == Project =>
    b.share = (IF Observed THEN Ratio(TotalRead,Covered(b.x)+Covered(b.y)) ELSE Unknown)
Effective == Project =>
    b.effective = (IF b.attempts = b.rc THEN Ratio(TotalRead,TotalRead+TotalNew) ELSE Unknown)
Unknowns == Project => b.eligible = Unknown /\ b.invoice = NA
=========================================================================
