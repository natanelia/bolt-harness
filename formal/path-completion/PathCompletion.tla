-------------------------- MODULE PathCompletion --------------------------
EXTENDS Naturals, Sequences
VARIABLE s

\* Older choices, exercised separately by the regression probes.
Join == FALSE
Immediate == FALSE
DropSmall == FALSE

\* A case sets the point of the first key, the key, and a fault or follow-up.
\* "batch" means a fast reply between Tab and the next byte in one read.
\* "queued" means both input and a reply are ready at the next poll.
Cases ==
    {<<at,k,"one">> : at \in {"early","reading","gap","batch","queued","shown","exited"},
                       k \in {"Enter","Tab","type","erase","Esc","stop"}}
    \cup {<<at,k,"one">> : at \in {"smallWait","smallShown"}, k \in {"Enter","Tab"}}
    \cup {<<"blocked","Tab",v>> : v \in {"paste","middle","small","syntax","scope","permission","noGrant"}}
    \cup {<<at,"type","retry">> : at \in {"early","reading","gap","queued"}}
    \cup {<<at,"Tab","retry">> : at \in {"shown","exited"}}
    \cup {<<"reading","Esc","retry">>, <<"reading","type","later">>,
           <<"reading","type","stalled">>}
    \cup {<<"shown",k,v>> : k \in {"Enter","Tab"},
             v \in {"view","before","renew","during","after","revoke","replace","file"}}
    \cup {<<"shown","Enter",v>> : v \in {"disconnect","error","timeout","unsafe","overflow"}}

At == s.case[1]
Key == s.case[2]
Mode == s.case[3]
\* Worker phase 0 queued, 1 reading, 2 stopped before sending,
\* 3 sent or disconnected while exiting, 4 exited.
Cut == CASE At = "early" -> 0
         [] At \in {"reading","smallWait"} -> 1
         [] At = "gap" -> 2
         [] At = "exited" -> 4
         [] OTHER -> 3
Init ==
    \E c \in Cases :
        s = [pc |-> "tab", case |-> c, phase |-> 4, owner |-> FALSE,
             menu |-> "none", draft |-> "original", grant |-> 1,
             started |-> FALSE, read |-> FALSE, reply |-> "none", packet |-> "none",
             painted |-> FALSE, visible |-> FALSE, implicit |-> FALSE,
             escaped |-> FALSE, tried |-> 5, busy |-> FALSE, next |-> FALSE,
             handed |-> 5, submit |-> FALSE, body |-> FALSE, calls |-> 0]
Tab ==
    /\ s.pc = "tab"
    /\ LET ok == Mode \notin {"paste","middle","small","syntax","scope","permission","noGrant"}
           grant == CASE Mode = "before" -> 0 [] Mode = "renew" -> 2 [] OTHER -> 1
       IN s' = [s EXCEPT !.started = ok, !.grant = grant, !.owner = ok,
                 !.phase = IF ok THEN 0 ELSE 4, !.pc = IF ok THEN "wait" ELSE "tail",
                 !.menu = IF ok THEN "waiting" ELSE "none"]

\* The first worker may continue independently during the Escape timeout
\* and after the editor drops the receiver. A delayed retry can race its exit.
CanStep ==
    \/ s.pc = "wait" /\ s.phase < Cut
    \/ s.pc \in {"escape","tail"}
    \/ s.pc = "retry" /\ Mode = "later"
Begin ==
    /\ CanStep /\ s.phase = 0
    /\ LET allowed == s.menu = "waiting" /\ s.grant = 1 /\ Mode # "disconnect"
       IN s' = [s EXCEPT !.phase = 1, !.read = allowed]
Stop ==
    /\ CanStep /\ s.phase = 1 /\ Mode # "stalled"
    /\ LET grant == IF Mode = "during" THEN 0 ELSE s.grant
           current == s.read /\ grant = 1 /\ s.menu = "waiting"
           reply == CASE Mode = "disconnect" -> "lost"
                      [] ~current \/ Mode \in {"error","timeout"} -> "error"
                      [] Mode \in {"unsafe","overflow"} -> "invalid"
                      [] OTHER -> "names"
       IN s' = [s EXCEPT !.phase = 2, !.owner = FALSE, !.grant = grant, !.reply = reply]
Post ==
    /\ CanStep /\ s.phase = 2
    /\ LET attached == s.menu = "waiting"
       IN s' = [s EXCEPT !.phase = 3, !.packet = IF attached THEN s.reply ELSE "none",
                         !.grant = IF Mode = "after" THEN 0 ELSE s.grant]
Exit == CanStep /\ s.phase = 3 /\ s' = [s EXCEPT !.phase = 4]

\* Processing input takes priority. Only a reply rendered in a previous
\* frame can supply a selection. Shrinking keeps a one-key dismissal.
Poll ==
    /\ s.pc = "wait" /\ s.phase = Cut
    /\ LET shown == At \in {"shown","smallShown","exited"}
           take == shown \/ (Immediate /\ At = "batch")
           valid == s.packet = "names"
           small == At \in {"smallWait","smallShown"}
           menu == CASE small -> IF DropSmall THEN "none" ELSE "note"
                     [] take -> IF valid THEN "choice" ELSE "note"
                     [] OTHER -> s.menu
       IN s' = [s EXCEPT !.pc = "key", !.menu = menu,
                 !.packet = IF take \/ small THEN "none" ELSE @,
                 !.painted = shown /\ valid, !.visible = shown /\ valid /\ ~small]
