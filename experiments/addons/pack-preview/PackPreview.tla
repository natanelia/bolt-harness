-------------------------- MODULE PackPreview ----------------------------
EXTENDS Naturals, Sequences
\* Two named functions. Each contains one selected expression and up to
\* one additional primitive. There is no call or partial public inventory
\* during validation. AddonAuthority covers invocation separately.
VARIABLE p

Shapes == {"direct","dead","lazy","tail","argument","literal"}
Methods == {"workspace","extension","mcp"}
Form(shape,name) == [shape |-> shape, name |-> name]

\* The grammar oracle looks only at the original shapes. Both a lazy
\* operand and an unchosen arm still contain real operations.
Refuses(f) == f.shape # "literal" /\ f.name \in {"extension","mcp"}
First == IF Refuses(p.pack[1]) THEN 1 ELSE IF Refuses(p.pack[2]) THEN 2 ELSE 0

\* Abstract the resolved Call instructions, padded to two slots. The
\* inner call providing a search argument precedes the outer call.
Ops(f) ==
    CASE f.shape = "literal"  -> <<"none","none">>
      [] f.shape = "tail"     -> <<"checks",f.name>>
      [] f.shape = "argument" -> <<f.name,"search">>
      [] f.shape = "dead"     -> <<f.name,"none">>
      [] f.shape = "lazy"     -> <<f.name,"none">>
      [] OTHER                 -> <<f.name,"none">>

Init ==
    p = [pc |-> "pick", pack |-> <<Form("literal","workspace"),Form("literal","workspace")>>,
         tool |-> 1, slot |-> 1, listed |-> 0, denied |-> 0, cause |-> "none"]

Pick ==
    /\ p.pc = "pick"
    /\ \E a,b \in Shapes, x,y \in Methods :
       p' = [p EXCEPT !.pc = "scan", !.pack = <<Form(a,x),Form(b,y)>>]

Scan ==
    /\ p.pc = "scan"
    /\ LET op == Ops(p.pack[p.tool])[p.slot]
           safe == op \in {"none","search","read","checks","workspace"}
       IN p' = IF ~safe
               THEN [p EXCEPT !.pc = "done", !.denied = p.tool, !.cause = op]
               ELSE IF p.slot = 1
               THEN [p EXCEPT !.slot = 2]
               ELSE IF p.tool = 1
               THEN [p EXCEPT !.tool = 2, !.slot = 1]
               ELSE [p EXCEPT !.pc = "done", !.listed = 2]

Next == Pick \/ Scan \/ (p.pc = "done" /\ UNCHANGED p)
Spec == Init /\ [][Next]_p /\ WF_p(Next)

NoPrefix == p.pc # "done" => p.listed = 0
Whole == p.pc = "done" => p.listed = (IF First = 0 THEN 2 ELSE 0)
Located == p.pc = "done" => p.denied = First
Cause == p.pc = "done" => p.cause = (IF First = 0 THEN "none" ELSE p.pack[First].name)
Terminates == <>(p.pc = "done")
===========================================================================
