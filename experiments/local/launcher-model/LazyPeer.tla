------------------------------- MODULE LazyPeer -------------------------------
EXTENDS Naturals
VARIABLE p
\* Three cuts: one saved-profile launch, the next turn after a successful
\* exchange, and the controller's decision on a representative operation.
Init == p = [kind |-> "root", pc |-> "begin"]
Cold == p.kind = "cold"
Turn == p.kind = "turn"
Offer == p.kind = "offer"
End == p.pc = "end"

\* Setup is already complete. Idle means the Rust listener, not the
\* interpreter used to prepare a new saved profile. Only the real GGUF path.
Start ==
    /\ p.pc = "begin"
    /\ \E initial \in {"ok","profile","parent","metadata"} :
       LET ready == initial = "ok"
       IN p' = [kind |-> "cold", initial |-> initial,
                pc |-> IF ready THEN "idle" ELSE "end",
                switched |-> FALSE, python |-> FALSE, connect |-> "none",
                frame |-> "none", fd |-> 1, loaded |-> 0, build |-> "none",
                calls |-> 0, tries |-> 0, latched |-> FALSE,
                retry |-> FALSE, close |-> "none", removed |-> FALSE]

ChooseCold ==
    /\ Cold /\ p.pc = "idle" /\ ~p.switched
    /\ p' = [p EXCEPT !.switched = TRUE]

\* The peer filters the initial connection by process and user before
\* replacing itself. A rejected connection is followed by idle shutdown.
Accept ==
    /\ Cold /\ p.pc = "idle"
    /\ \E who \in {"owner","otherPid","otherUid","bridgeChanged","closed"} :
       LET start == who = "owner"
       IN p' = [p EXCEPT !.connect = who, !.python = start,
                !.pc = IF start THEN "frame" ELSE "close"]

\* An owned connection can start Python before authentication. Until
\* exchange accepts a complete request, no model bytes need to be hashed.
Request ==
    /\ Cold /\ p.pc = "frame"
    /\ \E request \in {"ok","parentLost","peerChanged","badTag","model","partial","stop"} :
       LET accepted == request = "ok"
       IN p' = [p EXCEPT !.frame = request,
                !.pc = IF accepted THEN "load" ELSE "close"]

\* The original descriptor is 1. A replaced path points to 2. The digest
\* checks before and inside the loader are distinct. A disconnect can be
\* noticed after the backend exists but before the first model call.
Load ==
    /\ Cold /\ p.pc = "load"
    /\ \E test \in {"same","renamed","badDigest","badRuntime","backendMismatch","lateStop"} :
       LET first == test # "badDigest"
           second == test \notin {"badRuntime","backendMismatch"}
           accepted == first /\ second
           target == p.fd
       IN p' = [p EXCEPT !.build = test, !.tries = @ + 1,
                !.loaded = IF accepted THEN target ELSE 0, !.latched = ~accepted,
                !.calls = IF accepted /\ test # "lateStop" THEN 1 ELSE 0,
                !.pc = IF accepted THEN "close" ELSE "retry"]

Retry ==
    /\ Cold /\ p.pc = "retry"
    /\ p' = [p EXCEPT !.retry = TRUE, !.tries = IF p.latched THEN @ ELSE @ + 1,
             !.pc = "close"]

\* Only removal of the original directory is modeled. The private socket
\* may be left behind after a crash or an interrupted cleanup.
Close ==
    /\ Cold /\ p.pc = "close"
    /\ \E path \in {"owned","replaced","interrupted"} :
       p' = [p EXCEPT !.close = path, !.removed = path = "owned", !.pc = "end"]

\* A second request on an opt-in or ordinary route. Numbers denote the
\* generation (process, endpoint and configuration), scope and raw schema.
\* The permission choice is in the dynamic observation. It does not enter
\* the tuple. Keep one representative eligible token from the old prompt.
Rights == {"r","ask","s","y","f"}
Original == <<1,1,1>>
Session ==
    /\ p.pc = "begin"
    /\ \E eligible \in BOOLEAN, old \in {"r","s"} :
       p' = [kind |-> "turn", pc |-> "choice", before |-> old, right |-> old,
             opted |-> eligible, slot |-> eligible, calls |-> 1,
             cause |-> "none", same |-> FALSE, reused |-> FALSE,
             newSlot |-> FALSE]

ChooseWarm ==
    /\ Turn /\ p.pc = "choice"
    /\ \E right \in Rights :
       p' = [p EXCEPT !.right = right, !.pc = "bind"]

Bind ==
    /\ Turn /\ p.pc = "bind"
    /\ \E event \in {"ok","expired","newScope","newSchema","restart",
                      "otherPid","badFrame","replyLost","disjoint"} :
       LET generation == IF event = "restart" THEN 2 ELSE 1
           scope == IF event = "newScope" THEN 2 ELSE 1
           schema == IF event = "newSchema" THEN 2 ELSE 1
           same == <<generation,scope,schema>> = Original
           entered == event \notin {"otherPid","badFrame"}
           fresh == p.slot /\ same /\ event # "expired"
           canReuse == entered /\ fresh /\ event # "disjoint"
       IN /\ \E hit \in BOOLEAN :
             /\ (hit => canReuse)
             /\ p' = [p EXCEPT !.cause = event, !.same = same, !.reused = hit,
                      !.calls = IF entered THEN @ + 1 ELSE @,
                      !.newSlot = IF event = "otherPid" THEN p.slot
                                  ELSE p.opted /\ entered /\ event # "replyLost",
                      !.pc = "end"]