Input ==
    /\ s.pc = "key"
    /\ LET esc == Key = "Esc"
           select == s.menu = "choice" /\ Key \in {"Enter","Tab"}
           draft == CASE Key = "Enter" /\ s.menu = "none" -> "sent"
                      [] select -> "filled" [] Key = "type" -> "edited"
                      [] Key = "erase" -> "shorter" [] Key = "stop" -> "cleared"
                      [] OTHER -> s.draft
       IN s' = [s EXCEPT !.pc = IF esc THEN "escape" ELSE "retry",
                !.implicit = Key = "Enter" /\ s.menu = "none", !.draft = draft,
                !.menu = IF esc THEN @ ELSE "none", !.packet = IF esc THEN @ ELSE "none"]
Dismiss ==
    /\ s.pc = "escape"
    /\ s' = [s EXCEPT !.pc = "retry", !.escaped = TRUE, !.menu = "none", !.packet = "none"]

\* The first worker owns the slot until Stop, and a waiting editor holds
\* it until a result is consumed or cancelled. Only thread exit mattered
\* in the original implementation. A second read uses a separate receiver.
Retry ==
    /\ s.pc = "retry" /\ (Mode # "later" \/ s.phase >= 2)
    /\ LET retry == Mode \in {"retry","later","stalled"}
           held == IF Join THEN s.phase < 4 ELSE s.owner \/ s.menu = "waiting"
           again == retry /\ ~held
           menu == CASE again -> "secondWait" [] retry -> "busy" [] OTHER -> s.menu
       IN s' = [s EXCEPT !.pc = "submit", !.next = again, !.menu = menu,
               !.tried = IF retry THEN s.phase ELSE 5, !.busy = retry /\ held]

\* A separate Enter can request /view. It authorizes no model call.
\* A renewed grant with the same letter has a different ticket.
Submit ==
    /\ s.pc = "submit"
    /\ LET follow == Mode \in {"view","after","revoke","replace","file"}
           enter == follow /\ s.draft = "filled"
           now == CASE Mode = "revoke" -> 0 [] Mode = "replace" -> 2 [] OTHER -> s.grant
           use == enter /\ now = 1 /\ Mode # "file"
       IN s' = [s EXCEPT !.pc = "tail", !.grant = now, !.submit = enter,
                 !.body = use, !.calls = 0]
Second ==
    /\ s.pc = "tail" /\ s.menu = "secondWait"
    /\ s' = [s EXCEPT !.menu = "nextChoice", !.handed = s.phase]
End == s.pc = "tail" /\ (s.phase = 4 \/ Mode = "stalled") /\ s.menu # "secondWait"
Next == Tab \/ Begin \/ Stop \/ Post \/ Exit \/ Poll \/ Input \/ Dismiss
        \/ Retry \/ Submit \/ Second \/ (End /\ UNCHANGED s)
Spec == Init /\ [][Next]_s /\ WF_s(Next)
Terminates == <>End

\* Expectations refer to the input scenario rather than the lookup result.
ValidName == Mode \notin {"before","renew","during","disconnect","error","timeout","unsafe","overflow"}
Displayed == At \in {"shown","exited","smallShown"} /\ ValidName
ExpectedDraft ==
    CASE Key = "type" -> "edited" [] Key = "erase" -> "shorter" [] Key = "stop" -> "cleared"
      [] Displayed /\ At # "smallShown" /\ Key \in {"Enter","Tab"} -> "filled"
      [] OTHER -> "original"

Explicit == s.pc # "tab" => s.started = (At # "blocked")
Ownership == s.owner = (s.phase < 2)
BeforeRead ==
    /\ (Mode \in {"before","renew","disconnect"} => ~s.read)
    /\ (At = "early" /\ Key # "Esc" => ~s.read)
Checked == s.pc = "key" =>
    s.painted = Displayed /\ (s.menu = "choice") = (Displayed /\ At # "smallShown")
NoLate == s.menu # "waiting" => s.packet = "none"
NoSubmit == ~s.implicit /\ s.calls = 0 /\ (s.pc # "tail" => ~s.body /\ ~s.submit)
InputSafe ==
    /\ (s.draft = "filled" => s.visible)
    /\ (End => s.draft = ExpectedDraft)
Cancelled == s.pc = "retry" => s.menu = "none" /\ (Key = "Esc" => s.escaped)
Exclusive == s.tried < 2 => s.busy /\ ~s.next
Handoff == s.tried \in 2..4 => s.next /\ ~s.busy
Response == End /\ s.next => s.menu = "nextChoice" /\ s.handed \in 2..4
SubmitGate == End =>
    s.submit = (Mode \in {"view","after","revoke","replace","file"}) /\
    s.body = (Mode = "view")
=============================================================================
