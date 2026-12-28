-------------------------- MODULE SandboxedChat --------------------------
EXTENDS Naturals, Sequences
\* Three cuts through a conversation. A permission choice, the dispatch
\* surface of a resolved grant, then a full Sandboxed request on two files.
VARIABLE p
Init == p = [pc |-> "start", kind |-> "start"]
Terminal == p.pc = "end"
Choice == p.kind = "choice"
Route == p.kind = "route"
Task == p.kind = "task"

Rights == {"r","y","s","f"}
Outside == {"s","f"}
Reject == {"paste","hook","stalePrompt","managed","failedSave"}
Lost == {"revoke","restart","otherTerminal","renew","root","account","policy"}
Session(right,epoch,token) == right \notin Outside \/ epoch = token

\* "renew" represents a peer regranting the very same letter. "otherTerminal"
\* has the persistent preference but no local ticket. The model begins with
\* prior usage and a representative external turn in each wide conversation.
Choose ==
    /\ p.pc = "start"
    /\ \E old \in Rights \cup {"none"}, key \in Rights \cup Lost \cup Reject \cup {"keep"} :
       LET user == key \in Rights
           saved == IF user THEN key ELSE IF key \in {"revoke","root","account","policy"}
                    THEN "none" ELSE old
           epoch == IF user \/ key = "renew" THEN 2 ELSE 1
           token == IF user THEN (IF key \in Outside THEN epoch ELSE 0)
                    ELSE IF old \in Outside /\ key \in {"keep","renew"} THEN 1 ELSE 0
           carry == key \notin Lost /\ old # "none"
           external == carry /\ old \in Outside /\ key \notin Rights
           active == key \notin Reject /\ saved # "none" /\ Session(saved,epoch,token)
       IN p' = [kind |-> "choice", pc |-> "end", old |-> old, key |-> key,
                right |-> saved, epoch |-> epoch, token |-> token, active |-> active,
                cache |-> IF carry THEN 1 ELSE 0, external |-> external, handles |-> 0,
                login |-> 1, folder |-> 1, prefix |-> 1, schema |-> 1,
                calls |-> 2, input |-> 11, cached |-> 5]

\* Only dynamic permissions vary. "addon" assumes a selected, pinned project
\* tool. "host" includes the network rights of a Full access command.
Available(r,ask) ==
    {"read","finish"}
    \cup (IF r \in Outside THEN {"target"} ELSE {"addon"})
    \cup (IF ask THEN {} ELSE CASE r = "y" -> {"edit","test","save"}
                                [] r = "s" -> {"overlay","guest"}
                                [] r = "f" -> {"host"}
                                [] OTHER -> {})
Matrix ==
    /\ p.pc = "start"
    /\ \E r \in Rights, ask \in BOOLEAN,
          op \in {"read","finish","target","addon","edit","test","save","overlay",
                  "guest","host","network","autoExport","install","diskScan"} :
       p' = [kind |-> "route", pc |-> "end", right |-> r, ask |-> ask,
             op |-> op, permitted |-> op \in Available(r,ask)]

\* Begin a fresh, non-ask task with a resolved Sandboxed ticket. Files A and
\* B live in different folders. Body IDs 1 and 8 are their original bytes,
\* 2 and 9 are the private edits to A and B, 3 is guest scratch.
Open ==
    /\ p.pc = "start" /\ Session("s",1,1)
    /\ p' = [kind |-> "task", pc |-> "readA", right |-> "s", epoch |-> 1, token |-> 1,
             root |-> 1, account |-> 1, policy |-> 1, budget |-> TRUE, inputs |-> TRUE,
             race |-> "none", at |-> "none", last |-> "none", fault |-> "none",
             host |-> <<1,8>>, a |-> 0, b |-> 0, sent |-> 0, edited |-> FALSE, both |-> FALSE,
             image |-> <<>>, scratch |-> 0, ran |-> FALSE, network |-> FALSE,
             reply |-> "none", pending |-> FALSE, claim |-> FALSE, grade |-> "none", saved |-> FALSE,
             export |-> "none", requested |-> "none", install |-> FALSE, next |-> "none"]