\* Effect classes in a representative original offer. With unfamiliar
\* grammar, add-ons, Trusted or Full, permitted() returns the original
\* request. An offered operation must still pass the Rust gate.
Ops == {"inspect","edit","guest","required","host"}
Views == {"empty","read","editable","spent"}
Filter(right,view,known) ==
    IF ~known \/ right \in {"y","f"} THEN Ops
    ELSE {"inspect"}
        \cup (IF right = "s" /\ view # "empty" THEN {"guest"} ELSE {})
        \cup (IF right = "s" /\ view = "editable" THEN {"edit"} ELSE {})

\* "ask" denotes a read-only question inside Sandboxed. The other three
\* writable choices assume all required inputs and site grants exist.
Allowed(right,view,op) ==
    CASE op = "inspect" -> TRUE
      [] op = "edit" -> right \in {"s","y"} /\ view = "editable"
      [] op = "guest" -> right = "s" /\ view \in {"read","editable","spent"}
      [] op = "required" -> right = "y"
      [] op = "host" -> right = "f"

Present ==
    /\ p.pc = "begin"
    /\ \E old \in {"r","s"}, right \in Rights, view \in Views, known \in BOOLEAN :
       p' = [kind |-> "offer", pc |-> "accept", before |-> old, right |-> right, view |-> view,
             known |-> known, menu |-> Filter(right,view,known), op |-> "none",
             status |-> "pending", dispatched |-> FALSE]

Dispatch ==
    /\ Offer /\ p.pc = "accept"
    /\ \E op \in p.menu, status \in {"current","revoked","invalid"} :
       LET ok == status = "current" /\ Allowed(p.right,p.view,op)
       IN p' = [p EXCEPT !.op = op, !.status = status, !.dispatched = ok, !.pc = "end"]

Next == Start \/ ChooseCold \/ Accept \/ Request \/ Load \/ Retry \/ Close
        \/ Session \/ ChooseWarm \/ Bind \/ Present \/ Dispatch \/ (End /\ UNCHANGED p)
Spec == Init /\ [][Next]_p /\ WF_p(Next)

\* Check admission independently of the transitions.
Profile == Cold /\ p.initial # "ok" => End /\ ~p.python /\ p.tries = 0
ColdSwitch == Cold /\ p.pc = "idle" => ~p.python /\ p.tries = 0 /\ p.calls = 0
Owned == Cold /\ p.python => p.connect = "owner"
Frame == Cold /\ p.tries > 0 => p.python /\ p.frame = "ok"
Pinned == Cold /\ p.loaded # 0 => p.loaded = 1 /\ p.build \in {"same","renamed","lateStop"}
Latched == Cold /\ p.tries > 0 =>
    /\ p.latched = (p.build \in {"badDigest","badRuntime","backendMismatch"})
    /\ p.loaded = (IF p.latched THEN 0 ELSE 1)
OnlyOnce == Cold => p.tries <= 1 /\ (p.retry => p.latched /\ p.calls = 0)
Stopped == Cold /\ p.calls > 0 => p.loaded = 1 /\ p.build \in {"same","renamed"}
Cleanup == Cold /\ p.close # "none" => p.removed = (p.close = "owned")
NoRequest == Turn /\ p.pc = "bind" => p.calls = 1 /\ p.slot = p.opted
Stable == Turn /\ End => p.same = (p.cause \notin {"restart","newScope","newSchema"})
Eligible == Turn /\ p.reused => p.opted /\ p.cause \in {"ok","replyLost"}
Saved == Turn /\ End => p.newSlot = (p.opted /\ p.cause \notin {"badFrame","replyLost"})
Quiet == Turn /\ End => p.calls = IF p.cause \in {"badFrame","otherPid"} THEN 1 ELSE 2
Fallback == Offer /\ (~p.known \/ p.right \in {"y","f"}) => p.menu = Ops
Local == Offer /\ p.known /\ p.right \notin {"y","f"} =>
    /\ "inspect" \in p.menu
    /\ p.menu \cap {"host","required"} = {}
    /\ ("edit" \in p.menu) = (p.right = "s" /\ p.view = "editable")
    /\ ("guest" \in p.menu) = (p.right = "s" /\ p.view # "empty")
Authority == Offer /\ p.dispatched =>
    /\ p.status = "current"
    /\ (p.op = "edit" => p.right \in {"y","s"} /\ p.view = "editable")
    /\ (p.op = "guest" => p.right = "s" /\ p.view # "empty")
    /\ (p.op = "required" => p.right = "y")
    /\ (p.op = "host" => p.right = "f")
Available == Offer /\ End /\ p.status = "current" /\ Allowed(p.right,p.view,p.op) => p.dispatched
Terminates == <>End
===============================================================================
