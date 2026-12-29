------------------------- MODULE BedrockLogin -------------------------
EXTENDS Naturals, Sequences
VARIABLE s
\* Switch from a previously authorized account. Route names stand for the
\* whole profile, credentials, region and model. There are no secret values.
Routes == {"iam", "sso", "paste"}
Choices == {"escape", "denied", "session", "remember"}
Faults == {"none", "files", "vault", "expired", "policy", "logout", "project"}

Init == s = [pc |-> "pick", want |-> "none", choice |-> "none",
             active |-> "old", saved |-> "old", grant |-> "old",
             typed |-> FALSE, sent |-> <<>>, fault |-> "none", turn |-> 0]

Pick ==
    /\ s.pc = "pick"
    /\ \E route \in Routes :
        s' = [s EXCEPT !.pc = "review", !.want = route]

\* Cancelling the picker never changes the previous connection. Choosing
\* an account allows metered use but grants no project permission.
Review ==
    /\ s.pc = "review"
    /\ \E action \in Choices :
        LET ok == action \in {"session", "remember"}
        IN s' = [s EXCEPT !.choice = action,
                 !.pc = IF ok THEN "ready" ELSE "end",
                 !.active = IF ok THEN s.want ELSE s.active,
                 !.saved = IF action = "remember" THEN s.want ELSE s.saved,
                 !.grant = IF ok THEN "none" ELSE s.grant]

\* A fresh request and matching authority are separate from account choice.
\* The next question can reuse permission with all dependencies unchanged.
Ask ==
    /\ s.pc = "ready"
    /\ \E event \in {"close", "noGrant", "authorized"} :
        s' = [s EXCEPT !.pc = IF event = "close" THEN "end" ELSE "check",
              !.typed = event # "close", !.turn = @ + 1,
              !.grant = IF event = "authorized" THEN s.active ELSE "none"]

Change ==
    /\ s.pc = "check"
    /\ \E event \in Faults :
        s' = [s EXCEPT !.pc = "dispatch", !.fault = event,
              !.active = IF event = "logout" THEN "none" ELSE s.active]

\* Each file-backed connection pins the shared files. A remembered
\* connection additionally pins its saved selection. Only the SSO example
\* carries a helper-reported expiry. The fresh pasted key has no file pin.
CanSend ==
    /\ s.typed /\ s.grant = s.want
    /\ s.active = s.want
    /\ s.fault # "policy" /\ s.fault # "project"
    /\ (s.fault # "files" \/ s.want = "paste")
    /\ (s.fault # "vault" \/ s.choice # "remember")
    /\ (s.fault # "expired" \/ s.want # "sso")

Dispatch ==
    /\ s.pc = "dispatch"
    /\ s' = [s EXCEPT !.sent = IF CanSend THEN Append(@,s.active) ELSE @,
             !.pc = IF CanSend /\ s.turn = 1 THEN "follow" ELSE "end"]

Follow ==
    /\ s.pc = "follow"
    /\ s' = [s EXCEPT !.pc = "check", !.turn = 2, !.fault = "none"]

End == s.pc = "end"
Next == Pick \/ Review \/ Ask \/ Change \/ Dispatch \/ Follow \/ (End /\ UNCHANGED s)
Spec == Init /\ [][Next]_s /\ WF_s(Next)
Terminates == <>End

\* Independent classification of faults irrelevant to this particular route.
Unchanged ==
    s.fault = "none"
    \/ (s.fault = "vault" /\ s.choice = "session")
    \/ (s.fault = "expired" /\ s.want \in {"iam", "paste"})
    \/ (s.fault = "files" /\ s.want = "paste")
NewSend == s.turn > 0 /\ Len(s.sent) = s.turn
Preserve == s.choice \in {"escape","denied"} =>
    s.active = "old" /\ s.saved = "old" /\ s.grant = "old" /\ s.sent = <<>>
Remember == s.choice = "session" => s.saved = "old"
Reset == s.pc = "ready" => s.grant = "none" /\ s.active = s.want
Explicit == Len(s.sent) > 0 => s.typed /\ s.grant = s.want
Current == NewSend => Unchanged /\ s.active = s.want
Bound == \A i \in 1..Len(s.sent) : s.sent[i] = s.want
Available == (End /\ s.typed /\ s.grant = s.want /\ Unchanged) => NewSend
=============================================================================