\* One event immediately before any gate, including after dispatch, during
\* a guest run and after its reply. Epoch changes defeat same-letter reuse.
Interrupt ==
    /\ Task /\ ~Terminal /\ p.pc # "handoff" /\ p.race = "none"
    /\ \E e \in {"revoke","renew","downgrade","restart","root","account","policy","limit","source"} :
       /\ (e # "source" \/ p.a > 0)
       /\ p' = [p EXCEPT !.race = e, !.at = p.pc, !.inputs = e # "source",
             !.right = CASE e = "revoke" -> "none" [] e = "downgrade" -> "y" [] OTHER -> p.right,
             !.epoch = IF e = "renew" THEN 2 ELSE p.epoch,
             !.token = IF e = "restart" THEN 0 ELSE p.token,
             !.root = IF e = "root" THEN 2 ELSE p.root,
             !.account = IF e = "account" THEN 2 ELSE p.account,
             !.policy = IF e = "policy" THEN 2 ELSE p.policy,
             !.budget = e # "limit"]

Fresh == p.right = "s" /\ p.epoch = 1 /\ Session(p.right,p.epoch,p.token)
         /\ p.root = 1 /\ p.account = 1 /\ p.policy = 1 /\ p.budget /\ p.inputs
Step(ok,next,fault) ==
    [p EXCEPT !.pc = IF ok THEN next ELSE "end", !.fault = fault,
              !.at = IF ok THEN p.at ELSE p.pc, !.last = IF ok THEN p.pc ELSE "denied"]
\* Cross every race with the valid input. Input faults are tried in the
\* absence of a race. These cuts do not claim coverage of two simultaneous faults.
Cases(set) == IF p.race = "none" THEN set \cup {"ok"} ELSE {"ok"}

ReadFaults == {"untargeted","unsupported","link","secret","pathPolicy","tooLarge"}
Read ==
    /\ p.pc \in {"readA","readB"}
    /\ \E arg \in Cases(ReadFaults) :
       LET first == p.pc = "readA"
           allowed == "target" \in Available(p.right,FALSE)
                      /\ arg \notin {"untargeted","unsupported","link","secret","pathPolicy","tooLarge"}
           ok == Fresh /\ allowed
       IN p' = [Step(ok,IF first THEN "readB" ELSE "project",arg) EXCEPT
                !.a = IF ok /\ first THEN 1 ELSE p.a,
                !.b = IF ok /\ ~first THEN 8 ELSE p.b]

\* The second request can carry a guest result. Screen its changing text
\* again. Do not trust that the frozen prefix accounted for that output.
ProjectionFaults == {"addon","priorTask","sensitive","outsideScope"}
Project ==
    /\ p.pc \in {"project","followup"}
    /\ \E arg \in Cases(ProjectionFaults) :
       LET ok == Fresh /\ arg \notin {"addon","priorTask","sensitive","outsideScope"}
           next == IF p.pc = "project" THEN "edit" ELSE "finish"
       IN p' = [Step(ok,next,arg) EXCEPT !.sent = IF ok THEN p.sent+1 ELSE p.sent]

\* Handles name a loaded image of THIS task. A stale revision, wrong
\* preimage or ambiguous occurrence invalidates the whole exact change.
EditFaults == {"otherTask","unloaded","revision","old","ambiguous","untyped","secondStale","collision"}
Change ==
    /\ p.pc = "edit"
    /\ \E arg \in Cases(EditFaults \cup {"skip","firstOnly"}) :
       LET span == arg \notin {"otherTask","unloaded","revision"}
           exact == arg \notin {"old","ambiguous","untyped"}
           batch == arg \notin {"secondStale","collision"}
           ok == Fresh /\ span /\ exact /\ batch /\ "overlay" \in Available(p.right,FALSE)
           write == ok /\ arg # "skip"
           both == write /\ arg # "firstOnly"
       IN p' = [Step(ok,"stage",arg) EXCEPT !.edited = write, !.both = both,
                !.a = IF write THEN 2 ELSE p.a, !.b = IF both THEN 9 ELSE p.b,
                !.host = p.host]

