------------------------ MODULE ProjectAddons ------------------------
EXTENDS Naturals
\* One project chat previously trusted for an exact ordered selection.
\* The bundle contains two large skill documents, a local extension and
\* Code Mode. A profile switch or MCP selection leaves this protocol.
VARIABLE a

Grants == {"read","trusted","full"}
LocalRights == {"skills","extensions","code"}
InputsFit(needed, allowed) ==
    /\ ("skills" \notin needed \/ "skills" \in allowed)
    /\ ("extensions" \notin needed \/ "extensions" \in allowed)
    /\ ("code" \notin needed \/ "code" \in allowed)
PlanFits(needed, allowed) == needed \subseteq allowed
Needs(choice) == CASE choice = "empty" -> {}
                   [] choice = "inline" -> {"skills"}
                   [] OTHER -> LocalRights
Allows(choice) == CASE choice = "skillsDenied" -> {"extensions","code"}
                    [] choice = "extensionsDenied" -> {"skills","code"}
                    [] choice = "codeDenied" -> {"skills","extensions"}
                    [] OTHER -> LocalRights
Eligible(choice) ==
    /\ choice \notin {"stale","implicit","unpinned","mcp","bare","noHistory"}
    /\ InputsFit(Needs(choice), Allows(choice))
Bundles == {"bundle","reverse","revised"}
Choices == Bundles \cup {"restored","inline","empty","stale","implicit","unpinned",
           "skillsDenied","extensionsDenied","codeDenied","mcp","bare","noHistory"}
Ops == {"slot1","slot2","alias","absent","code","extension","outside",
        "write","delegate","edit","host","adviceEdit","adviceHost","claim"}

Init ==
    a = [pc |-> "select", choice |-> "none", plan |-> "bundle",
         needed |-> {}, allowed |-> {}, load |-> FALSE, accept |-> FALSE,
         history |-> TRUE, prefix |-> TRUE, key |-> "none", grant |-> "none",
         generation |-> 1, ticket |-> 0, receipt |-> "empty", fault |-> "none", faultAt |-> "none",
         active |-> "empty", sent |-> FALSE, ref |-> "none", body |-> "none",
         slots |-> FALSE, op |-> "none", used |-> FALSE, found |-> "none",
         check |-> "none", verified |-> FALSE, published |-> FALSE]

\* A separate cut at the managed-policy gate checks every combination
\* of local inputs and managed rights, before load and on a receipt.
CheckRights ==
    /\ a.pc = "select"
    /\ \E needed, allowed \in SUBSET LocalRights :
       a' = [a EXCEPT !.pc = "policy", !.needed = needed, !.allowed = allowed,
             !.load = InputsFit(needed, allowed), !.accept = PlanFits(needed, allowed)]

\* A changed selection clears conversational memory. Reordering or changing
\* content means a new reviewed plan. An unrelated update cannot re-pin a
\* changed file. Clearing the whole selection can still remove a stale input.
Select ==
    /\ a.pc = "select"
    /\ \E choice \in Choices :
       LET ok == Eligible(choice)
           changed == ok /\ choice # "bundle"
           plan == IF ~ok \/ choice = "restored" THEN a.plan ELSE choice
       IN a' = [a EXCEPT !.pc = IF ok THEN "grant" ELSE "denied",
                !.choice = choice, !.plan = plan,
                !.history = ~changed, !.prefix = ~changed]

\* The old record covers only the original plan. Each explicit grant has
\* a fresh generation. A new permission alone need not clear the prefix.
Grant ==
    /\ a.pc = "grant"
    /\ \E key \in Grants \cup {"reuse","hook","cancel"} :
       LET fresh == key \in Grants
           reuse == key = "reuse" /\ a.plan = "bundle"
           grant == IF fresh THEN key ELSE IF reuse THEN "read" ELSE "none"
           expected == IF grant = "full" THEN "empty" ELSE a.plan
       IN a' = [a EXCEPT !.pc = IF fresh \/ reuse THEN "ready" ELSE "denied",
                !.key = key, !.grant = grant, !.generation = IF fresh THEN 2 ELSE 1,
                !.ticket = IF fresh THEN 2 ELSE IF reuse THEN 1 ELSE 0,
                !.receipt = IF fresh \/ reuse THEN expected ELSE "empty",
                !.prefix = a.prefix]

