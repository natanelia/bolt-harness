------------------------- MODULE BoltAgent ----------------------------
EXTENDS Naturals

\* One task, sequential controller, bounded decisions, at most two revisions.
\* A decision includes a client round trip. The metered/CLI variant must
\* persist its intent before dispatch. Internal guest calls are abstracted
\* here by their complete, negative, missing, stale or ambiguous results.
VARIABLE s
Modes == {"ask", "fix", "check"}
Signals == {"stale", "cancelled", "revoked", "exhausted"}
States == {"base", "ready", "intent", "waiting", "action", "check",
           "prepare", "delivery", "done"}
Outcomes == {"none", "good", "bad", "missing", "old"}
MaxTurns == 5
MaxEdits == 2

Initial(m) ==
    [pc |-> IF m = "ask" THEN "ready" ELSE "base", mode |-> m,
     base |-> FALSE, rev |-> 0, handle |-> 0, seen |-> FALSE,
     intents |-> 0, sends |-> 0, pending |-> FALSE, unknown |-> FALSE,
     misses |-> 0, obs |-> "none", first |-> 0, badEdit |-> FALSE,
     signal |-> "none", stopMark |-> 0, result |-> "open"]

Init == \E m \in Modes : s = Initial(m)

Permitted(a) == a.signal = "none"
CanRequest(a) == a.sends < MaxTurns /\ a.misses < 2
ReadyToSend(a) == a.intents = a.sends + 1 /\ ~a.pending
Fresh(a) == a.handle = a.rev + 1
CanEdit(a, target) ==
    a.mode = "fix" /\ a.rev < MaxEdits /\ Fresh(a) /\ target = "writable"
Eligible(a) == a.base /\ a.rev > 0 /\ a.obs = "good"
Answer(a) == a.mode = "ask" /\ a.seen
Decision(a) ==
    IF a.pending \/ a.unknown THEN "unresolved"
    ELSE IF a.signal = "cancelled" THEN "cancelled"
    ELSE IF a.obs = "bad" THEN "failed"
    ELSE IF a.signal # "none" THEN a.signal
    ELSE IF Eligible(a) THEN "verified"
    ELSE IF Answer(a) THEN "answered"
    ELSE "partial"
AtDelivery(a) == Decision(a)

\* A changing file, revoked grant, cancelled run or spent budget can be
\* observed even after a tentative receipt has been persisted.
Signal ==
    /\ s.pc # "done" /\ s.signal = "none"
    /\ \E reason \in Signals :
        s' = [s EXCEPT !.signal = reason, !.stopMark = s.sends + s.rev]

Base ==
    /\ s.pc = "base"
    /\ \/ s' = [s EXCEPT !.pc = "prepare"] \* missing or mismatched baseline
       \/ s' = [s EXCEPT !.pc = "prepare", !.unknown = TRUE]
       \/ s' = [s EXCEPT !.base = TRUE,
                   !.rev = IF s.mode = "check" THEN 1 ELSE 0,
                   !.pc = IF s.mode = "check" THEN "check" ELSE "ready"]

Reserve ==
    /\ s.pc = "ready"
    /\ IF CanRequest(s)
       THEN s' = [s EXCEPT !.pc = "intent", !.intents = @ + 1]
       ELSE s' = [s EXCEPT !.pc = "prepare"]

Dispatch ==
    /\ s.pc = "intent" /\ ReadyToSend(s)
    /\ s' = [s EXCEPT !.pc = "waiting", !.pending = TRUE, !.sends = @ + 1]

Receive ==
    /\ s.pc = "waiting"
    /\ \/ s' = [s EXCEPT !.pc = "action", !.pending = FALSE]
       \/ s' = [s EXCEPT !.pc = "prepare", !.unknown = TRUE]