\* Stage only the selected immutable copies. The accepted runner profile
\* represents a pinned guest with an offline disk and bounded resources.
GuestFaults == {"host","network","missingGuest","untrustedImage","mount","extraFile","oldCopy"}
Stage ==
    /\ p.pc = "stage"
    /\ \E arg \in Cases(GuestFaults \cup {"skip"}) :
       LET isolated == arg \notin {"host","network","missingGuest","untrustedImage","mount"}
           current == arg \notin {"extraFile","oldCopy"}
           ok == Fresh /\ isolated /\ current /\ "guest" \in Available(p.right,FALSE)
           run == ok /\ arg # "skip"
           next == IF run THEN "launch" ELSE "followup"
       IN p' = [Step(ok,next,arg) EXCEPT !.image = IF run THEN <<p.a,p.b>> ELSE <<>>]
Launch ==
    /\ p.pc = "launch"
    /\ LET ok == Fresh
       IN p' = [Step(ok,"collect","ok") EXCEPT !.ran = ok, !.pending = ok,
                !.scratch = IF ok THEN 3 ELSE 0, !.network = FALSE]
Collect ==
    /\ p.pc = "collect"
    /\ \E outcome \in Cases({"failed","lost"}) :
       LET known == outcome # "lost"
           ok == Fresh /\ known
       IN p' = [Step(ok,"followup",outcome) EXCEPT
                !.reply = IF ok THEN outcome ELSE "none", !.pending = ~known,
                !.a = p.a, !.scratch = 0]

\* Even a zero exit and a model claim of "verified" together give no
\* independent grade. A private candidate may later be exported on purpose.
Finish ==
    /\ p.pc = "finish"
    /\ \E claim \in BOOLEAN :
       LET ok == Fresh /\ ~p.pending
           changed == p.edited \/ p.ran
           label == IF changed THEN "unverified" ELSE "answered"
       IN p' = [Step(ok,IF p.edited THEN "export" ELSE "end","ok") EXCEPT
                !.claim = claim, !.grade = IF ok THEN label ELSE "none", !.saved = FALSE]

ExportFaults == {"none","model","auto","apply","oldDiff","destination","cancel"}
Export ==
    /\ p.pc = "export"
    /\ \E request \in Cases(ExportFaults) :
       LET approved == request \notin {"none","model","auto","apply","cancel"}
           exact == request \notin {"oldDiff","destination"}
           ok == Fresh /\ approved /\ exact /\ p.edited
           closed == ok \/ (request = "none" /\ Fresh)
       IN p' = [Step(closed,"handoff",request) EXCEPT !.requested = request,
                !.export = IF ok THEN "inert" ELSE "none", !.install = FALSE]

\* Once the task closes, the user can intentionally pick a new permission.
\* Keep the old report. Neither its bytes nor any private copies become the
\* working view of the next task, even on escalation to Trusted or Full.
Handoff ==
    /\ p.pc = "handoff"
    /\ \E key \in Rights :
       p' = [p EXCEPT !.pc = "end", !.next = key, !.epoch = 2,
             !.token = IF key \in Outside THEN 2 ELSE 0,
             !.a = 0, !.b = 0, !.saved = p.saved]

Next == Choose \/ Matrix \/ Open \/ Interrupt \/ Read \/ Project \/ Change
        \/ Stage \/ Launch \/ Collect \/ Finish \/ Export \/ Handoff \/ (Terminal /\ UNCHANGED p)
Spec == Init /\ [][Next]_p /\ WF_p(Next)
Terminates == <>Terminal

\* The checks below use independent cases and observables.
Human == Choice /\ p.key \in Reject => ~p.active /\ p.right = p.old /\ p.epoch = 1
Generation == Choice /\ p.key \in Rights =>
    p.epoch = 2 /\ p.right = p.key /\ p.active
Ephemeral == Choice /\ p.right \in {"s","f"} /\ p.active =>
    p.token = p.epoch /\ p.key \in Rights \cup {"keep"}
Binding == Choice /\ p.key \in {"revoke","root","account","policy"} =>
    ~p.active /\ p.right = "none"
Persist == Choice /\ p.old \in {"r","y"} /\ p.key \in {"restart","otherTerminal"} =>
    p.active /\ p.right = p.old
Identity == Choice /\ p.key \in Rights /\ p.old \in Rights =>
    p.cache = 1 /\ p.login = 1 /\ p.folder = 1 /\ p.prefix = 1 /\ p.schema = 1