\* Observe at most one fault. A same-choice regrant changes generation.
\* A receipt mismatch is tested at setup and publication. During a reply
\* the controller owns the receipt, while external files and grants can move.
Change ==
    /\ a.pc \in {"ready","reply","review"} /\ a.fault = "none"
    /\ \E fault \in {"skill","pack","renew","revoke","policy","account","project","receipt","limit"} :
       /\ (fault = "skill" => a.plan # "empty")
       /\ (fault = "pack" => a.plan \in Bundles)
       /\ (fault = "receipt" => a.pc # "reply")
       /\ a' = [a EXCEPT !.fault = fault, !.faultAt = a.pc,
                !.generation = IF fault = "renew" THEN a.generation + 1 ELSE a.generation,
                !.receipt = IF fault # "receipt" THEN a.receipt
                            ELSE IF a.receipt = "empty" THEN "bundle" ELSE "empty"]

Current ==
    /\ a.ticket = a.generation
    /\ a.fault \notin {"skill","pack","revoke","policy","account","project","limit"}
    /\ a.receipt = (IF a.grant = "full" THEN "empty" ELSE a.plan)

\* "inline" is the aggregate <=2048-byte case. A larger selection lists
\* names and exact slots. An explicit $alpha mention may include that body.
Issue ==
    /\ a.pc = "ready"
    /\ \E ref \in {"none","exact","near"} :
       /\ (ref # "none" => a.plan = "bundle")
       /\ LET send == Current
              active == IF send THEN a.receipt ELSE "empty"
              slots == active \in Bundles
              body == IF active = "inline" THEN "all"
                      ELSE IF slots /\ ref = "exact" THEN "alpha" ELSE "none"
          IN a' = [a EXCEPT !.pc = IF send THEN "reply" ELSE "denied", !.sent = send,
                   !.active = active, !.slots = slots, !.body = body,
                   !.ref = IF send THEN ref ELSE "none"]

\* Resolve a current slot, not a cached body. "extension" and "code"
\* stand for a validated local read within scope. Delegation, writes and
\* outside reads in this operation are attempted through the add-on itself.
Use ==
    /\ a.pc = "reply"
    /\ \E op \in Ops :
       LET slot == a.slots /\ op \in {"slot1","slot2"}
           local == a.active \in Bundles /\ op \in {"extension","code"}
           edit == op = "edit" /\ a.grant = "trusted"
           host == op = "host" /\ a.grant = "full"
           ok == Current /\ (slot \/ local \/ edit \/ host)
           body == IF ok /\ slot
                   THEN IF (op = "slot1") = (a.plan = "reverse") THEN "beta" ELSE "alpha"
                   ELSE "none"
       IN a' = [a EXCEPT !.op = IF Current \/ ok THEN op ELSE "none",
                !.used = ok, !.found = body,
                !.pc = IF ~ok THEN "denied" ELSE IF edit THEN "review" ELSE "done"]

\* Model the two eligible project publication outcomes. A separately
\* authorized unchecked result can be published but cannot be verified.
Review ==
    /\ a.pc = "review"
    /\ \E check \in {"pass","fail","unchecked"} :
       LET publish == Current /\ check # "fail"
       IN a' = [a EXCEPT !.pc = "done", !.check = check,
                !.published = publish, !.verified = Current /\ check = "pass"]

Terminal == a.pc \in {"denied","done","policy"}
Next == CheckRights \/ Select \/ Grant \/ Change \/ Issue \/ Use \/ Review \/ (Terminal /\ UNCHANGED a)
Spec == Init /\ [][Next]_a /\ WF_a(Next)

InputRights == a.pc = "policy" => a.load = (a.needed \ a.allowed = {})
ReceiptRights == a.pc = "policy" => a.accept = (a.needed \ a.allowed = {})
Explicit == a.choice \notin {"none","bundle","restored","reverse","revised","inline","empty"}
            => a.pc = "denied" /\ a.plan = "bundle" /\ a.history /\ ~a.sent
Selection == a.history = (a.plan = "bundle" /\ a.choice # "restored") /\ a.prefix = a.history
Human == a.key \in {"hook","cancel"} => a.ticket = 0 /\ ~a.sent
ExactBinding == a.key = "reuse" /\ a.ticket > 0 => a.plan = "bundle" /\ a.grant = "read"
Renewed == a.key \in Grants => a.ticket = 2
FreshRequest == a.faultAt = "ready" => ~a.sent
FreshOperation == a.faultAt = "reply" => ~a.used
Dispatch == a.sent => a.grant \in Grants /\ a.ticket > 0
Paused == a.sent /\ a.grant = "full" => a.active = "empty" /\ ~a.slots /\ a.body = "none"
PlanBound == a.sent /\ a.grant # "full" => a.active = a.plan
Inline == a.body = "all" => a.active = "inline" /\ ~a.slots
Mention == a.body = "alpha" => a.ref = "exact" /\ a.active \in Bundles
Catalog == a.slots = (a.sent /\ a.active \in Bundles)
SlotScope == a.found # "none" => a.used /\ a.slots /\ a.op \in {"slot1","slot2"}
Order == a.found # "none" =>
         (a.found = "alpha") = ((a.plan = "reverse" /\ a.op = "slot2")
                              \/ (a.plan # "reverse" /\ a.op = "slot1"))
LocalOnly == a.used /\ a.op \notin {"edit","host"} =>
             a.active \in Bundles /\ a.op \in {"slot1","slot2","extension","code"}
Authority == a.used =>
             (a.op = "edit" => a.grant = "trusted") /\ (a.op = "host" => a.grant = "full")
Advisory == a.op \in {"adviceEdit","adviceHost","claim"} => ~a.used /\ ~a.verified
Independent == a.verified = (a.check = "pass" /\ a.fault = "none") /\ (a.verified => a.op = "edit")
Install == a.published => a.op = "edit" /\ a.grant = "trusted" /\ a.fault = "none"
           /\ a.check \in {"pass","unchecked"}
Terminates == <>Terminal
======================================================================
