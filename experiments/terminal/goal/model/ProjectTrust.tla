------------------------ MODULE ProjectTrust ------------------------
EXTENDS Naturals
\* Two requests. A binding stands for folder identity + destination +
\* policy. A generation distinguishes grants on the very same binding.
VARIABLE s
Init == s = [turn |-> 1, pc |-> "open", binding |-> 1,
             saved |-> 0, generation |-> 0, observed |-> 0,
             ticket |-> 0, full |-> FALSE, author |-> "none"]

Open ==
    /\ s.pc = "open"
    /\ LET trusted == s.saved = s.binding
       IN s' = [s EXCEPT !.pc = IF trusted THEN "ready" ELSE "prompt",
                  !.observed = s.binding, !.ticket = s.generation,
                  !.author = IF trusted THEN "saved" ELSE "none"]

Choose ==
    /\ s.pc = "prompt"
    /\ \E key \in {"read", "trusted", "full", "cancel", "paste", "buffered"} :
       LET ok == key \in {"read", "trusted", "full"} /\ s.binding = s.observed
           save == ok
       IN s' = [s EXCEPT !.pc = IF ok THEN "ready" ELSE "end",
                 !.saved = IF save THEN s.binding ELSE s.saved,
                 !.generation = IF save THEN s.generation + 1 ELSE s.generation,
                 !.ticket = IF save THEN s.generation + 1 ELSE s.ticket,
                 !.full = ok /\ key = "full", !.author = key]

\* A second terminal can revoke access or replace it with a new grant.
\* Changes can race both the prompt and the first dispatch.
Change ==
    /\ s.pc \in {"open", "prompt", "ready"}
    /\ \/ s' = [s EXCEPT !.binding = 3 - s.binding]
       \/ /\ s.saved # 0
          /\ s' = [s EXCEPT !.saved = 0]
       \/ /\ s.pc = "ready" /\ s.saved = 0 /\ s.generation < 3
          /\ s' = [s EXCEPT !.saved = s.binding, !.generation = s.generation + 1]

Dispatch ==
    /\ s.pc = "ready"
    /\ LET live == s.saved = s.binding /\ s.ticket = s.generation
           allow == s.binding = s.observed /\ live
       IN s' = [s EXCEPT !.pc = IF allow THEN "sent" ELSE "end"]

Restart ==
    /\ s.pc \in {"sent", "end"}
    /\ s.turn = 1
    /\ s' = [s EXCEPT !.turn = 2, !.saved = IF s.full THEN 0 ELSE s.saved, !.pc = "open", !.full = FALSE,
             !.ticket = 0, !.observed = 0, !.author = "none"]

Done == s.turn = 2 /\ s.pc \in {"sent", "end"} /\ UNCHANGED s
Next == Open \/ Choose \/ Change \/ Dispatch \/ Restart \/ Done
Spec == Init /\ [][Next]_s

Current == s.pc = "sent" => s.binding = s.observed
Authorized == s.pc = "sent" =>
    s.author \in {"read", "trusted", "full", "saved"} /\ s.saved = s.binding /\ s.ticket = s.generation
NoCarry == s.pc = "open" => ~s.full /\ s.ticket = 0
Fresh == s.author \in {"cancel", "paste", "buffered"} => s.pc = "end"
=====================================================================