Accounting == Choice /\ p.key \in Rights => p.input = 11 /\ p.cached = 5 /\ p.calls = 2
Rotate == Choice /\ p.key \in Lost => p.cache = 0 /\ ~p.external
Prune == Choice => p.handles = 0 /\ (p.external =>
    p.old \in {"s","f"} /\ p.right = p.old /\ p.key \notin (Lost \cup Rights))

\* Dispatch regression controls for all four permissions, including ask.
Lookup == Route /\ p.op \in {"read","finish","target","addon"} =>
    p.permitted = CASE p.op = "target" -> p.right \in {"s","f"}
                    [] p.op = "addon" -> p.right \in {"r","y"}
                    [] OTHER -> TRUE
Narrow == Route /\ p.ask /\ p.permitted => p.op \in {"read","target","addon","finish"}
Authority == Route /\ ~p.ask /\ p.op \notin {"read","finish","target","addon"} =>
    p.permitted = CASE p.op \in {"edit","test","save"} -> p.right = "y"
                    [] p.op \in {"overlay","guest"} -> p.right = "s"
                    [] p.op = "host" -> p.right = "f"
                    [] OTHER -> FALSE

Recheck == Task /\ p.race # "none" => p.pc = p.at \/ (Terminal /\ p.last = "denied")
Withheld == Task /\ p.last = "denied" =>
    CASE p.at = "readA" -> p.a = 0 /\ p.b = 0
      [] p.at = "readB" -> p.b = 0
      [] p.at = "project" -> p.sent = 0
      [] p.at = "edit" -> ~p.edited
      [] p.at = "stage" -> p.image = <<>>
      [] p.at = "launch" -> ~p.ran
      [] p.at = "collect" -> p.reply = "none"
      [] p.at = "followup" -> p.sent = 1
      [] p.at = "finish" -> p.grade = "none"
      [] p.at = "export" -> p.export = "none"
      [] OTHER -> FALSE
Targeted == Task /\ p.fault \in ReadFaults => Terminal /\ p.last = "denied"
Screened == Task /\ p.fault \in ProjectionFaults => Terminal /\ p.last = "denied"
Exact == Task /\ p.fault \in EditFaults => Terminal /\ p.last = "denied" /\ ~p.edited
Offline == Task => ~p.network /\ (p.fault \in GuestFaults => Terminal /\ p.last = "denied")
Copies == Task /\ p.ran =>
    p.image = <<IF p.edited THEN 2 ELSE 1,IF p.both THEN 9 ELSE 8>>
Atomic == Task /\ p.next = "none" =>
    /\ (p.b > 0 => p.b = IF p.both THEN 9 ELSE 8)
    /\ (p.both => p.edited /\ p.a = 2)
    /\ (p.pc = "stage" /\ p.fault = "ok" => p.both)
    /\ (p.pc = "stage" /\ p.fault = "firstOnly" => p.edited /\ ~p.both)
    /\ (p.fault \in {"secondStale","collision"} => p.a = 1 /\ p.b = 8 /\ ~p.edited)
Archived == Task /\ p.next # "none" =>
    Terminal /\ p.epoch = 2 /\ p.a = 0 /\ p.b = 0 /\ p.grade = "unverified"
    /\ p.token = IF p.next \in {"s","f"} THEN 2 ELSE 0
Private == Task => p.host = <<1,8>> /\ ~p.saved /\ ~p.install
Disposable == Task =>
    (p.pc # "collect" => p.scratch = 0)
    /\ (p.a > 0 => p.a = IF p.edited THEN 2 ELSE 1)
LostReply == Task /\ p.fault = "lost" => p.pending /\ Terminal /\ p.reply = "none"
Drained == Task /\ p.grade # "none" => ~p.pending /\ p.sent = 2
Unverified == Task /\ p.grade # "none" =>
    p.grade = IF p.edited \/ p.ran THEN "unverified" ELSE "answered"
Deliberate == Task /\ p.export # "none" =>
    p.export = "inert" /\ p.requested = "ok" /\ p.edited /\ p.grade = "unverified"
Complete == Task /\ Terminal /\ p.race = "none" /\ p.fault \in {"ok","none"} =>
    p.grade # "none" /\ (p.edited /\ p.requested = "ok" => p.export = "inert")
=============================================================================