Act ==
    /\ s.pc = "action"
    /\ \/ s' = [s EXCEPT !.pc = "ready", !.handle = s.rev + 1,
                         !.misses = 0] \* new information in this span
       \/ s' = [s EXCEPT !.pc = "ready", !.misses = @ + 1] \* malformed, repeated or conflicting
       \/ s' = [s EXCEPT !.pc = "prepare", !.seen = Fresh(s)] \* finish, even with unsupported claims
       \/ \E t \in {"writable", "readonly", "expired"} :
           /\ CanEdit(s,t)
           /\ s' = [s EXCEPT !.pc = "check", !.rev = @ + 1, !.handle = 0,
                     !.obs = "none", !.misses = 0,
                     !.badEdit = s.handle # s.rev + 1 \/ t # "writable" \/ s.mode # "fix"]

\* Automatic reinspection is a read of an already approved new revision.
\* Size limits can omit the range. An omitted range needs an explicit read.
Check ==
    /\ s.pc = "check"
    /\ \/ \E o \in {"good", "bad", "missing", "old"}, included \in BOOLEAN :
             s' = [s EXCEPT !.pc = IF o = "good" \/ s.mode = "check" \/ s.rev = MaxEdits
                                   THEN "prepare" ELSE "ready",
                         !.handle = IF included /\ o # "good" /\ s.mode = "fix" /\ s.rev < MaxEdits
                                    THEN s.rev + 1 ELSE 0,
                         !.obs = o, !.first = IF o = "good" THEN s.rev ELSE 0]
       \/ s' = [s EXCEPT !.pc = "prepare", !.unknown = TRUE]

Stop ==
    /\ ~Permitted(s) /\ s.pc \notin {"done", "prepare", "delivery"}
    /\ s' = [s EXCEPT !.pc = "prepare"]
Prepare ==
    /\ s.pc = "prepare"
    /\ s' = [s EXCEPT !.pc = "delivery", !.result = Decision(s)]
Deliver ==
    /\ s.pc = "delivery"
    /\ s' = [s EXCEPT !.pc = "done", !.result = AtDelivery(s)]

Next ==
    \/ Permitted(s) /\ (Base \/ Reserve \/ Dispatch \/ Receive \/ Act \/ Check)
    \/ Signal \/ Stop \/ Prepare \/ Deliver
    \/ s.pc = "done" /\ UNCHANGED s

Spec == Init /\ [][Next]_s /\ WF_s(Next)

TypeOK == s.pc \in States /\ s.mode \in Modes /\ s.obs \in Outcomes /\
          s.signal \in Signals \cup {"none"} /\ s.misses \in 0..2
BaselineFirst == (s.mode = "fix" /\ s.sends > 0) => s.base
RequiredFailure == (s.pc = "done" /\ s.obs = "bad" /\ ~s.pending /\ ~s.unknown /\
                    s.signal # "cancelled") => s.result = "failed"
WithinBudget == s.sends <= MaxTurns /\ s.rev <= MaxEdits
IntentFirst == s.sends <= s.intents /\ s.intents <= s.sends + 1
Authorized == ~s.badEdit /\ (s.mode = "ask" => s.rev = 0) /\
              (s.mode = "check" => s.sends = 0)
NothingAfterStop == s.signal # "none" => s.sends + s.rev = s.stopMark
FirstRetained == s.first > 0 => (s.rev = s.first /\ s.pc \in {"prepare","delivery","done"})
UncertainStops == (s.unknown \/ s.pending) =>
    (s.pc \in {"waiting","prepare","delivery","done"} /\
     (s.pc = "done" => s.result = "unresolved"))
NoFalseGreen == (s.pc = "done" /\ s.result = "verified") =>
    (s.base /\ s.rev > 0 /\ s.obs = "good" /\ s.first = s.rev /\
     s.mode # "ask" /\ ~s.unknown /\ ~s.pending)
Cited == (s.pc = "done" /\ s.result = "answered") =>
    (s.mode = "ask" /\ s.seen /\ s.handle = s.rev + 1)
Current == (s.pc = "done" /\ s.result \in {"answered","verified"}) =>
    s.signal = "none"
Terminates == <>(s.pc = "done")
======================================================================
